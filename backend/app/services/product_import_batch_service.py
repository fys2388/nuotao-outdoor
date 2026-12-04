"""Product Batch Import 编排服务（ChatGPT R1 P4 / PRODUCT-BATCH-IMPORT-MVP）。

职责
----
把"多商品导入 WooCommerce"组织成可追踪、幂等、可失败恢复的**批次编排层**，
**复用**（不重写）现有 ``push_product_to_woocommerce`` 作为底层单商品执行器。

设计要点
--------
* **幂等**：批次级 ``dedupe_key`` / 商品项级 ``dedupe_key``；重复创建/导入直接返回已有实体，
  不会重复推 WC。
* **并发 = 1**：MVP 逐个串行推送（ChatGPT 授权），避免压垮 WC 与触发限流。
* **商品级状态**：每个商品项独立状态机（pending→running→succeeded/failed/skipped），
  失败只影响该项，不阻塞整批。
* **失败恢复**：``resume_batch`` 仅重试 pending/failed 项，已 succeeded 项跳过。
* **US/DE 独立定价**：定价快照按 (product, market) 维度各自存一行。
* **不越权**：本服务只做编排与状态记录，不自动 Publish、不自动建 WC Draft——
  真正的 WC 写操作仍走 ``push_product_to_woocommerce``（其内部已按 ListingJob/闸门语义）。
  生产 Migration / 批量 Publish 需 Owner 单独批准，本服务不在编排路径里做这些。
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_runtime import AgentTask
from app.models.product import Product
from app.models.product_import_batch import (
    IMPORT_MARKETS,
    MarketPriceSnapshot,
    ProductImportBatch,
    ProductImportBatchItem,
)

# 复用现有单商品 WC 推送执行器（带行锁，防重复 POST）。模块级导入便于测试 monkeypatch。
from app.services.woocommerce_sync_service import push_product_to_woocommerce

logger = logging.getLogger(__name__)

# 单商品项最大尝试次数（含首次）。超过后标记 failed。
MAX_ATTEMPTS_PER_ITEM = 3

# ChatGPT R63-REMEDIATION P1-1：批次不再是 HTTP 请求内同步执行，而是投递到现有
# Redis Streams（task_queue）由 Worker 异步执行。``BATCH_TASK_KIND`` 是后台任务
# payload 里的 kind 标记，Worker 据此把消息路由到专用 Product Batch Executor。
BATCH_TASK_KIND = "product_import_batch"


class BatchImportError(Exception):
    """批量导入编排的受控业务异常（不暴露原始堆栈给调用方）。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


