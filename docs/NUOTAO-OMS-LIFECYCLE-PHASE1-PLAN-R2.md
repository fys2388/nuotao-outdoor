# NUOTAO-OMS-LIFECYCLE-PHASE1-PLAN-R2

> OMS 订单生命周期 Phase 1 技术方案 — R2 定向修订
> 状态：**规划修订，未开始编码**
> 日期：2026-12-14
> 基线：`origin/os-p13-l3` = `6b6f04a8c04c8d1d0f6b81ec6d5d27bcf3e7ab80`
> 依据：ChatGPT 终审裁定（业务路线图 PASS / OMS 技术方向原则 PASS / 状态机与审计表需修订 / **编码授权暂不批准**）

---

## 零、本轮修订说明

本轮**只修订规划**，不重新审计已关闭的 R7，不开始业务编码。

R1–R7 修正对照见[第九节](#九r1r7-修正对照表)。

---

## 一、R1：订单 / 支付 / 履约状态语义修订

### 1.1 ChatGPT 指出的问题

原方案将 `refunded` 与 `cancelled` 混在同一维度，且把 `delivered / cancelled / refunded / failed` 一律定义为终态。裁定要求：

- 取消与退款是**不同业务维度**
- 部分退款必须可准确表达，**不得标记为全部 `refunded`**
- `cancelled` 之后**仍可发生退款处理**
- `delivered` 之后需有售后与退款流程
- `failed` 需定义失败原因与恢复策略
- `unknown` **禁止自动转换**，必须人工核实
- 保留 B2B / B2C 业务规则差异

### 1.2 源码调查：退款能力已存在（关键事实）

ChatGPT 担心"部分退款无法表达"。源码调查证明**该能力已经实现**，R2 无需新增支付状态枚举。

#### `backend/app/models/customer.py` — `RefundCase`

```python
class RefundCase(Base, TimestampMixin, WorkspaceMixin):
    """Refund/return case with full lifecycle (M1 refund flow).

    State machine:
      requested -> pending_approval -> approved -> processing -> succeeded
      requested -> pending_approval -> rejected
      requested -> cancelled
      processing -> failed (retryable up to max_retries)

    Monetary amounts use Numeric/Decimal. Idempotency enforced by
    (workspace_id, order_id, idempotency_key) unique constraint.
    Refund amount cannot exceed order.total - order.refunded_amount.
    """
    __tablename__ = "refund_cases"

    REFUND_STATUSES = (
        "requested", "pending_approval", "approved",
        "processing", "succeeded", "rejected", "failed", "cancelled",
    )
    REFUND_TYPES = ("full", "partial")
    PAYMENT_PROVIDERS = ("stripe", "paypal", "woocommerce", "manual")
```

**结论**：`REFUND_TYPES = ("full", "partial")` 已支持部分退款；`refund_cases` 表已有独立状态机与金额字段；幂等键 `(workspace_id, order_id, idempotency_key)` 已存在唯一约束。

#### `backend/app/services/refund_service.py`

```python
REFUND_TRANSITIONS: dict[str, set[str]] = {
    "requested": {"pending_approval", "cancelled"},
    "pending_approval": {"approved", "rejected", "cancelled"},
    "approved": {"processing", "cancelled"},
    "processing": {"succeeded", "failed"},
    "failed": {"processing"},  # retry
    "succeeded": set(),
    "rejected": set(),
    "cancelled": set(),
}

ACTIVE_REFUND_STATUSES = {"requested", "pending_approval", "approved", "processing", "failed"}
```

```python
async def _get_refundable_balance(session, *, order: Order) -> Decimal:
    """refundable = order.total - order.refunded_amount - sum(active refund requested_amount)"""
    reserved += r.requested_amount
    balance = order.total - order.refunded_amount - reserved
```

**结论**：
- 累计退款金额落在 `orders.refunded_amount`
- 进行中的退款通过 `ACTIVE_REFUND_STATUSES` 预留余额，**并发退款不会超额**
- `failed → processing` 已定义重试路径（对应 R1 的 failed 恢复策略）

#### `backend/app/models/order.py` — 金额字段

```python
refunded_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=0)
```

### 1.3 修订后的维度语义

**三维严格独立**，`refunded` 归入支付维度，不进订单维度。

| 维度 | 字段 | 语义 | 终态 |
|---|---|---|---|
| 订单生命周期 | `orders.status` | 订单处理阶段 | `cancelled`、`failed`（可恢复） |
| 支付 | `orders.payment_status` | 资金状态 | `refunded`、`written_off` |
| 履约 | `orders.fulfillment_status` | 交付状态 | `fulfilled` |
| 退款处理 | `refund_cases.status` | 退款工单状态 | `succeeded`、`rejected`、`cancelled` |

> **关键修订**：`refunded` **不属于订单生命周期**。原方案 `shipped → refunded` 与 `delivered → refunded` 的订单维度转换**作废**，改为支付维度转换。

### 1.4 订单生命周期状态机（修订）

```
created ──confirm──> confirmed ──start_fulfill──> fulfilling ──ship──> shipped ──deliver──> delivered
   │                    │                            │                    │
   │                    └──cancel──> cancelled       └──fail──> failed    └──（售后走 refund_cases）
   └──cancel──> cancelled
```

| From | To | 前置条件 | 说明 |
|---|---|---|---|
| `created` | `confirmed` | 无 | 人工确认 |
| `created` | `cancelled` | 无 | 未付款取消 |
| `confirmed` | `fulfilling` | 无 | 进入履约 |
| `confirmed` | `cancelled` | 允许（可能需退款） | 已付款取消 → 另建 `refund_cases` |
| `fulfilling` | `shipped` | 履约条件满足 | B2B 需 tracking number |
| `fulfilling` | `failed` | 有 `failure_reason` | 履约失败 |
| `shipped` | `delivered` | 交付确认 | — |
| `failed` | `fulfilling` | 有恢复策略 | **可恢复**，非永久终态 |
| `unknown` | * | — | **禁止自动转换**，人工核实 |

**终态定义（按维度）**：

| 维度 | 终态 | 是否允许后续业务 |
|---|---|---|
| 订单生命周期 | `cancelled` | 禁止恢复原生命周期；**允许**创建 `refund_cases` |
| 订单生命周期 | `delivered` | **允许**进入售后（`refund_cases`） |
| 支付 | `refunded`、`written_off` | 仅允许审计与必要对账 |
| 履约 | `fulfilled` | 仅允许审计 |

> `cancelled` **不等于**全部业务结束——退款可能仍在 `refund_cases` 中处理。

### 1.5 取消与退款的关系（核心修订）

| 业务场景 | 订单状态 | 支付状态 | 退款工单 |
|---|---|---|---|
| 未付款取消 | `cancelled` | `unpaid` | 不需要 |
| 已付款未发货取消 | `cancelled` | `paid` → `refunded`（**退款成功后**） | 需创建 `refund_cases` |
| 已发货后退货 | `delivered`（不变） | `paid` → `refunded`（**退款成功后**） | 需创建 `refund_cases` |
| 部分退款 | 保持原生命周期状态 | **保持 `paid`**（金额体现在 `refunded_amount`） | `refund_type="partial"` |
| 全额退款 | 保持原生命周期状态 | `refunded` | `refund_type="full"` |

**强制规则**：
- 不得将部分退款标记为 `payment_status="refunded"`
- `payment_status` 转为 `refunded` **仅当** `order.refunded_amount >= order.total`
- `payment_status` 的变更只能由 `refund_cases.status → succeeded` 的完成事件触发

### 1.6 `unknown` 与 `failed` 处理

**`unknown`**：
- 禁止任何自动转换（含 WooCommerce 同步）
- 仅允许人工通过带 `reason` 的管理接口显式指定目标状态
- 写入审计时 `source="manual_override"`

**`failed`**：
- 必须记录 `failure_reason`（写入 `order_status_history.reason`）
- 可恢复路径：`failed → fulfilling`（履约重试）
- 不可恢复时人工转为 `cancelled` 并说明原因
- 不设为永久终态

### 1.7 B2B / B2C 差异（保留）

| 维度 | B2C | B2B |
|---|---|---|
| 履约前置条件 | 无 tracking 要求 | `fulfilled` **必须有 tracking number** |
| 支付完成条件 | 支付网关 webhook 确认 | 账期 / 信用额度（后续阶段） |
| 状态规则共享 | ✅ 同一状态机 | ✅ 同一状态机 |
| 业务校验 | 不同 | 不同 |

**重要修订**（响应 ChatGPT 2.3）：B2B 缺少 tracking number 时，**拒绝该次状态转换并返回明确错误**，而不是把 `fulfillment_status` 置为 `unknown`。

---

## 二、R2：`order_status_history` 审计表修订

### 2.1 源码调查：现有约束与租户隔离

#### `backend/app/models/base.py` — `WorkspaceMixin`

```python
class WorkspaceMixin:
    """Adds a workspace_id column for future multi-workspace/market isolation."""
    workspace_id: Mapped[Uuid] = mapped_column(Uuid, nullable=False, index=True)
```

`TimestampMixin` 提供 `created_at` / `updated_at`（DB 维护）。

#### `backend/app/models/order.py` — `orders.__table_args__`

```python
__table_args__ = (
    UniqueConstraint(
        "workspace_id", "source", "external_order_id",
        name="uq_orders_workspace_source_external",
    ),
)
```

**关键结论**：`orders` 表**没有** `UNIQUE (workspace_id, id)`。

因此 ChatGPT 建议的复合外键：

```sql
FOREIGN KEY (workspace_id, order_id) REFERENCES orders (workspace_id, id)
```

**不能直接添加**，必须先为 `orders` 增加复合唯一约束。R2 采用以下方案：

**迁移分两步**（见第六节）：
1. 先为 `orders` 增加 `UNIQUE (workspace_id, id)`（`id` 已是主键，该约束冗余但合法，用于支撑复合外键）
2. 再创建 `order_status_history` 并建立复合外键

### 2.2 修订后的表结构

```sql
CREATE TABLE order_status_history (
    id              UUID PRIMARY KEY,

    -- 多租户
    workspace_id    UUID NOT NULL,
    order_id        UUID NOT NULL,

    -- 状态变更
    dimension       VARCHAR(16) NOT NULL,
    from_status     VARCHAR(24),
    to_status       VARCHAR(24) NOT NULL,

    -- 操作主体（拆分，不再用不透明字符串）
    actor_type      VARCHAR(16) NOT NULL,
    actor_id        VARCHAR(64) NOT NULL,

    -- 请求来源与关联
    source          VARCHAR(24) NOT NULL,
    request_id      VARCHAR(64),
    idempotency_key VARCHAR(128),

    -- 业务上下文（禁止敏感数据）
    reason          TEXT,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,

    -- 全链路
    trace_id        VARCHAR(64),

    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT ck_osh_dimension
        CHECK (dimension IN ('order', 'payment', 'fulfillment')),
    CONSTRAINT ck_osh_actor_type
        CHECK (actor_type IN ('user', 'system', 'agent', 'integration')),
    CONSTRAINT ck_osh_source
        CHECK (source IN ('admin', 'api', 'webhook', 'batch', 'system', 'manual_override')),

    -- 复合外键（依赖 orders 的 UNIQUE(workspace_id, id)）
    CONSTRAINT fk_osh_order_workspace
        FOREIGN KEY (workspace_id, order_id)
        REFERENCES orders (workspace_id, id)
        ON DELETE RESTRICT
);

-- 多租户查询索引（workspace 必须在前缀）
CREATE INDEX ix_osh_workspace_order_created
    ON order_status_history (workspace_id, order_id, created_at DESC);

-- 幂等查询索引
CREATE UNIQUE INDEX uq_osh_idempotency
    ON order_status_history (workspace_id, order_id, dimension, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- 请求关联索引
CREATE INDEX ix_osh_request_id ON order_status_history (request_id)
    WHERE request_id IS NOT NULL;
```

### 2.3 字段说明（对照 ChatGPT 要求）

| 字段 | ChatGPT 要求 | 本方案 |
|---|---|---|
| `actor_type` | 区分 user/system/agent/integration | ✅ 已加 + CHECK |
| `actor_id` | 记录具体主体 | ✅ 已加 |
| `source` | 区分 admin/API/webhook/batch | ✅ 已加 + CHECK（含 `manual_override`） |
| `request_id` | 关联一次操作请求 | ✅ 已加 + 部分索引 |
| `idempotency_key` | 视需要 | ✅ 已加 + 唯一部分索引 |
| `metadata` | 记录筛选后的业务上下文 | ✅ JSONB + 禁敏感数据约束 |
| `dimension` CHECK | — | ✅ 已加 |
| workspace 一致性约束 | 复合外键 | ✅ 已加（依赖 orders 新唯一约束） |
| 索引含 workspace 前缀 | — | ✅ `ix_osh_workspace_order_created` |

### 2.4 `metadata` 敏感数据禁令

**禁止写入**：密码、Token、支付凭证、卡号、完整 PII（邮箱/电话/地址明文）、API Key。

**允许写入**：`batch_id`、`client_ip_hash`、`user_agent_family`、`transition_rule_version`、`external_status_raw`（脱敏后）、`previous_refunded_amount`。

### 2.5 只追加原则（不可覆盖）

**强制规则**：
1. `order_status_history` **只允许 `INSERT`**
2. 禁止任何业务 API 对该表执行 `UPDATE` / `DELETE`
3. 错误操作通过**新增一条纠正记录**表达（`metadata.corrects_id` 指向被纠正记录）
4. 数据库层面通过以下方式保障：
   - 撤销应用角色的 `UPDATE` / `DELETE` 权限（在迁移中显式 `REVOKE`）
   - 若权限模型不便拆分，至少在 ORM 层不暴露 `update` / `delete`，并在 `Service` 层断言

```sql
-- 迁移中显式撤销（示例，实际角色名以部署配置为准）
REVOKE UPDATE, DELETE ON order_status_history FROM app_role;
GRANT INSERT, SELECT ON order_status_history TO app_role;
```

### 2.6 三者职责划分（响应 ChatGPT 3.4）

| 组件 | 职责 | 事实来源 | 可修改 |
|---|---|---|---|
| `order_status_history` | **状态维度**的前后变化 | 状态审计事实 | ❌ 只追加 |
| `operation_log_service` | **用户操作**及结果（谁在哪个页面点了什么） | 操作审计 | 按现有策略 |
| Outbox `outbox_events` | 需要**传播**的业务事件 | 事件传播 | 按 Outbox 策略 |

**关联方式**：三者共享 `trace_id`，`order_status_history` 与 `operation_log` 另共享 `request_id`。

**禁止**：同一状态变更在 `order_status_history` 与 `operation_log` 中出现**互相矛盾**的 `to_status`。`operation_log` 记录"执行了什么操作"，`order_status_history` 记录"状态如何变化"。

---

## 三、R3：并发与幂等

### 3.1 并发保护机制

**源码现状**：`orders` 表**无 `version` 字段**（`TimestampMixin` 只有 `updated_at`）。

**选型**：Phase 1 采用 **`expected_current_status` 显式校验 + `SELECT ... FOR UPDATE` 行锁**。

理由：
- 不新增 `version` 列，避免迁移扩大
- `expected_current_status` 由客户端提供，直接表达"我基于哪个状态操作"
- 行锁在事务内保证读取-校验-写入原子

**流程**：

```python
async def transition(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    order_id: UUID,
    dimension: str,
    target_status: str,
    expected_current_status: str | None,
    actor_type: str,
    actor_id: str,
    source: str,
    reason: str | None,
    idempotency_key: str | None,
    trace_id: str,
    request_id: str | None,
) -> TransitionResult:
    # 1. 幂等前置检查（见 3.3）
    # 2. 行锁读取订单
    order = await session.execute(
        select(Order)
        .where(Order.id == order_id, Order.workspace_id == workspace_id)
        .with_for_update()
    )
    # 3. expected_current_status 校验
    current = getattr(order, _field(dimension))
    if expected_current_status is not None and current != expected_current_status:
        raise StaleTransitionError(current=current, expected=expected_current_status)
    # 4. 状态机合法性校验
    _assert_transition(dimension, current, target_status)
    # 5. B2B/B2C 业务校验
    _assert_business_rules(order, dimension, target_status)
    # 6. 写入状态
    setattr(order, _field(dimension), target_status)
    # 7. 写入审计
    session.add(OrderStatusHistory(...))
    # 8. 写入 Outbox（同一事务）
    await enqueue_event(
        session,
        event_type="order.status_changed",
        aggregate_type="order",
        aggregate_id=str(order.id),
        payload={...},
    )
    # 事务由调用方提交；任一步失败整体回滚
```

**过期状态拒绝**：`StaleTransitionError` → HTTP 409 `STALE_ORDER_STATE`，响应含 `current_status` 供前端刷新。

### 3.2 幂等

**重复请求处理**：

| 层 | 机制 |
|---|---|
| 数据库 | `uq_osh_idempotency` 唯一部分索引（`workspace_id, order_id, dimension, idempotency_key`） |
| 服务 | 事务开始前查询同 `idempotency_key` 的记录；命中则**返回原结果**，不重复执行 |
| 语义 | 相同 `idempotency_key` + 相同请求体 → 幂等返回；相同 key + **不同**请求体 → `IDEMPOTENCY_KEY_REUSED` 错误 |

**幂等键生成**：由客户端提供（`Idempotency-Key` header）；未提供时服务端不生成，按非幂等处理并记录日志。

### 3.3 批量操作语义

**强制：逐订单独立事务，非全成或全败。**

```json
POST /api/v1/oms/orders/batch/status
{
  "dimension": "order",
  "target_status": "confirmed",
  "reason": "Bulk confirm after payment review",
  "order_ids": ["uuid1", "uuid2", "uuid3"],
  "expected_current_status": "created"
}
```

**响应**：

```json
{
  "batch_id": "b_01HQ...",
  "total": 3,
  "succeeded": 2,
  "failed": 1,
  "results": [
    {"order_id": "uuid1", "status": "success", "to_status": "confirmed"},
    {"order_id": "uuid2", "status": "success", "to_status": "confirmed"},
    {"order_id": "uuid3", "status": "failed", "error_code": "INVALID_TRANSITION",
     "message": "created -> shipped is not allowed"}
  ]
}
```

**规则**：

| 项 | 规定 |
|---|---|
| 单笔事务 | 每笔订单独立 `async with session.begin()` |
| 部分失败 | 失败订单不影响成功订单 |
| 重试 | 重试请求只包含失败订单 ID，成功订单不会重复执行（幂等键保护） |
| 批量上限 | **100 笔/请求**（超出 → `BATCH_SIZE_EXCEEDED`） |
| workspace 校验 | **全量前置校验**：任何一笔不在当前 workspace → 整批拒绝 `CROSS_WORKSPACE_FORBIDDEN` |
| 原因 | `reason` **必填**，写入每笔的审计记录 |
| batch_id | 生成并写入每笔 `metadata.batch_id` 与 Outbox payload |

### 3.4 workspace 隔离

- 所有查询强制 `WHERE workspace_id = :current_workspace`
- 路由层从认证上下文取 workspace，**不接受客户端传入**
- 数据库层由复合外键 `fk_osh_order_workspace` 二次保障
- 跨 workspace 访问返回 **404**（不泄露存在性），而非 403

---

## 四、R4：Outbox 事件模型修订

### 4.1 源码现状

`backend/app/services/outbox_service.py`：

```python
async def enqueue_event(
    session: AsyncSession,
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str,
    payload: dict[str, Any] | None = None,
) -> ...:
```

`FIELD_EVENT_TYPE / FIELD_AGGREGATE_TYPE / FIELD_AGGREGATE_ID / FIELD_PAYLOAD` 为 Redis Stream 消息字段。

### 4.2 修订后的单一标准事件

**取消**原方案的 `order.batch_status_changed`。**只保留单笔事件**：

```
order.status_changed
```

**每笔成功订单独立产生一个事件。**

```json
{
  "event_type": "order.status_changed",
  "aggregate_type": "order",
  "aggregate_id": "<order_id>",
  "payload": {
    "order_id": "...",
    "workspace_id": "...",
    "dimension": "order",
    "from_status": "created",
    "to_status": "confirmed",
    "business_model": "B2C",
    "actor_type": "user",
    "actor_id": "...",
    "source": "batch",
    "batch_id": "b_01HQ...",
    "request_id": "...",
    "trace_id": "...",
    "occurred_at": "2026-12-14T08:00:00Z"
  }
}
```

**要点**：
- 下游消费者**只需理解一种事件语义**
- 批量场景通过 `source="batch"` + `payload.batch_id` 表达上下文
- 不要求消费者理解"批量状态变更"这一独立业务概念

### 4.3 原子性保证

**同一事务必须包含**：

1. 锁定订单（`SELECT ... FOR UPDATE`）
2. 校验当前状态
3. 更新 `orders.status` / `payment_status` / `fulfillment_status`
4. 写入 `order_status_history`
5. 写入 `operation_log`（若该操作需要）
6. 写入 `outbox_events`

任一步失败 → **整个单笔事务回滚**。

`enqueue_event()` 接受调用方传入的 `session`，因此天然处于同一事务。

**验证方式**（测试矩阵项）：注入一个在 `enqueue_event` 之后抛出的异常，断言 `orders.status` 未改变且 `order_status_history` 无记录。

---

## 五、R5：WooCommerce 同步权威性与冲突处理

### 5.1 源码现状（风险确认）

`backend/app/services/order_sync_service.py`：

```python
def _map_order_status(wc_status: str) -> str: ...
def _map_payment_status(wc_status: str, date_paid: str | None) -> str | None: ...
def _map_fulfillment_status(wc_status: str) -> str | None: ...

async def sync_order_from_woocommerce(...):
    ...
    order.status = _map_order_status(wc_status)
    order.payment_status = _map_payment_status(wc_status, date_paid)
    order.fulfillment_status = _map_fulfillment_status(wc_status)
```

**风险**：`sync_order_from_woocommerce` **无条件覆盖**三维状态，**无版本校验、无冲突检测**。若 OMS 已人工将订单置为 `cancelled`，一次过期的 WooCommerce 同步会把它改回 `processing`。

### 5.2 权威来源矩阵

| 数据类型 | 权威来源 | OMS 可否覆盖 | Woo 可否覆盖 |
|---|---|---|---|
| B2C 外部订单原始状态 | **WooCommerce** | ❌ | — |
| OMS 内部处理状态 | **Nuotao OMS** | — | ❌ |
| 支付事实 | **支付网关 / 已验证支付记录** | 仅经退款工单 | 仅 webhook 确认 |
| 内部履约状态 | **Nuotao 履约服务 + 可信物流事件** | — | ❌ |
| 退款事实 | **`refund_cases`** | — | ❌（Woo 退款仅作参考） |

### 5.3 同步方向与冲突规则

```
WooCommerce ──(webhook / 轮询)──> order_sync_service ──> OMS
```

**方向**：Woo → OMS 单向（Phase 1）。OMS 不主动推送状态到 Woo（避免双向覆盖）。

**冲突处理（Phase 1）**：

| OMS 当前状态 | Woo 新状态 | 处理 |
|---|---|---|
| `created` / `confirmed` | 任意 | 接受 Woo 映射 |
| `fulfilling` / `shipped` / `delivered` | `cancelled` | **拒绝同步**，写 `conflict` 审计，通知人工 |
| `cancelled` | 任意（非 `cancelled`） | **拒绝同步**，保持 `cancelled` |
| `unknown` | 任意 | **拒绝同步**，需人工核实 |
| `failed` | 任意 | **拒绝同步**，需人工核实 |

**版本校验**：Phase 1 不引入 `version` 列，改用**外部状态指纹**：

```python
# 记录上次同步时的 WooCommerce 侧状态与时间
metadata.last_wc_status
metadata.last_wc_modified_at
```

若新同步的 `wc_modified_at` **早于** `metadata.last_wc_modified_at` → 视为过期数据，**拒绝覆盖**（`STALE_EXTERNAL_SYNC`）。

### 5.4 人工介入策略

冲突发生时：
1. 写入 `order_status_history`（`source="webhook"`, `metadata.conflict=true`）
2. 生成 `operation_log` 记录
3. 返回 `409 SYNC_CONFLICT`，响应含 `oms_status` / `wc_status` / `resolution_options`
4. 提供 `POST /api/v1/oms/orders/{id}/resolve-sync-conflict` 管理接口（需 `admin`）
5. 人工选择：接受 Woo / 保持 OMS / 置为 `unknown`

---

## 六、R6：迁移与回滚修订

### 6.1 第一阶段只创建审计表（取消历史回填）

**原方案**有"可选从现有订单状态回填历史"。**R2 取消该迁移**。

**理由**（ChatGPT 5.1）：现有订单的当前状态**不能证明**过去经历了哪些状态。回填会把一条当前状态伪装成完整历史。

**Phase 1 迁移清单**（仅 1 个迁移）：

| # | 迁移 | 内容 |
|---|---|---|
| 1 | `00XX_add_order_status_history` | ① 为 `orders` 增加 `UNIQUE (workspace_id, id)`<br>② 创建 `order_status_history` + 索引 + CHECK + 复合外键<br>③ `REVOKE UPDATE, DELETE` |

### 6.2 历史回填独立规划

若未来确需回填，**独立为数据任务**，不在 Phase 1：

- 明确标记 `source = 'legacy_snapshot'`
- 记录 `metadata.snapshot_at`、`metadata.backfill_batch`、`metadata.source_dataset`
- `actor_type = 'system'`，`actor_id = 'backfill_v1'`
- **不得伪造**历史操作人与历史转换时间
- 先 dry-run，输出可核对报告，经 Owner 批准后再执行

### 6.3 审计数据不可通过 downgrade 删除

**强制原则**：代码回滚与数据回滚**分离**。

| 场景 | 处理 |
|---|---|
| 应用代码回滚 | 正常 `git revert` + 重新部署，**不动审计表** |
| 迁移 downgrade | **仅当表中无数据**（`count = 0`）时允许 `DROP TABLE` |
| 表中已有业务数据 | **禁止 downgrade 删除**；采用**向前修复**（新迁移修正问题） |
| 极端情况必须删除 | 需 Owner 书面批准 + 全量备份 + 恢复验证 + 独立审计记录 |

**downgrade 保护实现**：

```python
def downgrade():
    count = op.get_bind().execute(
        sa.text("SELECT count(*) FROM order_status_history")
    ).scalar()
    if count and count > 0:
        raise RuntimeError(
            f"Refusing to drop order_status_history: {count} audit rows exist. "
            "Audit data must not be destroyed by downgrade. "
            "Use a forward fix migration instead."
        )
    op.drop_table("order_status_history")
    # 同时移除 orders 的复合唯一约束（仅当无依赖）
```

### 6.4 迁移前置备份

- 迁移前 `pg_dump` 相关表（`orders`、`order_status_history` 如存在）
- 记录备份路径与校验和到迁移日志
- 在 staging 先执行并验证

---

## 七、R7：测试矩阵

### 7.1 单元测试（状态机）

| # | 场景 | 断言 |
|---|---|---|
| 1 | 合法转换 | 每个允许的 `from → to` 均通过 |
| 2 | 非法转换 | 每个不允许的转换抛 `InvalidTransitionError` |
| 3 | `unknown` 自动转换 | 抛 `ManualInterventionRequired` |
| 4 | `failed → fulfilling` 恢复 | 通过 |
| 5 | 三维独立性 | 改 `status` 不影响 `payment_status` / `fulfillment_status` |

### 7.2 业务组合测试（响应 ChatGPT 6.3）

| # | 场景 | 期望 |
|---|---|---|
| 6 | **未付款取消** | `status=cancelled`, `payment_status=unpaid`, 无退款工单 |
| 7 | **已付款取消** | `status=cancelled`, `payment_status` 保持 `paid`，创建 `refund_cases` |
| 8 | **已发货退款** | `status=delivered`（不变），`payment_status=paid`，创建 `refund_cases` |
| 9 | **部分退款** | `payment_status` 保持 `paid`，`refunded_amount` 累加，`refund_cases.refund_type=partial` |
| 10 | **全额退款** | `refunded_amount >= total` 后 `payment_status=refunded` |
| 11 | **部分退款不得标全额** | `refunded_amount < total` 时 `payment_status` **不等于** `refunded` |
| 12 | **B2B 无 tracking 发货** | 抛 `TrackingRequiredForB2B`，状态不变 |
| 13 | **外部状态冲突** | OMS `cancelled` + Woo `processing` → 拒绝同步，写 conflict 审计 |
| 14 | **过期外部数据** | `wc_modified_at` 早于记录 → 拒绝覆盖 |

### 7.3 并发与幂等测试

| # | 场景 | 期望 |
|---|---|---|
| 15 | **并发修改同一订单** | 一方成功，另一方 `StaleTransitionError` |
| 16 | **`expected_current_status` 过期** | 409 `STALE_ORDER_STATE` |
| 17 | **重复请求（同 idempotency_key）** | 第二次返回第一次结果，无新增审计记录 |
| 18 | **幂等键复用但请求体不同** | 409 `IDEMPOTENCY_KEY_REUSED` |
| 19 | **批量部分失败** | `succeeded`/`failed` 计数准确，`results` 逐笔明确 |
| 20 | **批量重试** | 只处理失败订单，成功订单不重复执行 |
| 21 | **批量超上限** | 101 笔 → `BATCH_SIZE_EXCEEDED` |

### 7.4 多租户与权限测试

| # | 场景 | 期望 |
|---|---|---|
| 22 | **跨 workspace 访问** | 404（不泄露存在性） |
| 23 | **批量含跨 workspace 订单** | 整批拒绝 `CROSS_WORKSPACE_FORBIDDEN` |
| 24 | **未授权用户** | 403 |
| 25 | **viewer 尝试写** | 403 |
| 26 | **数据库复合外键** | 构造 workspace 不匹配的记录 → `IntegrityError` |

### 7.5 Outbox 原子性测试

| # | 场景 | 期望 |
|---|---|---|
| 27 | **正常变更** | `order_status_history` 1 条 + `outbox_events` 1 条 |
| 28 | **注入异常（Outbox 之后）** | 事务回滚，`orders.status` 未变，审计无记录 |
| 29 | **注入异常（审计之后）** | 同上 |
| 30 | **消费者幂等** | 同一事件重复投递，业务效果一次 |

### 7.6 回归测试

| # | 场景 | 期望 |
|---|---|---|
| 31 | 订单列表 | 不破坏 |
| 32 | 订单详情 | 不破坏 |
| 33 | 17 列 CSV 导出 | 不破坏（列数/编码/BOM/注入防护） |
| 34 | B2C 订单全流程 | 通过 |
| 35 | B2B 订单全流程 | 通过 |

### 7.7 覆盖率要求

- 核心域（状态机 + 并发 + 审计）：**≥ 80%**
- 新增 Service 文件：**≥ 85%**

---

## 八、API 设计修订

### 8.1 单笔状态变更

```http
POST /api/v1/oms/orders/{order_id}/status
```

```json
{
  "dimension": "order",
  "target_status": "confirmed",
  "expected_current_status": "created",
  "reason": "Manual confirmation after payment review",
  "idempotency_key": "req-20261214-001"
}
```

**响应 200**：

```json
{
  "order_id": "...",
  "dimension": "order",
  "from_status": "created",
  "to_status": "confirmed",
  "trace_id": "...",
  "history_id": "..."
}
```

**错误码**：

| HTTP | code | 场景 |
|---|---|---|
| 400 | `INVALID_TRANSITION` | 状态机不允许 |
| 409 | `STALE_ORDER_STATE` | `expected_current_status` 不匹配 |
| 409 | `IDEMPOTENCY_KEY_REUSED` | 同 key 不同请求体 |
| 422 | `TRACKING_REQUIRED_FOR_B2B` | B2B 缺 tracking |
| 404 | `ORDER_NOT_FOUND` | 不存在或跨 workspace |
| 403 | `FORBIDDEN` | 权限不足 |

### 8.2 批量状态变更

见 3.3。

### 8.3 状态历史查询

```http
GET /api/v1/oms/orders/{order_id}/status-history?dimension=order&limit=50&cursor=...
```

返回按 `created_at DESC` 分页，含 `actor_type` / `actor_id` / `source` / `reason`。

### 8.4 允许的转换（前端辅助）

```http
GET /api/v1/oms/orders/{order_id}/allowed-transitions
```

**重要**（ChatGPT 4.4）：此接口**仅供前端渲染按钮**，**不是后端授权依据**。`POST` 时后端必须重新校验：当前数据库状态、权限、workspace、业务模式、目标状态合法性、支付与履约约束。

---

## 九、R1–R7 修正对照表

| 编号 | ChatGPT 要求 | 本方案落实 | 源码依据 |
|---|---|---|---|
| **R1** | 取消与退款分离 | `refunded` 移出订单维度，归支付维度；订单取消不触发 `refunded` | `oms_status_mapping.py` 三维独立 |
| R1 | 调查 `refund_service.py` | ✅ 已调查：支持 `partial`/`full`、累计金额、幂等 | `refund_service.py` / `customer.py::RefundCase` |
| R1 | 不得部分退款标全额 | 强制：`refunded_amount >= total` 才转 `refunded` | 新增规则 + 测试 11 |
| R1 | `cancelled` 后可退款 | 允许 `cancelled` → 创建 `refund_cases` | 新增规则 + 测试 7 |
| R1 | `delivered` 后售后 | `delivered` 保持，退款走 `refund_cases` | 新增规则 + 测试 8 |
| R1 | `failed` 恢复策略 | `failed → fulfilling` 可恢复；需 `failure_reason` | `REFUND_TRANSITIONS` 参考 + 新增 |
| R1 | `unknown` 禁止自动转换 | 仅人工 `manual_override` | 新增规则 + 测试 3 |
| R1 | B2B/B2C 差异 | B2B 缺 tracking **拒绝转换**（非置 `unknown`） | 测试 12 |
| **R2** | 补充 6 字段 | `actor_type`/`actor_id`/`source`/`request_id`/`idempotency_key`/`metadata` 全部加入 | 第二节表结构 |
| R2 | `dimension` CHECK | ✅ 已加 | DDL |
| R2 | workspace 一致性约束 | 复合外键 `(workspace_id, order_id)`；**先为 orders 加 `UNIQUE(workspace_id, id)`** | `order.py::__table_args__` 现状 |
| R2 | 索引含 workspace 前缀 | `ix_osh_workspace_order_created` | DDL |
| R2 | 只允许追加 | `REVOKE UPDATE, DELETE` + Service 层断言 | 第 2.5 节 |
| R2 | 三者职责区分 | 明确表格 | 第 2.6 节 |
| **R3** | 并发保护 | `expected_current_status` + `FOR UPDATE` | 第 3.1 节 |
| R3 | 行锁/乐观锁选型 | 选行锁（不新增 version 列） | 第 3.1 节 |
| R3 | 重复请求 | 唯一部分索引 + 结果回放 | 第 3.2 节 |
| R3 | 批量部分成功 | 逐订单独立事务 + `results` | 第 3.3 节 |
| R3 | 批量上限 | 100 笔 | 第 3.3 节 |
| R3 | workspace 隔离 | 全量前置校验 + 404 | 第 3.4 节 |
| **R4** | 单一标准事件 | 仅 `order.status_changed` | 第 4.2 节 |
| R4 | 每笔独立事件 | ✅ | 第 4.2 节 |
| R4 | batch_id 可携带 | `payload.batch_id` | 第 4.2 节 |
| R4 | 同事务 | `enqueue_event(session=...)` | 第 4.3 节 |
| **R5** | 权威来源 | 矩阵表 | 第 5.2 节 |
| R5 | 同步方向 | Woo → OMS 单向 | 第 5.3 节 |
| R5 | 冲突处理 | 状态对状态表 | 第 5.3 节 |
| R5 | 版本校验 | `wc_modified_at` 指纹 | 第 5.3 节 |
| R5 | 人工介入 | 冲突审计 + 解决接口 | 第 5.4 节 |
| **R6** | 仅创建审计表 | 取消回填 | 第 6.1 节 |
| R6 | 回填独立规划 | 第 6.2 节 | — |
| R6 | 不得伪造历史 | `legacy_snapshot` 标记规则 | 第 6.2 节 |
| R6 | 不通过 downgrade 删除 | `downgrade` 内 `count` 保护 | 第 6.3 节 |
| R6 | 应用/数据回滚分离 | 表格 | 第 6.3 节 |
| **R7** | 11 场景 | 测试矩阵 35 项（含 11 项业务组合） | 第七节 |

---

## 十、未解决问题与 Owner 决策事项

### 10.1 需 Owner 决策

| # | 问题 | 建议 | 影响 |
|---|---|---|---|
| **D1** | OMS 状态管理权 | Woo = B2C 外部来源；OMS = 内部履约中心；单向同步 + 冲突人工介入 | R5 实施 |
| **D2** | 库存管理起点 | 先建台账模型，供应商库存与自有库存分开 | Phase 2 |
| **D3** | 库存扣减时机 | 确认预留 / 取消释放 / 发货扣减 / 退货验货后增加 | Phase 2 |
| **D4** | 退款审批人 | 建议：≥ 阈值需 Owner 审批；阈值待定 | R1 / refund 流程 |
| **D5** | B2B 是否要求 tracking | 建议：是（已写入方案） | 测试 12 |

### 10.2 需 ChatGPT 复核确认

| # | 问题 | 本方案选择 |
|---|---|---|
| **C1** | 为 `orders` 增加 `UNIQUE(workspace_id, id)` 是否可接受 | 已采用（支撑复合外键） |
| **C2** | 并发保护用行锁而非 `version` 列 | 已采用 |
| **C3** | Phase 1 同步仅 Woo → OMS 单向 | 已采用 |
| **C4** | 幂等键由客户端提供（`Idempotency-Key`） | 已采用 |
| **C5** | `failed` 允许恢复到 `fulfilling` | 已采用 |

### 10.3 已知未覆盖（后续阶段）

- 自动退款执行（Phase 1 仅创建工单，人工审批）
- 库存扣减（Phase 2）
- 多仓/海外仓（Phase 2+）
- WooCommerce 状态推送回写（暂不做）
- 账期/信用额度（B2B 后续）

---

## 十一、当前边界

- 本次**仅规划修订**，未开始业务编码
- 未新增数据库迁移
- 未修改生产环境
- 未执行生产部署
- 未修改 `.env`
- PR #79 保持 **OPEN**
- 未擅自合并任何 PR
- 生产自动部署：**FROZEN**
- 生产运行时核验：**PENDING OWNER**

---

## 十二、下一步

1. ChatGPT 终审本 R2 修订
2. Owner 确认 D1–D5 决策
3. ChatGPT 签发编码授权（含准确范围与验收标准）
4. DSH 按里程碑实施 + 自测
5. ChatGPT 逐阶段审核，Owner 最终验收
