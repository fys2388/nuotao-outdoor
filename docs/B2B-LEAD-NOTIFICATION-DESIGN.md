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

---

## 6. 生产验证：webhook 已被禁用，改用自建应用 API

### 6.1 第一次部署结果

```
feishu_webhook_configured = True
registered_tasks = 11 | b2b_lead_notify_pending = True
RETRY_RESULT = {'scanned': 2, 'sent': 0, 'failed': 2}
   lead LD-20261117-6B43B6 notify_status=failed attempts=2
     err=http 200: {"code":19007,"data":{},"msg":"Bot Not Enabled"}
   lead LD-20261117-3ECF02 notify_status=failed attempts=2
     err=http 200: {"code":19007,"data":{},"msg":"Bot Not Enabled"}
```

代码链路已通（确实发起了请求），但飞书返回 **`code=19007 Bot Not Enabled`** ——
群机器人被禁用。

### 6.2 改用自建应用 API

`b2b_lead_notification` 新增：

```python
def _send_text_via_app_api(text: str) -> dict[str, Any]:
    """用飞书自建应用 API 发送文本消息。
    需要 FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_CHAT_ID。"""

async def _notify_via_feishu(lead) -> dict[str, Any]:
    # 1. 自建应用 API（优先）
    # 2. webhook（降级）
```

### 6.3 凭据传递补齐

这些 secret **一直存在于仓库，却从未传入生产**：

| Secret | 用途 | 之前 |
|---|---|---|
| `FEISHU_APP_ID` | 应用 ID | ❌ 未传 |
| `FEISHU_APP_SECRET` | 应用密钥 | ❌ 未传 |
| `FEISHU_CHAT_ID` | 目标群 | ❌ 未传 |
| `FEISHU_CALLBACK_BASE_URL` | 卡片回调 | ❌ 未传 |

本 PR 补齐：

1. `deploy.yml` 的 `env:` 段新增 4 个 FEISHU 变量
2. `deploy.yml` 的 SSH `envs:` 列表新增 4 项
3. `deploy-production.sh` 在 migrations 之前注入到 `.env`：

```bash
if [ -n "${FEISHU_APP_ID:-}" ] && [ -n "${FEISHU_APP_SECRET:-}" ]; then
  for kv in "FEISHU_APP_ID=..." "FEISHU_APP_SECRET=..." "FEISHU_CHAT_ID=..." "FEISHU_CALLBACK_BASE_URL=..."; do
    k="${kv%%=*}"; sed -i "/^${k}=/d" "$ENV_FILE"; _ensure_trailing_newline "$ENV_FILE"; echo "${kv}" >> "$ENV_FILE"
  done
  echo "[feishu] app credentials injected"
fi
```

### 6.4 预期

部署后诊断应输出：

```
feishu_app_id_set = True
feishu_app_secret_set = True
feishu_chat_id_set = True
RETRY_RESULT = {'scanned': 2, 'sent': 2, 'failed': 0}
   lead LD-20261117-6B43B6 notify_status=sent attempts=3
   lead LD-20261117-3ECF02 notify_status=sent attempts=3
```

### 6.5 风险

`FEISHU_*` secret 的值未知（可能是旧的、可能失效）。
若应用 API 也失败，诊断会打印飞书返回的具体 code/msg，
届时需要 Owner 在飞书开放平台确认应用权限（`im:message:send_as_bot`）
或提供一个新群的 webhook。

---

## 7. 通知链接 404 修复

### 7.1 问题

通知里的链接是 `_lead_detail_url(lead.id)`：

```python
def _lead_detail_url(lead_id: UUID) -> str:
    base = (settings.console_base_url or "").rstrip("/")
    return f"{base}/b2b/leads/{lead_id}"
```

但前端 `AppRoutes.tsx` 只有列表路由：

```tsx
<Route path="b2b/leads" element={<Protected><B2BLeadsPage /></Protected>} />
<Route path="*" element={page(<NotFoundPage />)} />
```

**点击飞书通知里的链接会落到 404**。

### 7.2 修复

1. `AppRoutes.tsx` 新增详情路由：

```tsx
<Route path="b2b/leads/:id" element={<Protected><B2BLeadsPage /></Protected>} />
```

2. `B2BLeadsPage.tsx` 用 `useParams` 读取 `:id`，
   列表加载完成后自动 `setSelected(target)` 展开该条询盘详情（只触发一次）：

```tsx
const { id: routeLeadId } = useParams<{ id: string }>();
const routeLeadOpened = useRef(false);

useEffect(() => {
  if (!routeLeadId || routeLeadOpened.current) return;
  const target = leads.find((l) => l.id === routeLeadId);
  if (target) {
    setSelected(target);
    actionForm.resetFields();
    routeLeadOpened.current = true;
  }
}, [routeLeadId, leads, actionForm]);
```

### 7.3 验证

```
npm run typecheck   →  无输出（通过）
```

### 7.4 说明

当前 `b2b_leads` 仅 2 条，都在第一页（page_size=20），
所以自动选中一定能命中。若将来线索增多、目标不在第一页，
需要改为按 id 精确查询的 API。
