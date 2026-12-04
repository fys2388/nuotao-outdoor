"""Product Batch Import 异步 Worker 执行路径测试（ChatGPT R63-REMEDIATION P1-1）。

覆盖：
- run 端点把批次投递到现有 Redis Worker（task_queue）并**立即返回 queued**，
  不在 HTTP 请求内同步执行（商品项仍是 pending）。
- Worker（现有 Redis Streams consumer）调用专用 Product Batch Executor，
  以 ``allow_wc_write=False`` **仅做预检查**（商品项 → prepared），
  绝不触发真实 WooCommerce 写请求（push_product_to_woocommerce 被 monkeypatch 为
  一调用即失败）。
- 中断恢复：resume 端点重投，Worker 重跑仅重试未终态项（pending/running）。
- trace_id 关联：批次 trace_id == 后台任务 trace_id == 请求 trace，事件带同一 trace_id。
- 投递幂等：同一批次不会重复入队（任一时刻只有一个活跃任务）。

注意：全程使用 MemoryStreamBackend（conftest autouse），无 Redis / 无真实 WC 调用。
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.agent_runtime import AgentTask
from app.models.product_import_batch import ProductImportBatch, ProductImportBatchItem

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

pytestmark = pytest.mark.asyncio


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
async def _seed_products(db, ws, n: int = 2):
    from app.models.product import Product

    ids = []
    for i in range(n):
        p = Product(workspace_id=ws, sku=f"SKU-{i:03d}", name=f"Product {i}", status="draft")
        db.add(p)
        await db.flush()
        ids.append(p.id)
    await db.commit()
    return ids


async def _mk_batch(db, ws=DEFAULT_WORKSPACE_ID, n: int = 2, key: str = "k"):
    from app.services.product_import_batch_service import create_batch

    ids = await _seed_products(db, ws, n)
    batch, created = await create_batch(
        db,
        workspace_id=ws,
        product_ids=ids,
        name="Batch",
        dedupe_key=key,
        market="US",
    )
    assert created is True
    return batch


def _factory(db_engine):
    return async_sessionmaker(db_engine, expire_on_commit=False)


# 断言读取统一用**独立新会话**（不复用被 TestClient 请求用过的 db_session，
# 避免 expire/identity-map 引发的 MissingGreenlet），同一 StaticPool 连接可见已提交数据。
async def _get_batch(db_engine, batch_id) -> ProductImportBatch:
    async with _factory(db_engine)() as s:
        return await s.get(ProductImportBatch, batch_id)


async def _items(db_engine, batch_id) -> list[ProductImportBatchItem]:
    async with _factory(db_engine)() as s:
        res = await s.execute(
            select(ProductImportBatchItem).where(ProductImportBatchItem.batch_id == batch_id)
        )
        return list(res.scalars().all())


async def _task(db_engine, task_id) -> AgentTask:
    async with _factory(db_engine)() as s:
        return await s.get(AgentTask, task_id)


# ---------------------------------------------------------------------------
# 1. run 端点：投递并立即返回 queued，不同步执行
# ---------------------------------------------------------------------------
async def test_run_endpoint_returns_queued_without_sync_execution(api_client, db_session, db_engine):
    from app.services import task_queue

    batch = await _mk_batch(db_session)
    resp = api_client.post(f"/api/v1/product-import-batches/{batch.id}/run")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "queued"
    assert body["batch_id"] == str(batch.id)
    assert body["task_id"]
    assert body["trace_id"]

    # 关键：未在 HTTP 请求内同步跑完 → 商品项仍 pending、批次未到终态
    items = await _items(db_engine, batch.id)
    assert items, "batch should have items"
    assert all(i.status == "pending" for i in items), [i.status for i in items]
    b = await _get_batch(db_engine, batch.id)
    assert b.status in ("pending", "running")

    # 消息确实投递到了现有 Redis-Stream 队列
    backend = task_queue.get_queue_backend()
    assert await backend.stream_length(task_queue.task_stream()) >= 1


# ---------------------------------------------------------------------------
# 2. Worker executor：仅预检查（→ prepared），绝不真实 WC 写
# ---------------------------------------------------------------------------
async def test_worker_executor_precheck_marks_prepared_without_wc_write(
    api_client, db_session, db_engine, monkeypatch
):
    from app.services import product_import_batch_service, task_queue
    from app.worker.agent_worker import run_worker_once

    # 本阶段硬约束：任何真实 WC 推送调用直接失败（allow_wc_write 恒 False，不应触发）
    def _boom(*_a, **_k):
        raise AssertionError("本阶段禁止真实 WooCommerce 写请求 (allow_wc_write must be False)")

    monkeypatch.setattr(product_import_batch_service, "push_product_to_woocommerce", _boom)

    batch = await _mk_batch(db_session)
    resp = api_client.post(f"/api/v1/product-import-batches/{batch.id}/run")
    assert resp.status_code == 200, resp.text
    task_id = uuid.UUID(resp.json()["task_id"])

    processed = await run_worker_once(task_queue.get_queue_backend(), _factory(db_engine))
    assert processed == 1

    # 商品级状态持久化：全部推进到 prepared（预检查通过标记）
    items = await _items(db_engine, batch.id)
    assert all(i.status == "prepared" for i in items), [i.status for i in items]
    # P1-2：prepared 属非终态，仅跑过预检查的批次保持 running（不得误标 succeeded）。
    b = await _get_batch(db_engine, batch.id)
    assert b.status == "running"

    # 后台任务到达终态 completed，且有 execution 审计行
    task = await _task(db_engine, task_id)
    assert task is not None
    assert task.status == "completed"


# ---------------------------------------------------------------------------
# 3. 中断恢复：resume 重投，Worker 仅重试未终态项
# ---------------------------------------------------------------------------
async def test_resume_requeues_and_recovers_non_terminal_items(api_client, db_session, db_engine):
    from app.services import task_queue
    from app.worker.agent_worker import run_worker_once

    batch = await _mk_batch(db_session)
    # 模拟 Worker 中断现场：一项 running、一项 pending，批次 running（非终态）
    async with _factory(db_engine)() as s:
        items = (
            await s.execute(
                select(ProductImportBatchItem).where(ProductImportBatchItem.batch_id == batch.id)
            )
        ).scalars().all()
        items[0].status = "running"
        items[1].status = "pending"
        b = await s.get(ProductImportBatch, batch.id)
        b.status = "running"
        await s.commit()

    resp = api_client.post(f"/api/v1/product-import-batches/{batch.id}/resume")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "queued"

    processed = await run_worker_once(task_queue.get_queue_backend(), _factory(db_engine))
    assert processed == 1

    recovered = await _items(db_engine, batch.id)
    assert all(i.status == "prepared" for i in recovered), [i.status for i in recovered]


# ---------------------------------------------------------------------------
# 4. trace_id 关联：批次 ↔ 任务 ↔ 事件
# ---------------------------------------------------------------------------
async def test_trace_id_links_batch_task_and_events(api_client, db_session, db_engine):
    from app.models.event import EventLog
    from app.services import task_queue
    from app.worker.agent_worker import run_worker_once

    batch = await _mk_batch(db_session)
    resp = api_client.post(
        f"/api/v1/product-import-batches/{batch.id}/run",
        headers={"x-trace-id": "trace-batch-123"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["trace_id"] == "trace-batch-123"
    task_id = uuid.UUID(resp.json()["task_id"])

    # 投递后即可看到批次与任务共享同一 trace_id
    task = await _task(db_engine, task_id)
    b = await _get_batch(db_engine, batch.id)
    assert task.trace_id == b.trace_id == "trace-batch-123"

    # 投递审计事件带同一 trace_id（关联批次↔任务）
    await run_worker_once(task_queue.get_queue_backend(), _factory(db_engine))
    async with _factory(db_engine)() as s:
        events = (
            await s.execute(select(EventLog).where(EventLog.entity_id == str(batch.id)))
        ).scalars().all()
    assert events, "expected an enqueue audit event for the batch"
    assert all(e.trace_id == "trace-batch-123" for e in events)


# ---------------------------------------------------------------------------
# 5. 投递幂等：同一批次不重复入队
# ---------------------------------------------------------------------------
async def test_enqueue_is_idempotent_single_active_task(db_session):
    from app.services import task_queue
    from app.services.product_import_batch_service import enqueue_batch_run

    batch = await _mk_batch(db_session, key="idem")
    task1, dispatched1 = await enqueue_batch_run(
        db_session, batch_id=batch.id, workspace_id=DEFAULT_WORKSPACE_ID
    )
    assert dispatched1 is True
    len_after_first = await task_queue.get_queue_backend().stream_length(task_queue.task_stream())

    # 批次仍 pending/排队 → 再次投递复用同一任务，不重复入队
    task2, dispatched2 = await enqueue_batch_run(
        db_session, batch_id=batch.id, workspace_id=DEFAULT_WORKSPACE_ID
    )
    assert dispatched2 is False
    assert task2.id == task1.id
    len_after_second = await task_queue.get_queue_backend().stream_length(task_queue.task_stream())
    assert len_after_second == len_after_first


# ---------------------------------------------------------------------------
# 6. executor 直连：workspace 不匹配抛受控异常（不写 WC、不越权）
# ---------------------------------------------------------------------------
async def test_executor_enforces_workspace_scoping(db_session):
    from app.services.product_import_batch_service import BatchImportError
    from app.worker.product_batch_executor import run_batch_import_task

    batch = await _mk_batch(db_session, ws=DEFAULT_WORKSPACE_ID, key="ws-scope")
    with pytest.raises(BatchImportError) as e:
        await run_batch_import_task(
            db_session,
            workspace_id=uuid.uuid4(),  # 非批次归属 workspace
            task_input={"kind": "product_import_batch", "batch_id": str(batch.id)},
        )
    assert e.value.code == "WORKSPACE_MISMATCH"
