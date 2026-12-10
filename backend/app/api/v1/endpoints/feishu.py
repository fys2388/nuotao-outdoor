"""飞书回调端点 — 接收用户在飞书卡片上的按钮点击，自动审批建议。

端点: POST /api/v1/feishu/card-callback

飞书配置:
1. 飞书自建应用后台 → 事件订阅 → 请求地址填写此端点 URL
2. 开启「卡片动作回调」事件（card.action.trigger）
3. 首次配置时飞书会发送 URL 验证挑战，此端点自动响应
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.services import agent_suggestion_service
from app.services.execution_router import execute_suggestion

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/feishu", tags=["飞书集成"])


def _build_updated_card(
    *,
    title: str,
    suggestion_id: int,
    agent_name: str,
    risk_level: str,
    description: str,
    action: str,
    operator: str,
) -> dict:
    """构建审批后的更新卡片（移除按钮，显示审批结果）。"""
    if action == "approve":
        status_text = "✅ 已批准"
        status_color = "green"
        action_label = "已批准并进入执行队列"
    else:
        status_text = "❌ 已拒绝"
        status_color = "red"
        action_label = "已拒绝"

    card = {
        "config": {"wide_screen_mode": True},
        "header": {
            "title": {"tag": "plain_text", "content": f"{status_text} | {title[:40]}"},
            "template": status_color,
        },
        "elements": [
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": (
                        f"**标题**: {title}\n"
                        f"**建议 ID**: {suggestion_id}\n"
                        f"**来源 Agent**: {agent_name}\n"
                        f"**风险等级**: {risk_level.upper()}"
                    ),
                },
            },
            {"tag": "hr"},
            {
                "tag": "div",
                "text": {"tag": "lark_md", "content": f"**建议内容**: {description[:200]}"},
            },
            {"tag": "hr"},
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": (
                        f"**操作**: {action_label}\n"
                        f"**操作人**: {operator}\n"
                        f"**时间**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                    ),
                },
            },
            {
                "tag": "note",
                "elements": [
                    {"tag": "plain_text", "content": "此建议已处理，按钮已禁用"}
                ],
            },
        ],
    }
    # 飞书卡片回调要求用 type:raw + data 包裹卡片内容
    return {"type": "raw", "data": card}


async def _execute_suggestion_async(suggestion_id: int) -> None:
    """异步执行单条建议（批准后立即执行，不阻塞回调响应）。"""
    try:
        # E-16.2 (方案 A): 延迟获取 session factory，避免模块导入期创建引擎。
        # 本函数由 asyncio.create_task 在回调处理时启动（运行时），非导入期执行；
        # 模块顶部改为只导入 get_db（FastAPI Depends 注入），不触发 database.__getattr__。
        from app.core.database import async_session_factory
        async with async_session_factory() as session:
            result = await execute_suggestion(session, suggestion_id)
            await session.commit()
            logger.info("建议 %s 即时执行完成: %s", suggestion_id, result)
    except Exception as e:
        logger.exception("建议 %s 即时执行失败: %s", suggestion_id, e)


@router.post("/card-callback")
async def feishu_card_callback(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """接收飞书卡片动作回调（用户点击批准/拒绝按钮）。"""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    # 1. 飞书 URL 验证挑战（首次配置回调地址时）
    if body.get("type") == "url_verification":
        challenge = body.get("challenge", "")
        logger.info("飞书 URL 验证挑战: %s", challenge[:20])
        return {"challenge": challenge}

    # 2. 卡片动作回调（支持两种格式：卡片回调顶层type / 事件订阅header.event_type）
    header = body.get("header", {})
    event = body.get("event", {})
    event_type = body.get("type", "") or header.get("event_type", "")

    if event_type != "card.action.trigger":
        logger.info("忽略非卡片动作事件: type=%s header_event_type=%s", body.get("type"), header.get("event_type"))
        return {"code": 0, "msg": "ignored"}

    # 解析按钮值
    action_data = event.get("action", {}).get("value", {})
    action = action_data.get("action", "")
    suggestion_id = action_data.get("suggestion_id")
    operator = event.get("operator", {}).get("name", "飞书用户")

    logger.info(
        "飞书卡片回调: suggestion_id=%s action=%s operator=%s",
        suggestion_id, action, operator,
    )

    if not suggestion_id or action not in ("approve", "reject", "view"):
        return {"code": 1, "msg": "invalid action or suggestion_id"}

    # 查看详情（不改变状态）
    if action == "view":
        suggestion = await agent_suggestion_service.get_suggestion(db, int(suggestion_id))
        if not suggestion:
            return {"code": 1, "msg": "suggestion not found"}
        return {
            "code": 0,
            "data": {
                "id": suggestion.id,
                "title": suggestion.title,
                "description": suggestion.description,
                "status": suggestion.status,
                "agent_id": suggestion.agent_id,
                "suggestion_type": suggestion.suggestion_type,
                "risk_level": suggestion.risk_level,
            },
        }

    # 批准或拒绝
    try:
        # 幂等性检查：先获取建议当前状态，避免重复处理
        existing = await agent_suggestion_service.get_suggestion(db, int(suggestion_id))
        if not existing:
            return {"code": 1, "msg": "suggestion not found"}

        title = existing.title or f"建议 #{suggestion_id}"
        agent_name = existing.agent_id or "unknown"
        risk_level = existing.risk_level or "medium"
        description = existing.description or ""

        if action == "approve":
            # 如果已经批准过，直接返回更新后的卡片，不重复处理
            if existing.status in ("approved", "executing", "executed", "execution_failed"):
                logger.info("建议 %s 已处于 %s 状态，跳过重复批准", suggestion_id, existing.status)
                updated_card = _build_updated_card(
                    title=title, suggestion_id=int(suggestion_id),
                    agent_name=agent_name, risk_level=risk_level,
                    description=description, action="approve", operator=operator,
                )
                return {
                    "toast": {"type": "info", "content": "该建议已批准，无需重复操作"},
                    "card": updated_card,
                }
            result = await agent_suggestion_service.approve_suggestion(
                db, int(suggestion_id), approved_by=operator
            )
            logger.info("建议 %s 已通过飞书审批，立即触发执行", suggestion_id)
            # 批准后立即异步执行（不阻塞回调响应）
            asyncio.create_task(_execute_suggestion_async(int(suggestion_id)))
        else:  # reject
            # 如果已经拒绝过，直接返回更新后的卡片
            if existing.status == "rejected":
                logger.info("建议 %s 已拒绝，跳过重复处理", suggestion_id)
                updated_card = _build_updated_card(
                    title=title, suggestion_id=int(suggestion_id),
                    agent_name=agent_name, risk_level=risk_level,
                    description=description, action="reject", operator=operator,
                )
                return {
                    "toast": {"type": "info", "content": "该建议已拒绝，无需重复操作"},
                    "card": updated_card,
                }
            result = await agent_suggestion_service.reject_suggestion(
                db, int(suggestion_id), rejected_by=operator, reason="飞书卡片拒绝"
            )
            logger.info("建议 %s 已通过飞书拒绝", suggestion_id)

        # 构建更新后的卡片并返回（卡片内原地更新，不发新消息）
        updated_card = _build_updated_card(
            title=title, suggestion_id=int(suggestion_id),
            agent_name=agent_name, risk_level=risk_level,
            description=description, action=action, operator=operator,
        )
        toast_type = "success" if action == "approve" else "warning"
        toast_content = "已批准并进入执行队列" if action == "approve" else "已拒绝"
        return {
            "toast": {"type": toast_type, "content": toast_content},
            "card": updated_card,
        }
    except Exception as e:
        logger.exception("飞书回调处理失败: suggestion_id=%s", suggestion_id)
        return {
            "toast": {"type": "error", "content": f"操作失败: {str(e)[:50]}"},
        }


@router.get("/approval-test")
async def approval_test():
    """测试端点：发送一张测试审批卡片到飞书。"""
    from app.services.feishu_approval_service import send_approval_card

    result = send_approval_card(
        suggestion_id=99999,
        title="测试审批卡片",
        description="这是一张测试卡片，用于验证飞书审批流程是否正常工作。点击批准或拒绝按钮测试回调。",
        agent_name="Test Agent",
        suggestion_type="business_insight",
        risk_level="low",
        execution_params={"test_param": "test_value", "foo": "bar"},
    )
    return result


@router.get("/trigger-product-test")
async def trigger_product_test(db: AsyncSession = Depends(get_db)):
    """测试端点：手动创建一条真实测试建议，验证完整流程（创建→飞书推送→审批→执行）。"""
    from app.services import agent_suggestion_service

    try:
        # 直接创建一条真实的选品建议（不依赖产品数据）
        suggestion = await agent_suggestion_service.create_suggestion(
            db,
            agent_id="product_analyst",
            suggestion_type="product_optimization",
            title="【测试】户外露营灯选品建议：高流明可充电款",
            description=(
                "基于户外品类趋势分析，建议新增高流明可充电露营灯SKU。"
                "目标售价 $29.99，预计毛利率 45%，月销预期 500+ 件。"
                "建议立即启动1688选品和样品采购流程。"
            ),
            execution_params={
                "category": "camping_lights",
                "target_price": 29.99,
                "expected_margin": 0.45,
                "expected_monthly_sales": 500,
                "action": "start_sourcing",
            },
            execution_action="start_product_sourcing",
            expected_impact="新增SKU，月营收预期 +$15000",
            priority="high",
            risk_level="low",
        )
        await db.commit()
        return {
            "success": True,
            "message": "测试建议已创建，飞书审批卡片已推送",
            "suggestion_id": suggestion.id,
            "title": suggestion.title,
            "status": suggestion.status,
        }
    except Exception as e:
        logger.exception("测试建议创建失败")
        return {"success": False, "error": str(e)}
