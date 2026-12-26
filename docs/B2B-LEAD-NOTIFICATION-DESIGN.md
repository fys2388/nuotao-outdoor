# B2B 询盘通知通道修复设计

> 版本：v1.0
> 日期：2026-12-26
> 状态：已实现，待生产验证
> 关联：AGENTS.md §1.2 最小闭环优先、§4 数据安全

---

## 1. 问题

生产实测（PR #123 诊断）：

```
--- email / B2B lead notification config ---
   smtp_host configured   = False
   smtp_username set      = False
   smtp_password set      = False
   b2b_lead_notify_emails = False
   email_service.use_mock = True

--- b2b_leads status / notify_status ---
   status=new  notify_status=None  count=2
   total = 2
```

三件事同时成立：

1. `b2b_leads` 里已有 **2 条真实询盘**（公开站点提交，status=new）
2. `b2b_lead_notify_emails` 未配置 → `notify_new_lead` 直接
   `return {"skipped": True, "reason": "no_recipient_configured"}`
3. 即使配置了收件人，SMTP 未配置时 `email_service` 走 **MOCK 模式**，
   返回 `success=True` 却只把邮件写到本地文件

**结果：真实询盘静默躺在库里，没有任何人知道。**

而 B2B 侧的 AI 能力全部依赖业务数据：

| 函数 | 依赖表 | 当前条数 |
|---|---|---|
| `analyze_sales_pipeline` | `b2b_rfqs` | 0 |
| `recommend_quote` | RFQ + 产品价格 | 0 |
| `analyze_collections` | `b2b_invoices` | 0 |

询盘不被看见 → 无法转化为 RFQ → B2B AI 永远无数据可分析。

## 2. 方案

### 2.1 飞书兜底通道

`b2b_lead_notification.py` 新增：

```python
def _feishu_webhook_url() -> str:
    """优先 FEISHU_WEBHOOK_URL；未设置时复用 feishu_approval_service 的同一常量。"""

async def _notify_via_feishu(lead) -> dict[str, Any]:
    """飞书群机器人推送新询盘提醒（文本消息）。"""
```

在 `notify_new_lead` 中：

- 未配置邮件收件人时**不再提前 return**，改为记录日志后继续
- 邮件通道全部失败（或未配置）时，调用飞书通道兜底
- 任一通道成功即 `notify_status = "sent"`

### 2.2 存量线索补发

新增 `retry_pending_lead_notifications(db, *, limit=10, max_attempts=5)`：

```python
WHERE notify_status IS NULL OR notify_status = 'failed'
  AND (notify_attempts IS NULL OR notify_attempts < max_attempts)
ORDER BY created_at ASC
LIMIT limit
```

每次最多 10 条，`max_attempts=5` 次仍失败才放弃，避免无限重试。

### 2.3 调度注册

```python
@register_scheduled_task(
    "b2b_lead_notify_pending",
    interval_minutes=30,
    description="补发历史未通知的 B2B 询盘（飞书兜底通道）",
)
async def b2b_lead_notify_pending(session: AsyncSession) -> dict[str, Any]:
    from app.services.b2b_lead_notification import retry_pending_lead_notifications
    return await retry_pending_lead_notifications(session)
```

## 3. 安全边界

| 项 | 处理 |
|---|---|
| PII | 飞书消息只含参考号、公司、国家、业务类型、控制台链接；**不含联系人姓名/邮箱/电话** |
| 通知失败 | 绝不回滚已落库的线索（沿用原设计） |
| 重试风暴 | `max_attempts=5` + 每 30 分钟最多 10 条 |
| 链接 | 指向需要登录的控制台，不暴露给未认证方 |
| 审计 | 失败写 `b2b_lead.notification_failed` 事件 |

## 4. 验证

静态：

```
ast.parse(b2b_lead_notification.py)   OK  lines=293
ast.parse(agent_scheduler.py)         OK  lines=585
_notify_via_feishu 定义: True
feishu fallback 调用: True
retry_pending_lead_notifications 定义: True
未配置时不再 early return: True
scheduler 注册 b2b_lead_notify_pending: True
diag-scheduler.yml: YAML parse OK, base64 payloads=8 全部 ast.parse OK
```

生产验证（部署后）：

```
feishu_webhook_configured = True
registered_tasks = 11 | b2b_lead_notify_pending = True
RETRY_RESULT = {'scanned': 2, 'sent': N, 'failed': M}
   lead <ref> notify_status=sent attempts=1
```

## 5. 后续

- 若飞书 webhook 不可用，需在 GitHub Secrets 配置 `FEISHU_WEBHOOK_URL`
  并在部署脚本中传入（当前 deploy.yml 未传任何 FEISHU_* 变量）
- 询盘被通知后，下一步是人工转化：lead → 代理商 → RFQ → 报价 → 订单
- B2B 的 AI 分析任务待业务数据积累后再注册到调度器