async def create_batch(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    product_ids: list[UUID],
    name: str,
    dedupe_key: str,
    market: str = "US",
    note: str | None = None,
    created_by: str = "dsh",
    concurrency: int = 1,
) -> tuple[ProductImportBatch, bool]:
    """创建一个导入批次（幂等）。

    Args:
        db: 异步会话。
        workspace_id: 工作区 ID（数据隔离）。
        product_ids: 要导入的商品 ID 列表。
        name: 批次名。
        dedupe_key: 批次级幂等键。
        market: 目标市场（US/DE）。
        note: 备注。
        created_by: 触发者。
        concurrency: 并发度（MVP 固定 1）。

    Returns:
        (batch, created)：created=False 表示命中幂等，返回已存在批次。

    Raises:
        BatchImportError: 参数非法或市场不支持。
    """
    if market not in IMPORT_MARKETS:
        raise BatchImportError("UNSUPPORTED_MARKET", f"market must be one of {IMPORT_MARKETS}")
    if not product_ids:
        raise BatchImportError("EMPTY_PRODUCTS", "product_ids must not be empty")
    if not dedupe_key or not dedupe_key.strip():
        raise BatchImportError("INVALID_DEDUPE_KEY", "dedupe_key must not be empty")

    # 批次级幂等：同一 workspace + dedupe_key 只允许一个批次。
    existing = await db.execute(
        select(ProductImportBatch).where(
            ProductImportBatch.workspace_id == workspace_id,
            ProductImportBatch.dedupe_key == dedupe_key.strip(),
        )
    )
    found = existing.scalar_one_or_none()
    if found is not None:
        return found, False

    batch = ProductImportBatch(
        workspace_id=workspace_id,
        dedupe_key=dedupe_key.strip(),
        name=name.strip(),
        note=note,
        market=market,
        status="pending",
        total_items=0,
        concurrency=max(1, int(concurrency)),
        created_by=created_by,
    )
    db.add(batch)
    await db.flush()  # 取 batch.id，便于建 items

    # 建商品项：同一批次内按 (product_id) 幂等去重。
    seen: set[UUID] = set()
    count = 0
    for pid in product_ids:
        if pid in seen:
            continue
        seen.add(pid)
        # P0-2 Workspace 隔离：查询必须限定 workspace_id。跨 workspace 的商品 ID
        # 视为"不存在"，建 skipped 项，绝不纳入本批次（防止越权访问他人商品）。
        product = (
            await db.execute(
                select(Product).where(
                    Product.id == pid,
                    Product.workspace_id == workspace_id,
                )
            )
        ).scalar_one_or_none()
        if product is None:
            # 商品不存在 / 不属于本 workspace：建 skipped 项，不抛错（不阻塞整批）。
            item = ProductImportBatchItem(
                workspace_id=workspace_id,
                batch_id=batch.id,
                product_id=pid,
                dedupe_key=f"{pid}",
                sku="UNKNOWN",
                name="(product not found in workspace)",
                status="skipped",
                last_error="product not found in this workspace at batch creation",
                payload_snapshot={},
                processed_at=None,
            )
            db.add(item)
            count += 1
            continue

        item = ProductImportBatchItem(
            workspace_id=workspace_id,
            batch_id=batch.id,
            product_id=pid,
            dedupe_key=f"{pid}",
            sku=product.sku,
            name=product.name,
            status="pending",
            payload_snapshot={},
        )
        db.add(item)
        count += 1

    batch.total_items = count
    await db.commit()
    await db.refresh(batch)
    logger.info(
        "import_batch_created batch_id=%s market=%s items=%s dedupe=%s",
        batch.id,
        market,
        count,
        batch.dedupe_key,
    )
    return batch, True


async def get_batch(db: AsyncSession, *, batch_id: UUID) -> ProductImportBatch | None:
    """按 ID 取批次。"""
    return (await db.execute(select(ProductImportBatch).where(ProductImportBatch.id == batch_id))).scalar_one_or_none()


