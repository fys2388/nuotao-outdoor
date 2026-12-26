"""AI 选品批量评估任务。

对 ``status='candidate'`` 的商品逐个运行 LangGraph 选品流水线
（``run_selection_workflow``），产出评估建议并写入审批队列。

设计要点
--------
* **人审优先**：流水线产出状态为 ``waiting_approval``，进入人工审批队列，
  不会自动执行发货/改价/退款等业务动作（AGENTS.md 3.1）。
* **可审计**：每次运行都会写 ``ai_agent_runs``（输入/规划/工具调用/输出/成本）。
* **去重**：24 小时内已评估过的商品跳过，避免重复消耗 LLM 配额。
* **批量上限**：每次最多评估 ``SELECTION_AI_BATCH_LIMIT`` 个（默认 2），
  单个商品约 60 秒，避免单轮调度占用过长。
* **失败隔离**：单个商品失败不影响其余商品，失败原因汇总返回。
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.workspace import DEFAULT_WORKSPACE_ID
from app.models.agent import AiAgentRun
from app.models.product import Product
from app.services.selection_pipeline import run_selection_workflow

logger = logging.getLogger(__name__)

DEFAULT_BATCH_LIMIT = 2
DEDUP_WINDOW_HOURS = 24


def _batch_limit() -> int:
    """每次评估的商品数上限（可通过环境变量覆盖）。"""
    try:
        v = int(os.getenv("SELECTION_AI_BATCH_LIMIT", str(DEFAULT_BATCH_LIMIT)))
    except ValueError:
        v = DEFAULT_BATCH_LIMIT
    return max(1, min(v, 10))


async def _recently_evaluated_ids(session: AsyncSession) -> set[str]:
    """返回最近 24 小时内已评估过的 product_id 集合。"""
    since = datetime.now(UTC) - timedelta(hours=DEDUP_WINDOW_HOURS)
    rows = (
        await session.execute(
            select(AiAgentRun.input)
            .where(
                AiAgentRun.workspace_id == DEFAULT_WORKSPACE_ID,
                AiAgentRun.created_at >= since,
            )
            .order_by(AiAgentRun.id.desc())
            .limit(200)
        )
    ).scalars().all()

    ids: set[str] = set()
    for payload in rows:
        if isinstance(payload, dict):
            pid = payload.get("product_id")
            if pid:
                ids.add(str(pid))
    return ids


async def run_selection_ai_batch(
    session: AsyncSession,
    *,
    limit: int | None = None,
    target_market: str = "US",
) -> dict[str, Any]:
    """批量评估 candidate 商品。返回汇总结果。"""
    batch_limit = limit or _batch_limit()

    evaluated = await _recently_evaluated_ids(session)
    stmt = (
        select(Product)
        .where(
            Product.workspace_id == DEFAULT_WORKSPACE_ID,
            Product.status == "candidate",
        )
        .order_by(Product.created_at.desc())
        .limit(batch_limit + len(evaluated) + 5)
    )
    candidates = (await session.execute(stmt)).scalars().all()

    todo = [p for p in candidates if str(p.id) not in evaluated][:batch_limit]

    results: list[dict[str, Any]] = []
    for product in todo:
        try:
            state = await run_selection_workflow(
                session,
                workspace_id=DEFAULT_WORKSPACE_ID,
                product_id=product.id,
                product_name=getattr(product, "name", None),
                category=getattr(product, "category", None),
                target_market=target_market,
                dry_run=False,
            )
            d = state if isinstance(state, dict) else getattr(state, "__dict__", {})
            results.append(
                {
                    "product_id": str(product.id),
                    "status": str(d.get("status", "")),
                    "trace_id": str(d.get("trace_id", "")),
                    "ok": True,
                }
            )
            logger.info(
                "选品评估完成: %s (%s) -> %s",
                product.id,
                getattr(product, "name", ""),
                d.get("status"),
            )
        except Exception as exc:  # noqa: BLE001 - 单个失败不阻断其余
            results.append(
                {
                    "product_id": str(product.id),
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:200],
                }
            )
            logger.warning("选品评估失败: %s -> %s", product.id, exc)

    return {
        "evaluated": len(results),
        "skipped_recent": len(evaluated),
        "candidates_seen": len(candidates),
        "results": results,
    }
