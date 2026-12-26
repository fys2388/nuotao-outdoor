"""B2B lead enquiry notification (M2.5.5).

On successful lead persistence we notify the configured internal B2B owner /
business inbox. Design rules from the spec:

- Persist the lead FIRST; notification happens after the business fact is
  committed and must never roll it back.
- Reuse the existing ``email_service`` (SMTP when configured, mock otherwise).
- A notification failure is logged as a ``b2b_lead.notification_failed`` event
  and is retryable; it does NOT surface as a submission failure to the enquirer.
- The email contains the lead reference number and a link to the
  **authenticated** internal AI OS console lead detail page. It must never
  expose the private lead to unauthenticated recipients or URLs.
- No marketing content; no invented recipient addresses. If no recipient is
  configured, notification is skipped gracefully (a configuration gap, not a
  send failure).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from app.core.config import settings
from app.services import event_service

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


def _feishu_webhook_url() -> str:
    """飞书群机器人 webhook。

    优先环境变量 ``FEISHU_WEBHOOK_URL``；未设置时复用
    ``feishu_approval_service`` 的同一常量，保证与审批通知走同一个群。
    """
    import os

    url = (os.getenv("FEISHU_WEBHOOK_URL") or "").strip()
    if url:
        return url
    try:
        from app.services.feishu_approval_service import FEISHU_WEBHOOK_URL

        return (FEISHU_WEBHOOK_URL or "").strip()
    except Exception:  # 模块不可用时视为未配置，不阻断线索落库
        return ""


def _send_text_via_app_api(text: str) -> dict[str, Any]:
    """用飞书自建应用 API 发送文本消息。

    生产实测群机器人 webhook 返回 ``code=19007 Bot Not Enabled``（机器人被禁用），
    因此优先走自建应用：需要 ``FEISHU_APP_ID`` / ``FEISHU_APP_SECRET`` /
    ``FEISHU_CHAT_ID`` 三项环境变量。
    """
    import json
    import os

    app_id = (os.getenv("FEISHU_APP_ID") or "").strip()
    app_secret = (os.getenv("FEISHU_APP_SECRET") or "").strip()
    chat_id = (os.getenv("FEISHU_CHAT_ID") or "").strip()
    if not (app_id and app_secret and chat_id):
        return {"channel": "feishu_app", "success": False, "error": "app_credentials_missing"}
    try:
        import requests

        token_data = requests.post(
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": app_secret},
            timeout=10,
        ).json()
        token = token_data.get("tenant_access_token")
        if not token:
            return {
                "channel": "feishu_app",
                "success": False,
                "error": f"token: {str(token_data)[:120]}",
            }
        data = requests.post(
            "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=utf-8",
            },
            json={
                "receive_id": chat_id,
                "msg_type": "text",
                "content": json.dumps({"text": text}, ensure_ascii=False),
            },
            timeout=15,
        ).json()
        if data.get("code") == 0:
            return {"channel": "feishu_app", "success": True}
        return {"channel": "feishu_app", "success": False, "error": str(data.get("msg"))[:150]}
    except Exception as exc:  # 通知失败绝不能影响线索落库
        return {"channel": "feishu_app", "success": False, "error": str(exc)[:150]}


async def _notify_via_feishu(lead) -> dict[str, Any]:
    """推送新询盘提醒到飞书。

    优先自建应用 API（群机器人 webhook 在生产实测已失效），失败再降级 webhook。

    消息里**不包含联系人姓名/邮箱/电话**，只给参考号、公司、国家、业务类型
    与受保护的控制台链接 —— 与邮件通道的脱敏口径一致。
    """
    text = (
        f"【B2B 新询盘】{lead.reference_number}\n"
        f"公司: {lead.company_name}\n"
        f"国家: {lead.country}\n"
        f"业务类型: {lead.business_type}\n"
        f"请在控制台查看并处理: {_lead_detail_url(lead.id)}"
    )

    app_result = _send_text_via_app_api(text)
    if app_result.get("success"):
        return app_result

    url = _feishu_webhook_url()
    if not url:
        return {**app_result, "error": f"{app_result.get('error')}; no_webhook_configured"}
    try:
        import requests

        resp = requests.post(
            url,
            json={"msg_type": "text", "content": {"text": text}},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("code") == 0 or data.get("StatusCode") == 0:
                return {"channel": "feishu_webhook", "success": True}
        return {
            "channel": "feishu_webhook",
            "success": False,
            "error": f"http {resp.status_code}: {resp.text[:120]}",
            "app_error": app_result.get("error"),
        }
    except Exception as exc:  # 通知失败绝不能影响线索落库
        return {
            "channel": "feishu_webhook",
            "success": False,
            "error": str(exc)[:200],
            "app_error": app_result.get("error"),
        }

# M2.5.5 security: the Subject line interpolates visitor-submitted fields
# (company_name). SMTP headers must never contain CR/LF or NUL/Tab (header
# injection into Bcc/Cc/To). We strip control chars for the header copy only;
# the stored lead.company_name (DB value) is never modified.
_SUBJECT_MAX_LEN = 120


def _sanitize_subject_field(value: Any, max_len: int = _SUBJECT_MAX_LEN) -> str:
    """Return a header-safe copy of a visitor-submitted field.

    - Removes ASCII control chars (C0: \\r \\n \\0 \\t and other < 0x20 / 0x7f)
      and Unicode C1 control chars (U+0080-U+009F) so they cannot inject extra
      SMTP headers (Bcc/Cc/To).
    - Preserves legitimate non-ASCII / Unicode company names (only control
      characters are removed, not non-ASCII text or letters/accents).
    - Applies a max-length cap to keep the Subject bounded.
    - Does NOT mutate the stored DB value (caller passes a copy).
    """
    text = "" if value is None else str(value)
    cleaned = "".join(ch for ch in text if ord(ch) >= 0x20 and ch != "\x7f" and not (0x80 <= ord(ch) <= 0x9F))
    return cleaned.strip()[:max_len]


def _recipients() -> list[str]:
    raw = (settings.b2b_lead_notify_emails or "").strip()
    if not raw:
        return []
    return [e.strip().lower() for e in raw.split(",") if e.strip()]


def _lead_detail_url(lead_id: UUID) -> str:
    base = (settings.console_base_url or "").rstrip("/")
    return f"{base}/b2b/leads/{lead_id}"


async def notify_new_lead(db: AsyncSession, lead) -> dict[str, Any]:
    """Notify internal B2B owner(s) of a new public enquiry.

    Returns a result dict describing the outcome. Never raises: notification
    failure must not roll back the persisted lead.
    """
    recipients = _recipients()
    if not recipients:
        logger.info(
            "B2B lead email notification skipped (no recipient configured): %s; "
            "falling back to Feishu webhook",
            lead.reference_number,
        )

    # Lazy import to avoid a hard dependency cycle at module load.
    from app.services.email_service import get_email_service

    subject = f"[B2B Lead] New enquiry {lead.reference_number} - {_sanitize_subject_field(lead.company_name)}"
    subject = subject[:_SUBJECT_MAX_LEN]
    detail_url = _lead_detail_url(lead.id)
    text_content = (
        f"A new B2B enquiry was submitted from the public website.\n\n"
        f"Reference: {lead.reference_number}\n"
        f"Company: {lead.company_name}\n"
        f"Country: {lead.country}\n"
        f"Business type: {lead.business_type}\n\n"
        f"Open the authenticated AI OS console to action it:\n{detail_url}\n\n"
        f"(Full contact details and enquiry message are available in the console "
        f"after sign-in; they are intentionally not included in this email.)"
    )
    html_content = (
        "<p>A new B2B enquiry was submitted from the public website.</p>"
        f"<ul><li><b>Reference:</b> {lead.reference_number}</li>"
        f"<li><b>Company:</b> {lead.company_name}</li>"
        f"<li><b>Country:</b> {lead.country}</li>"
        f"<li><b>Business type:</b> {lead.business_type}</li></ul>"
        f'<p><a href="{detail_url}">Open in AI OS console (sign-in required)</a></p>'
        '<p style="color:#666">Full contact details and the enquiry message are '
        "available in the console after sign-in and are intentionally not emailed.</p>"
    )

    results: list[dict[str, Any]] = []
    any_success = False
    if recipients:
        email_service = get_email_service()
        for to_email in recipients:
            try:
                result = await email_service.send_email(
                    to_email=to_email,
                    subject=subject,
                    html_content=html_content,
                    text_content=text_content,
                    metadata={"lead_id": str(lead.id), "reference_number": lead.reference_number},
                )
            except Exception as exc:  # never propagate: notification must not roll back the lead
                result = {"to": to_email, "success": False, "error": str(exc)}
            results.append(result)
            if result.get("success"):
                any_success = True

    # 邮件通道不可用（未配 SMTP / 未配收件人 / 全部失败）时走飞书兜底。
    # 生产实测 SMTP 与 b2b_lead_notify_emails 均未配置：若不兜底，
    # 真实询盘会静默躺在库里无人知晓（email_service 的 mock 模式还返回 success）。
    if not any_success:
        feishu_result = await _notify_via_feishu(lead)
        results.append(feishu_result)
        if feishu_result.get("success"):
            any_success = True

    # M440-05: record notification lifecycle on the lead so failures are
    # traceable and retryable. Never includes PII.
    lead.notify_attempts = int(lead.notify_attempts or 0) + 1
    lead.notify_status = "sent" if any_success else "failed"
    if any_success:
        from datetime import datetime, timezone

        lead.notified_at = datetime.now(timezone.utc)
        lead.notify_last_error = None
    else:
        last_error = next(
            (r.get("error") for r in results if not r.get("success")),
            "all recipients failed",
        )
        lead.notify_last_error = str(last_error)[:500]
    await db.commit()

    if not any_success:
        # Append-only audit event; retryable. Contains reference only, no PII.
        await event_service.create_event(
            db,
            workspace_id=lead.workspace_id,
            event_type="b2b_lead.notification_failed",
            entity_type="b2b_lead",
            entity_id=str(lead.id),
            payload={
                "reference_number": lead.reference_number,
                "recipients": recipients,
                "retryable": True,
            },
        )

    return {
        "skipped": False,
        "success": any_success,
        "recipients": recipients,
        "results": results,
    }


async def retry_pending_lead_notifications(
    db: AsyncSession,
    *,
    limit: int = 10,
    max_attempts: int = 5,
) -> dict[str, Any]:
    """补发历史未通知的 B2B 线索。

    生产实测：``b2b_lead_notify_emails`` 与 SMTP 均未配置，线索提交时通知被
    跳过，``notify_status`` 一直是 ``None``。本函数由调度器周期调用，把历史
    线索补发到飞书通道；连续 ``max_attempts`` 次仍失败才放弃，避免无限重试。
    """
    from sqlalchemy import or_, select

    from app.core.workspace import DEFAULT_WORKSPACE_ID
    from app.models.b2b_leads import B2BLead

    rows = (
        (
            await db.execute(
                select(B2BLead)
                .where(
                    B2BLead.workspace_id == DEFAULT_WORKSPACE_ID,
                    or_(
                        B2BLead.notify_status.is_(None),
                        B2BLead.notify_status == "failed",
                    ),
                    or_(
                        B2BLead.notify_attempts.is_(None),
                        B2BLead.notify_attempts < max_attempts,
                    ),
                )
                .order_by(B2BLead.created_at.asc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )

    sent = 0
    failed = 0
    for lead in rows:
        try:
            result = await notify_new_lead(db, lead)
        except Exception as exc:  # 单条失败不阻断其余
            logger.warning("补发 B2B 线索通知失败 %s: %s", lead.reference_number, exc)
            failed += 1
            continue
        if result.get("success"):
            sent += 1
        else:
            failed += 1

    return {"scanned": len(rows), "sent": sent, "failed": failed}
