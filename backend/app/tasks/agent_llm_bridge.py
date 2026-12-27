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

# Agent → 建议类型（必须落在 SUGGESTION_TYPES 里，否则会被降级成 other）
AGENT_SUGGESTION_TYPE = {
    "marketing_manager": "marketing_optimization",
    "supply_chain_manager": "supply_chain",
    "customer_manager": "customer_operation",
    "product_analyst": "product_optimization",
    "business_analyst": "business_insight",
    # B2B 询盘跟进（b2b_leads → 跟进建议）
    "b2b_sales_agent": "b2b_sales_follow_up",
}


def _load_callable(spec: str):
    """按 ``module:function`` 动态导入（延迟导入避免循环依赖）。"""
    import importlib

    mod_name, fn_name = spec.split(":")
    mod = importlib.import_module(mod_name)
    return getattr(mod, fn_name)


# 数据补全类动作：只读取/记录数据，不改变业务状态
_DATA_GAP_KEYWORDS = (
    "record",
    "obtain",
    "collect",
    "gather",
    "capture",
    "snapshot",
    "audit",
    "verify",
    "log ",
    "request ",
    "review ",
    "investigate",
)


def _classify_risk(action: str) -> str:
    """按动作语义分级风险。

    数据补全类（record / obtain / audit / request ...）不改业务状态，标 ``low``；
    其余（下单、改价、联系客户）标 ``medium``，一律走人工审批。

    ``create_suggestion`` 的 ``auto_approve`` 门禁只放行 ``low``，
    中高风险在 ``auto_approve_suggestion`` 内被拦下（AGENTS.md §3.3）。
    我们始终传 ``auto_approve=False``，所以这里的分级只影响
    **审批队列里的排序与优先级**，不会让任何建议自动执行。
    """
    lower = action.lower()
    if any(keyword in lower for keyword in _DATA_GAP_KEYWORDS):
        return "low"
    return "medium"


# 每个 agent 每天最多产出的建议数。
#
# 生产实测：scheduler 每 30 分钟运行一次，每次产出 2–5 条 action，而 dedup_key
# 基于 action 文本哈希 —— 文本不同就拦不住，一天累积 100+ 条。146 条待审建议
# 对 Owner 来说已经无法有效处理。限制到 20 条/天，让队列保持可读。
DAILY_LIMIT = 20


async def _count_today_suggestions(
    session: AsyncSession,
    agent_id: str,
    workspace_id: UUID,
) -> int:
    """统计今天该 agent 已创建的建议数（UTC 当天）。"""
    from datetime import UTC, datetime

    from sqlalchemy import func, select

    from app.models.agent_suggestion import AgentSuggestion

    today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    stmt = (
        select(func.count())
        .select_from(AgentSuggestion)
        .where(
            AgentSuggestion.workspace_id == workspace_id,
            AgentSuggestion.agent_id == agent_id,
            AgentSuggestion.created_at >= today_start,
        )
    )
    return int((await session.execute(stmt)).scalar() or 0)


async def persist_llm_action_items(
    session: AsyncSession,
    *,
    agent_id: str,
    workspace_id: UUID,
    output: dict[str, Any] | None,
    max_items: int = 10,
) -> int:
    """把 LLM 输出的 ``action_items`` 转成 ``agent_suggestions``（待人工审批）。

    为什么需要这一步
    ----------------
    生产实测 ``ai_agent_runs`` 已有 60 条记录，但 ``agent_suggestions`` 一直是 0：
    ``run_generic_agent`` 只把结构化输出写进审计表，**没有转成可执行建议**。
    结果是 AI 每天"分析"了，运营在审批队列里却什么都看不到 —— 闭环断在这里。

    安全边界（AGENTS.md §3.1）
    --------------------------
    * ``auto_approve=False``：LLM 建议一律进人工审批，不自动执行
    * ``execution_action="manual_review"``：不绑定任何自动执行器
    * ``risk_level="medium"``：保守分级
    * ``dedup_key`` 基于 ``agent_id + action`` 哈希，同一建议不会重复入库
    """
    if not isinstance(output, dict):
        return 0

    items = output.get("action_items")
    if not isinstance(items, list) or not items:
        return 0

    # ★ 每日上限：dedup_key 基于 action 文本哈希，LLM 每次换措辞就绕过去了。
    #   生产实测 146 条待审建议，Owner 无法有效处理。限制到 DAILY_LIMIT 条/天。
    today_count = await _count_today_suggestions(session, agent_id, workspace_id)
    remaining = max(0, DAILY_LIMIT - today_count)
    if remaining == 0:
        logger.info(
            "建议已达每日上限 agent=%s today=%d limit=%d，跳过",
            agent_id,
            today_count,
            DAILY_LIMIT,
        )
        return 0
    items = items[: min(max_items, remaining)]

    import hashlib

    from app.core.database import async_session_factory
    from app.services import agent_suggestion_service

    suggestion_type = AGENT_SUGGESTION_TYPE.get(agent_id, "other")
    summary = str(output.get("summary") or "").strip()

    # ★ 用独立 session：run_generic_agent 只 flush 不 commit，任何一步失败都会
    #   把调用方的事务留成 aborted 状态；而 create_suggestion 内部用
    #   `session.begin_nested()`（SAVEPOINT）做幂等，aborted 事务里连 SAVEPOINT
    #   都建不出来，dedup SELECT 直接报 "current transaction is aborted"，
    #   建议永远写不进去。这里开一条干净连接，与调用方事务完全隔离。
    created = 0
    async with async_session_factory() as own:
        for item in items[:max_items]:
            if not isinstance(item, dict):
                continue
            action = str(item.get("action") or "").strip()
            if not action:
                continue

            priority = str(item.get("priority") or "medium").strip().lower()
            if priority not in ("high", "medium", "low"):
                priority = "medium"

            digest = hashlib.sha256(
                f"{agent_id}:{action}".encode("utf-8")
            ).hexdigest()[:32]

            description_parts: list[str] = []
            if summary:
                description_parts.append(summary)
            description_parts.append(f"建议动作：{action}")
            for key, label in (
                ("expected_impact", "预期影响"),
                ("basis", "依据"),
                ("formula", "测算"),
                ("timeline", "时间窗"),
            ):
                value = str(item.get(key) or "").strip()
                if value:
                    description_parts.append(f"{label}：{value}")

            try:
                await agent_suggestion_service.create_suggestion(
                    own,
                    agent_id=agent_id,
                    suggestion_type=suggestion_type,
                    title=action[:120],
                    description="\n".join(description_parts)[:2000],
                    execution_params={
                        "action": action,
                        "basis": item.get("basis"),
                        "formula": item.get("formula"),
                        "timeline": item.get("timeline"),
                        "source": "llm_action_item",
                    },
                    execution_action="manual_review",
                    expected_impact=(str(item.get("expected_impact") or "")[:500] or None),
                    priority=priority,
                    risk_level=_classify_risk(action),
                    workspace_id=workspace_id,
                    source="agent_llm",
                    auto_approve=False,
                    dedup_key=f"{agent_id}:llm:{digest}",
                )
                created += 1
            except Exception as exc:  # 单条失败不影响其余
                logger.warning(
                    "LLM 建议入库失败 agent=%s action=%s: %s",
                    agent_id,
                    action[:40],
                    exc,
                )

    return created


