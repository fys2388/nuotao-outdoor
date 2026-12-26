"""把 daily_agents 的规则任务接到 LLM Agent 上。

背景
----
``app/tasks/daily_agents.py`` 里的营销/供应链/客户经理任务此前是**纯规则**：
只做 ``if 条件: 创建建议``，既不调用 LLM，也不写 ``ai_agent_runs``
（生产实测 ``ai_agent_runs`` 长期为 0）。

而 ``app/agents/`` 下已有对应的 LLM 版本：

* ``supply_chain_manager.analyze_supply_chain``
* ``marketing_manager.analyze_marketing``
* ``customer_manager.analyze_customer``

三者签名一致：``(session, *, workspace_id, context, trace_id=None, persist=True)``，
内部走 ``run_generic_agent``（Prompt → LLM Gateway → 结构化输出 → 审计落库）。

本模块提供统一桥接，供 daily_agents 在规则分支之后调用。
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

AGENT_LLM_DISPATCH = {
    "supply_chain_manager": "app.agents.supply_chain_manager:analyze_supply_chain",
    "marketing_manager": "app.agents.marketing_manager:analyze_marketing",
    "customer_manager": "app.agents.customer_manager:analyze_customer",
}


def _load_callable(spec: str):
    """按 ``module:function`` 动态导入（延迟导入避免循环依赖）。"""
    import importlib

    mod_name, fn_name = spec.split(":")
    mod = importlib.import_module(mod_name)
    return getattr(mod, fn_name)


async def run_agent_llm_analysis(
    session: AsyncSession,
    *,
    agent_id: str,
    workspace_id: UUID,
    context: dict[str, Any],
    trace_id: str | None = None,
) -> dict[str, Any]:
    """调用对应 Agent 的 LLM 版本并返回摘要。

    失败不抛异常 —— 规则分支已经产出建议，LLM 只是增强，
    失败时把原因写进返回值，不影响主流程。
    """
    spec = AGENT_LLM_DISPATCH.get(agent_id)
    if not spec:
        return {"ok": False, "error": "unknown agent_id: %s" % agent_id}

    try:
        fn = _load_callable(spec)
        result = await fn(
            session,
            workspace_id=workspace_id,
            context=context,
            trace_id=trace_id,
            persist=True,
        )
        out = result if isinstance(result, dict) else getattr(result, "__dict__", {})
        return {
            "ok": True,
            "agent_id": agent_id,
            "result_keys": list(out.keys())[:8],
        }
    except Exception as exc:  # noqa: BLE001 - 不阻断规则分支
        logger.warning("LLM 分析失败 agent=%s: %s", agent_id, exc)
        return {"ok": False, "agent_id": agent_id, "error": f"{type(exc).__name__}: {exc}"[:200]}
