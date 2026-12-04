"""Product Batch Executor (ChatGPT R63-REMEDIATION P1-1).

A dedicated, **non-LLM** background executor for product batch import tasks.
It is invoked by the agent worker's ``kind=product_import_batch`` branch (see
``app.worker.agent_worker``) and reuses the existing batch orchestration service
(``run_batch``) so the batch keeps its own per-product state machine, idempotency
and recovery semantics.

Hard constraints honoured here:
* **预检查 only**：本阶段 ``allow_wc_write`` 恒为 ``False``——executor 绝不触发真实
  WooCommerce 写请求，只把通过预检查的商品项推进到 ``prepared``。
* **workspace 强制**：把任务 payload 里的 ``workspace_id`` 透传给 ``run_batch``，
  由其在执行任何改变状态的动作之前强制校验批次归属（P0-2）。
* **复用而非新建**：不引入 Celery/Kafka/新队列，不另建执行器；只调用现有
  ``run_batch``。
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.product_import_batch_service import (
    BATCH_TASK_KIND,
    run_batch,
)

logger = logging.getLogger(__name__)

__all__ = ["BATCH_TASK_KIND", "extract_batch_id", "run_batch_import_task"]


def extract_batch_id(task_input: dict[str, Any] | None) -> UUID:
    """从任务 payload 取 batch_id（缺失/非法立即抛错，交给 Worker 重试/死信）。"""
    if not task_input or task_input.get("kind") != BATCH_TASK_KIND:
        raise ValueError("task input is not a product_import_batch task")
    raw = task_input.get("batch_id")
    if not raw:
        raise ValueError("product_import_batch task is missing batch_id")
    return UUID(str(raw))


async def run_batch_import_task(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    task_input: dict[str, Any] | None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    """执行一个批次导入后台任务：取 batch_id → run_batch（仅预检查，不写 WC）。

    Returns:
        批次执行结果摘要（batch_id / batch_status / 各计数），写入执行审计 output。

    Raises:
        ValueError: payload 缺失/非法。
        app.services.product_import_batch_service.BatchImportError: 批次不存在 /
            已取消 / Workspace 不匹配（由 Worker 决定重试或死信）。
    """
    batch_id = extract_batch_id(task_input)
    # P0-1 / 本阶段硬约束：allow_wc_write 恒为 False，只做预检查（items → prepared），
    # 绝不调用真实 WooCommerce 写接口、绝不自动 Publish / 建 Draft。
    batch = await run_batch(
        session,
        batch_id=batch_id,
        workspace_id=workspace_id,
        allow_wc_write=False,
    )
    result = {
        "batch_id": str(batch.id),
        "batch_status": batch.status,
        "total_items": batch.total_items,
        "succeeded_items": batch.succeeded_items,
        "failed_items": batch.failed_items,
        "skipped_items": batch.skipped_items,
        "wc_write": False,
    }
    logger.info(
        "product_batch_executor ran batch_id=%s status=%s trace=%s",
        batch.id,
        batch.status,
        trace_id,
    )
    return result