async def _notify_new_suggestions(
    agent_id: str,
    created: int,
    output: dict[str, Any],
) -> None:
    """新建议产生后推送飞书，让 Owner 不必主动打开后台。

    复用 ``b2b_lead_notification._send_text_via_app_api``（自建应用 API，
    生产已打通；群机器人 webhook 已被禁用）。
    """
    if created <= 0:
        return
    try:
        import asyncio

        from app.core.config import settings
        from app.services.b2b_lead_notification import _send_text_via_app_api

        items = output.get("action_items") or []
        lines: list[str] = []
        for it in items[:5]:
            if isinstance(it, dict):
                title = str(it.get("action") or "")[:80]
                if title:
                    lines.append(f"- {title}")

        base = (settings.console_base_url or "").rstrip("/")
        text = (
            f"【AI 新建议】{agent_id} 产出 {created} 条待审批建议\n"
            + "\n".join(lines)
            + f"\n\n请在控制台审批: {base}/ai/suggestions"
        )
        # _send_text_via_app_api 用 requests 同步调用，放到线程里避免阻塞事件循环
        await asyncio.to_thread(_send_text_via_app_api, text)
    except Exception as exc:  # 通知失败不影响建议入库
        logger.warning("新建议飞书通知失败: %s", exc)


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

        # ★ run_generic_agent 只用 flush、不 commit：只要中间有一步失败
        #   （LLM 失败后写审计、或大 context 写 JSONB 超限），事务就变成
        #   aborted，之后任何 SQL 都报 "current transaction is aborted"，
        #   建议永远写不进去。这里先落盘、失败则回滚，保证写建议时事务干净。
        try:
            await session.commit()
        except Exception as commit_exc:  # noqa: BLE001
            logger.warning("LLM 审计落盘失败，回滚后继续: %s", commit_exc)
            await session.rollback()

        output = out.get("output")
        output = output if isinstance(output, dict) else None
        run_error = out.get("error")

        created = 0
        if output and not run_error:
            created = await persist_llm_action_items(
                session,
                agent_id=agent_id,
                workspace_id=workspace_id,
                output=output,
            )
            try:
                await session.commit()
            except Exception as commit_exc:  # noqa: BLE001
                logger.warning("建议入库提交失败: %s", commit_exc)
                await session.rollback()
                created = 0

        # 新建议推送飞书：Owner 不必主动打开后台才知道有建议待审
        if created > 0:
            await _notify_new_suggestions(agent_id, created, output or {})

        return {
            # ok 以「LLM 真的产出了结构化输出」为准：
            # run_generic_agent 把失败记在 output.error 里而不抛异常，
            # 只看没抛异常会把失败误报成成功。
            "ok": bool(output) and not run_error,
            "agent_id": agent_id,
            "result_keys": list(out.keys())[:8],
            "suggestions_created": created,
            "error": str(run_error)[:200] if run_error else None,
        }
    except Exception as exc:  # noqa: BLE001 - 不阻断规则分支
        logger.warning("LLM 分析失败 agent=%s: %s", agent_id, exc)
        return {"ok": False, "agent_id": agent_id, "error": f"{type(exc).__name__}: {exc}"[:200]}