async def enqueue_batch_run(
    db: AsyncSession,
    *,
    batch_id: UUID,
    workspace_id: UUID,
    trace_id: str | None = None,
) -> tuple[AgentTask, bool]:
    """把一个批次的执行投递到现有 Redis Worker（ChatGPT R63-REMEDIATION P1-1）。

    **不在 HTTP 请求内同步跑完批次**：本函数只创建（或复用）一个最小后台任务行
    （``AgentTask``，``input={"kind": BATCH_TASK_KIND, "batch_id": ...}``），并把它
    ``enqueue_task`` 到现有 ``task_queue`` stream。真正的批次执行由 Worker 的
    Product Batch Executor 调用 ``run_batch(..., allow_wc_write=False)`` 完成。

    复用而非新建：
    * 队列：``app.services.task_queue``（Redis Streams producer）。
    * 任务行 / 审计：``AgentTask`` + ``event_service``。
    * 关联：``AgentTask.trace_id`` 与 ``ProductImportBatch.trace_id`` 写同一个
      ``trace_id``，任务事件也带该 ``trace_id``，实现任务↔批次全链路关联。

    幂等 / 恢复语义（任务行为真相源）：
    * 无任务行 → 新建 ``pending`` 任务并入队（attempt 从 1 开始）。
    * 已有任务且 ``pending``（已排队未跑）或 ``running``（Worker 正在跑）→ 直接复用，
      **不重复入队**（同一批次任一时刻只有一个活跃任务，配合 Worker 的幂等 DB guard
      保证同一批次不被并发 run）。
    * 已有任务且到达终态（``completed``/``failed``/``cancelled``，例如上次预检查跑完
      或中断后）→ 重置为 ``pending`` 并以 ``attempt_count+1`` 重新入队，实现
      ``resume`` 的中断恢复（保留任务行的完整审计历史）。

    Returns:
        (task, dispatched)：``dispatched=True`` 表示本次发生了新的入队（新建或恢复重投）；
        ``False`` 表示任务已在队列中/正在执行，无需重复入队。

    Raises:
        BatchImportError: 批次不存在 / Workspace 不匹配。
    """
    batch = await get_batch(db, batch_id=batch_id)
    if batch is None or batch.workspace_id != workspace_id:
        raise BatchImportError("BATCH_NOT_FOUND", f"batch {batch_id} not found in workspace {workspace_id}")

    from app.core.tracing import new_trace_id

    trace_id = trace_id or new_trace_id()
    # 任务↔批次用同一 trace_id 关联（批次行尚无 trace 时回填）。
    if not batch.trace_id:
        batch.trace_id = trace_id

    idempotency_key = f"{BATCH_TASK_KIND}:{batch_id}"
    existing = (
        await db.execute(
            select(AgentTask).where(
                AgentTask.workspace_id == workspace_id,
                AgentTask.idempotency_key == idempotency_key,
            )
        )
    ).scalar_one_or_none()

    dispatched = False
    if existing is None:
        task = AgentTask(
            workspace_id=workspace_id,
            agent_id=None,  # 非法 LLM Agent：批次导入是普通后台作业
            input={"kind": BATCH_TASK_KIND, "batch_id": str(batch_id)},
            status="pending",
            business_scope="SHARED",
            idempotency_key=idempotency_key,
            trace_id=trace_id,
        )
        db.add(task)
        await db.flush()
        attempt = 1
        dispatched = True
    else:
        task = existing
        task.trace_id = task.trace_id or trace_id
        if task.status in ("pending", "running"):
            # 已排队 / 正在执行：幂等复用，绝不重复入队。
            await db.commit()
            return task, False
        # 终态 → 恢复（resume）：重置为 pending 并以递增 attempt 重新入队。
        task.status = "pending"
        task.error_message = None
        task.result = {}
        task.completed_at = None
        task.started_at = None
        attempt = (task.attempt_count or 0) + 1
        dispatched = True

    from app.services import task_queue

    await task_queue.enqueue_task(
        task_queue.get_queue_backend(),
        workspace_id=workspace_id,
        task_id=task.id,
        attempt=attempt,
        idempotency_key=idempotency_key,
    )
    task.enqueued_at = datetime.now(timezone.utc)
    # 审计事件：把"批次 → 后台任务"用同一 trace_id 关联落 event_log（P1-1 / 要求 #8）。
    from app.services import event_service

    await event_service.create_event(
        db,
        workspace_id=workspace_id,
        event_type="product_import_batch.task_enqueued",
        entity_type="product_import_batch",
        entity_id=str(batch_id),
        payload={
            "task_id": str(task.id),
            "task_status": task.status,
            "attempt": attempt,
            "batch_id": str(batch_id),
            "kind": BATCH_TASK_KIND,
        },
        trace_id=trace_id,
        commit=False,
    )
    await db.commit()
    await db.refresh(task)
    logger.info(
        "import_batch_task_enqueued batch_id=%s task_id=%s attempt=%s trace=%s",
        batch_id,
        task.id,
        attempt,
        trace_id,
    )
    return task, dispatched


