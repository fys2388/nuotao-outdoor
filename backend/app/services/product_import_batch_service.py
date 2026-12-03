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
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
        product = (await db.execute(select(Product).where(Product.id == pid))).scalar_one_or_none()
        if product is None:
            # 商品不存在：直接建一个 skipped 项记录，不抛错（不阻塞整批）。
            item = ProductImportBatchItem(
                workspace_id=workspace_id,
                batch_id=batch.id,
                product_id=pid,
                dedupe_key=f"{pid}",
                sku="UNKNOWN",
                name="(product not found)",
                status="skipped",
                last_error="product not found at batch creation",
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


async def list_batch_items(db: AsyncSession, *, batch_id: UUID) -> list[ProductImportBatchItem]:
    """列出批次内所有商品项。"""
    res = await db.execute(
        select(ProductImportBatchItem)
        .where(ProductImportBatchItem.batch_id == batch_id)
        .order_by(ProductImportBatchItem.created_at.asc())
    )
    return list(res.scalars().all())


async def _recount_and_advance(db: AsyncSession, batch: ProductImportBatch) -> None:
    """按商品项实时状态回填批次计数，并推进批次状态机。"""
    items = await list_batch_items(db, batch_id=batch.id)
    total = len(items)
    succeeded = sum(1 for i in items if i.status == "succeeded")
    failed = sum(1 for i in items if i.status == "failed")
    skipped = sum(1 for i in items if i.status == "skipped")
    pending_or_running = sum(1 for i in items if i.status in ("pending", "running"))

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
    max_attempts: int = MAX_ATTEMPTS_PER_ITEM,
    dry_run: bool = False,
) -> ProductImportBatch:
    """执行批次：逐个（并发=1）推送商品项，实时更新商品级状态。

    Args:
        db: 异步会话。
        batch_id: 批次 ID。
        max_attempts: 单项最大尝试次数。
        dry_run: 仅编排与状态推进，不真正推 WC（用于测试/预演）。

    Returns:
        更新后的批次实体。

    Raises:
        BatchImportError: 批次不存在或已在终态不可再跑。
    """
    batch = await get_batch(db, batch_id=batch_id)
    if batch is None:
        raise BatchImportError("BATCH_NOT_FOUND", f"batch {batch_id} not found")
    if batch.status in ("cancelled",):
        raise BatchImportError("BATCH_CANCELLED", "cannot run a cancelled batch")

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
        if item.attempt_count >= max_attempts:
            item.status = "failed"
            item.last_error = item.last_error or f"exceeded max attempts ({max_attempts})"
            await _recount_and_advance(db, batch)
            await db.commit()
            continue

        item.status = "running"
        item.attempt_count += 1
        await db.commit()

        try:
            if dry_run:
                result: dict[str, Any] = {"success": True, "action": "dry_run"}
            else:
                result = await push_product_to_woocommerce(str(item.product_id), db)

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

    # 收尾：推进批次状态 + finished_at。
    await _recount_and_advance(db, batch)
    pending_left = any(i.status in ("pending", "running") for i in await list_batch_items(db, batch_id=batch.id))
    if not pending_left:
        from datetime import (
            datetime as _dt2,
            timezone as _tz2,
        )

        batch.finished_at = _dt2.now(_tz2.utc)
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
    db: AsyncSession, *, batch_id: UUID, max_attempts: int = MAX_ATTEMPTS_PER_ITEM
) -> ProductImportBatch:
    """恢复批次：仅重试 pending/failed 项（幂等恢复，已成功项跳过）。"""
    batch = await get_batch(db, batch_id=batch_id)
    if batch is None:
        raise BatchImportError("BATCH_NOT_FOUND", f"batch {batch_id} not found")
    if batch.status in ("running",):
        raise BatchImportError("BATCH_RUNNING", "batch is already running")
    return await run_batch(db, batch_id=batch_id, max_attempts=max_attempts, dry_run=False)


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
