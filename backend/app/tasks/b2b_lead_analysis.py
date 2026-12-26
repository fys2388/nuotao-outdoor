"""B2B 询盘线索 AI 分析。

基于 ``b2b_leads`` 数据（脱敏）调用 LLM，产出可执行的跟进建议。

背景
----
B2B 侧有 2 条真实询盘线索（``b2b_leads``），但从未被 AI 分析：

* ``b2b_agents.analyze_sales_pipeline`` 依赖 ``b2b_rfqs``（当前 0 条）
* ``b2b_agents.recommend_quote`` 依赖 RFQ + 产品价格
* ``b2b_agents.analyze_collections`` 依赖 ``b2b_invoices``（当前 0 条）

而线索本身有信息可分析：公司、国家、业务类型、感兴趣产品、预估数量、年采购额。

安全边界
--------
* **PII 脱敏**：不把 ``contact_name`` / ``email`` / ``whatsapp`` / ``wechat``
  传给 LLM，只用公司级字段。
* **只读**：不修改线索状态，只产出建议。
* **人审**：建议进入 ``pending_approval``，``manual_review``，不自动执行。
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# 只有这些状态的线索值得跟进
_ACTIVE_LEAD_STATUSES = ("new", "reviewing", "qualified", "contacted")


async def run_b2b_lead_analysis(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    limit: int = 20,
) -> dict[str, Any]:
    """分析 B2B 询盘线索，产出跟进建议（进入审批队列）。"""
    from app.models.b2b_leads import B2BLead
    from app.services import llm_gateway
    from app.services.llm_gateway import LLMRequest, parse_json_content

    rows = (
        (
            await session.execute(
                select(B2BLead)
                .where(
                    B2BLead.workspace_id == workspace_id,
                    B2BLead.status.in_(_ACTIVE_LEAD_STATUSES),
                )
                .order_by(B2BLead.created_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

    if not rows:
        return {"analyzed": 0, "reason": "no_active_leads"}

    # 脱敏 context：不含 contact_name / email / whatsapp / wechat
    leads_ctx = [
        {
            "reference": lead.reference_number,
            "company": lead.company_name,
            "country": lead.country,
            "business_type": lead.business_type,
            "products_of_interest": lead.products_of_interest,
            "estimated_order_quantity": lead.estimated_order_quantity,
            "annual_purchase_range": lead.annual_purchase_range,
            "destination_market": lead.destination_market,
            "status": lead.status,
            "created_at": lead.created_at.isoformat() if lead.created_at else None,
        }
        for lead in rows
    ]

    prompt = (
        "You are the B2B Sales Manager for Nuotao Outdoor. "
        "Analyze the following B2B inquiry leads and give actionable follow-up "
        "recommendations.\n\n"
        "Leads (contact PII removed): " + str(leads_ctx) + "\n\n"
        "Return ONLY a JSON object: "
        '{"summary": str, "action_items": [{"priority": "high|medium|low", '
        '"action": str, "timeline": str}]}\n\n'
        "Rules:\n"
        "1. Each action must name the lead reference number and a concrete next step "
        "(e.g. 'Contact LD-20261117-6B43B6 within 2 days to confirm MOQ and payment terms').\n"
        "2. At most 5 action_items.\n"
        "3. Only use data present in the context; never invent company facts.\n"
        "4. If a lead lacks the info needed to qualify it, make the action "
        "requesting that specific info.\n"
        "5. Every number must trace to the context; leave expected_impact empty "
        "when it cannot."
    )

    request = LLMRequest(
        messages=[{"role": "user", "content": prompt}],
        task_type="b2b_lead_analysis",
        max_tokens=4000,
        temperature=0.2,
    )
    response = await llm_gateway.complete(request)
    data = parse_json_content(response.content or "")

    from app.tasks.agent_llm_bridge import persist_llm_action_items

    created = await persist_llm_action_items(
        session,
        agent_id="b2b_sales_agent",
        workspace_id=workspace_id,
        output=data,
    )

    return {
        "analyzed": len(rows),
        "suggestions_created": created,
        "leads": [lead.reference_number for lead in rows[:5]],
    }