async def list_batch_items(db: AsyncSession, *, batch_id: UUID) -> list[ProductImportBatchItem]:
    """列出批次内所有商品项。"""
    res = await db.execute(
        select(ProductImportBatchItem)
        .where(ProductImportBatchItem.batch_id == batch_id)
        .order_by(ProductImportBatchItem.created_at.asc())
    )
    return list(res.scalars().all())


async def _recount_and_advance(db: AsyncSession, batch: ProductImportBatch) -> None:
    """按商品项实时状态回填批次计数，并推进批次状态机。

    注意：``prepared``（预检查/预演通过、尚未真实导入）视为**未终态**，
    与 pending/running 一样让批次保持 ``running``，避免"只跑过预演"的批次
    被误标为 ``succeeded``（ChatGPT R63-REMEDIATION P1-2）。
    """
    items = await list_batch_items(db, batch_id=batch.id)
    total = len(items)
    succeeded = sum(1 for i in items if i.status == "succeeded")
    failed = sum(1 for i in items if i.status == "failed")
    skipped = sum(1 for i in items if i.status == "skipped")
    # pending / running / prepared 都算"尚未到达真实导入终态"。
    pending_or_running = sum(1 for i in items if i.status in ("pending", "running", "prepared"))

    batch.total_items = total
    batch.succeeded_items = succeeded
    batch.failed_items = failed
    batch.skipped_items = skipped

    if pending_or_running > 0:
        batch.status = "running"
    elif total == 0:
        batch.status = "pending"
    elif failed == 0 and skipped == 0:
        batch.status = "succeeded"
    elif succeeded == 0 and skipped == 0:
        batch.status = "failed"
    else:
        # 有成功也有失败/跳过。
        batch.status = "partial" if succeeded > 0 else "failed"


async def run_batch(
    db: AsyncSession,
    *,
    batch_id: UUID,
    workspace_id: UUID,
    max_attempts: int = MAX_ATTEMPTS_PER_ITEM,
    dry_run: bool = False,
    allow_wc_write: bool = False,
) -> ProductImportBatch:
    """执行批次（ChatGPT R63-REMEDIATION P0-1 / P0-2 加固）。

    安全语义（默认）
    ----------------
    * **默认不写 WooCommerce**：``allow_wc_write=False``（默认）时，本函数只做
      **预检查 / 编排**（Workspace 归属校验 + 商品存在性 + 幂等），把通过预检查的
      商品项推进到 ``prepared``，**绝不调用真实 WC 写接口**。这满足 P0-1
      「默认 run/resume 不得调用真实 WC 写接口」。
    * **预演 ≠ 导入成功**：``dry_run=True`` 或默认预检查模式把商品项标记为
      ``prepared``（而非 ``succeeded``）。只有真实 WC 写入成功才标记
      ``succeeded``（P1-2：预演成功不等于真正导入成功，预演后仍可正常真实执行）。
    * **真实 WC 写入需显式授权且强制 Draft**：仅当 ``allow_wc_write=True``
      （Owner 单独授权）时才调用 ``push_product_to_woocommerce``，且强制
      ``force_status="draft"``，**绝不根据 Product.status 自动 Publish**（P0-1）。
    * **Workspace 所有权先校验**：若传入 ``workspace_id``，在任何可能改变状态或
      触发外部请求的动作**之前**校验批次归属；不匹配立即抛错（P0-2：先验证
      所有权，再执行）。

    Args:
        db: 异步会话。
        batch_id: 批次 ID。
        workspace_id: 调用方 workspace，**必填**（R63-REMEDIATION-R2：强制所有权校验，
            不再允许 None 跳过；内部/测试也必须传正确 workspace）。
        max_attempts: 单项最大尝试次数。
        dry_run: 仅预检查/编排，不写 WC（标记 prepared）。
        allow_wc_write: 是否允许真实 WC 写入（默认 False；True 需 Owner 单独授权，
            且强制 draft）。

    Returns:
        更新后的批次实体。

    Raises:
        BatchImportError: 批次不存在 / 已取消 / Workspace 不匹配。
    """
    batch = await get_batch(db, batch_id=batch_id)
    if batch is None:
        raise BatchImportError("BATCH_NOT_FOUND", f"batch {batch_id} not found")
    if batch.status in ("cancelled",):
        raise BatchImportError("BATCH_CANCELLED", "cannot run a cancelled batch")

    # P0-2 / R2：workspace_id 必填，执行前强制校验所有权。
    if batch.workspace_id != workspace_id:
        raise BatchImportError(
            "WORKSPACE_MISMATCH",
            f"batch {batch_id} does not belong to workspace {workspace_id}",
        )

    # 标记开始。
    from datetime import datetime, timezone

    if batch.started_at is None:
        batch.started_at = datetime.now(timezone.utc)
    batch.status = "running"
    await db.commit()

    items = await list_batch_items(db, batch_id=batch_id)
    for item in items:
        # 幂等 / 恢复：已成功的项跳过；跳过项跳过。
        if item.status in ("succeeded", "skipped"):
            continue
        if item.status == "running":
            # 上一次中断遗留的 running：允许本次重跑（视为恢复）。
            pass
        # attempt_count 仅在**真实 WC 写入**时消耗（R2：prepared/预演不是真实执行尝试，
        # 不得因预演而占用真实导入的尝试预算）。预演项 attempt_count 保持不变，
        # 后续真实执行仍按原预算推进。
        if not (dry_run or not allow_wc_write):
            if item.attempt_count >= max_attempts:
                item.status = "failed"
                item.last_error = item.last_error or f"exceeded max attempts ({max_attempts})"
                await _recount_and_advance(db, batch)
                await db.commit()
                continue

        item.status = "running"
        await db.commit()

        try:
            # P0-1：默认（或 dry_run）不写 WC，只标记 prepared（预检查通过）。
            if dry_run or not allow_wc_write:
                result: dict[str, Any] = {
                    "success": True,
                    "action": "dry_run" if dry_run else "prepared",
                }
                item.status = "prepared"
                item.wc_product_id = None
                item.wc_action = result["action"]
                item.last_error = None
            else:
                # 仅在 Owner 显式授权（allow_wc_write=True）下执行真实 WC 写入，
                # 且强制 draft，绝不自动 Publish（P0-1）。真实执行才消耗尝试次数。
                item.attempt_count += 1
                result = await push_product_to_woocommerce(str(item.product_id), db, force_status="draft")
                if result.get("success"):
                    item.status = "succeeded"
                    item.wc_product_id = result.get("woocommerce_id")
                    item.wc_action = result.get("action")
                    item.last_error = None
                else:
                    item.status = "failed"
                    item.wc_product_id = result.get("woocommerce_id")
                    item.wc_action = result.get("action")
                    item.last_error = result.get("error") or "unknown error"
        except Exception as exc:  # 单项异常不阻塞整批
            item.status = "failed"
            item.last_error = str(exc)[:2000]
            logger.warning("import_batch_item_failed item=%s err=%s", item.id, exc)

        from datetime import (
            datetime as _dt,
            timezone as _tz,
        )

        item.processed_at = _dt.now(_tz.utc)
        await _recount_and_advance(db, batch)
        await db.commit()

    # 收尾：推进批次状态，并让 finished_at 与实际批次状态一致（R2）。
    # 仅当批次到达**终态**（succeeded/partial/failed）时才设置 finished_at；
    # 若批次仍为 running（如预演后所有项停在 prepared，属未终态），则 finished_at
    # 保持 None，避免"状态=running 却带 finished_at"的不一致。
    await _recount_and_advance(db, batch)
    if batch.status in ("succeeded", "partial", "failed"):
        from datetime import (
            datetime as _dt2,
            timezone as _tz2,
        )

        if batch.finished_at is None:
            batch.finished_at = _dt2.now(_tz2.utc)
    else:
        # 非终态（running/pending）不应有 finished_at，重置以保持一致。
        batch.finished_at = None
    await db.commit()
    await db.refresh(batch)
    logger.info(
        "import_batch_finished batch_id=%s status=%s ok=%s fail=%s skip=%s",
        batch.id,
        batch.status,
        batch.succeeded_items,
        batch.failed_items,
        batch.skipped_items,
    )
    return batch


async def resume_batch(
    db: AsyncSession,
    *,
    batch_id: UUID,
    workspace_id: UUID,
    max_attempts: int = MAX_ATTEMPTS_PER_ITEM,
    allow_wc_write: bool = False,
) -> ProductImportBatch:
    """恢复批次：仅重试未终态项（pending/failed/prepared），已成功项跳过。

    安全语义与 ``run_batch`` 一致（P0-1 / P0-2 / R2）：
    * ``workspace_id`` **必填**，执行前强制校验批次所有权。
    * 默认不写 WC（``allow_wc_write=False``），只把可执行项推进到 ``prepared``。
    * 真实 WC 写入需 ``allow_wc_write=True``（Owner 授权）且强制 draft。

    Raises:
        BatchImportError: 批次不存在 / Workspace 不匹配。
    """
    batch = await get_batch(db, batch_id=batch_id)
    if batch is None:
        raise BatchImportError("BATCH_NOT_FOUND", f"batch {batch_id} not found")
    # resume 是**恢复**操作：允许重试未终态项（pending/prepared/failed）及 Worker
    # 中断遗留的 running 项（ChatGPT P1-1：支持 Worker 中断后的恢复）。
    # 并发写安全由底层 push_product_to_woocommerce 的**单商品行锁**保证（防重复 POST），
    # 因此这里不再用批次级 status="running" 拦截（否则预检查后/崩溃后的批次永远无法 resume）。
    # 若调用方需要严格串行，应在 API/Worker 层保证同一批次不被并发 resume。
    # P0-2 / R2：所有权校验交给 run_batch 的强制逻辑（workspace_id 必填）。
    return await run_batch(
        db,
        batch_id=batch_id,
        workspace_id=workspace_id,
        max_attempts=max_attempts,
        dry_run=False,
        allow_wc_write=allow_wc_write,
    )


async def upsert_market_price_snapshot(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    product_id: UUID,
    market: str,
    currency: str,
    list_price: float | None = None,
    sale_price: float | None = None,
    cost_price: float | None = None,
    meta: dict[str, Any] | None = None,
    source: str = "manual",
    note: str | None = None,
) -> MarketPriceSnapshot:
    """写入/更新某商品在某市场的定价快照（US/DE 独立存储）。

    Raises:
        BatchImportError: 市场不支持。
    """
    if market not in IMPORT_MARKETS:
        raise BatchImportError("UNSUPPORTED_MARKET", f"market must be one of {IMPORT_MARKETS}")

    existing = (
        await db.execute(
            select(MarketPriceSnapshot).where(
                MarketPriceSnapshot.product_id == product_id,
                MarketPriceSnapshot.market == market,
            )
        )
    ).scalar_one_or_none()

    from decimal import Decimal

    def _dec(v: float | None) -> Decimal | None:
        return None if v is None else Decimal(str(v))

    if existing is None:
        snap = MarketPriceSnapshot(
            workspace_id=workspace_id,
            product_id=product_id,
            market=market,
            currency=currency,
            list_price=_dec(list_price),
            sale_price=_dec(sale_price),
            cost_price=_dec(cost_price),
            meta=meta or {},
            source=source,
            note=note,
        )
        db.add(snap)
    else:
        existing.currency = currency
        existing.list_price = _dec(list_price)
        existing.sale_price = _dec(sale_price)
        existing.cost_price = _dec(cost_price)
        existing.meta = meta or {}
        existing.source = source
        existing.note = note

    await db.commit()
    return existing if existing is not None else snap  # type: ignore[possibly-undefined]
