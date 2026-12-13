# NUOTAO-OMS-LIFECYCLE-PHASE1-PLAN

> OMS 订单生命周期 Phase 1 技术方案
> 状态：**规划阶段，未开始编码**
> 日期：2026-12-13
> 基线：`origin/main` = `1cbe339`
> 依据：ChatGPT 优先级裁定（P0 OMS）+ AGENTS.md 铁律（先规划后编码）

---

## 一、现有源码调查（只读）

### 1.1 OMS 相关模块

| 模块 | 文件 | 大小 | 职责 |
|---|---|---|---|
| **状态映射** | `backend/app/services/oms_status_mapping.py` | 6934 B | 三维状态规范化（`r2c-oms-v2`） |
| **OMS 服务** | `backend/app/services/oms_service.py` | 20302 B | 列表/详情/导出 |
| **OMS 端点** | `backend/app/api/v1/endpoints/oms.py` | 10042 B | 3 个 GET 端点 |
| **订单服务** | `backend/app/services/order_service.py` | 16996 B | 基础 CRUD |
| **订单同步** | `backend/app/services/order_sync_service.py` | 12704 B | 外部系统同步 |
| **履约服务** | `backend/app/services/fulfillment_service.py` | 23925 B | 履约流程 |
| **B2B 履约** | `backend/app/services/b2b_fulfillment_service.py` | 19562 B | B2B 履约 |
| **收货服务** | `backend/app/services/goods_receipt_service.py` | 18737 B | R2-B |
| **库存服务** | `backend/app/services/inventory_service.py` | 28368 B | 基础库存 |
| **退款服务** | `backend/app/services/refund_service.py` | 21749 B | 退款 |
| **Outbox** | `backend/app/services/outbox_service.py` | 15094 B | 事务性 Outbox |

### 1.2 订单模型（`backend/app/models/order.py`）

**`Order`（表 `orders`）**：
| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | Uuid | PK |
| `external_order_id` | String(64) | 外部订单号 |
| **`status`** | String(24) | 生命周期（默认 `received`） |
| **`payment_status`** | String(24) \| None | 支付状态 |
| **`fulfillment_status`** | String(24) \| None | 履约状态 |
| `currency` / `country` / `payment_method` | String | — |
| `source` | String(32) | 默认 `woocommerce` |
| `business_model` | String(8) | `B2C` / `B2B` |
| `customer_reference_id` / `customer_account_id` | — | 客户关联 |
| `subtotal` / `shipping_total` / `discount_total` / `tax_total` / `total` / `payment_fee` / `refunded_amount` / `advertising_cost` | Numeric(12,2) | 金额 |
| `profit_snapshot` / `rule_results` | AI_JSON | 快照 |
| `trace_id` | String(64) | 全链路 |
| `received_at` | datetime | — |

**`OrderItem`（表 `order_items`）**：`id`, `order_id`, `external_item_id`, `product_id`, `sku`, `name`, `quantity`, `unit_price`, `line_total`

### 1.3 现有规范状态（`oms_status_mapping.py`）

**设计原则（R2-C 已确立）**：
- **三维独立**：`order_status`（生命周期）/ `payment_status`（钱）/ `fulfillment_status`（交付）**不互相推断**
- 支付状态**不从生命周期推断**（Woo `processing`/`completed` ≠ 已收款）
- `completed` ≠ 已交付（镜像无交付确认 → `unknown`）
- B2B 履约需独立信号（tracking number）
- 未知值 → `unknown`，保留原始值

| 维度 | 规范值 |
|---|---|
| `CANONICAL_ORDER_STATUSES` | `created`, `confirmed`, `fulfilling`, `shipped`, `delivered`, `cancelled`, `refunded`, `failed`, `unknown` |
| `CANONICAL_PAYMENT_STATUSES` | `unpaid`, `partially_paid`, `paid`, `overdue`, `written_off`, `refunded`, `failed`, `unknown` |
| `CANONICAL_FULFILLMENT_STATUSES` | `unfulfilled`, `partial`, `fulfilled`, `unknown` |

`MAPPING_VERSION = "r2c-oms-v2"`

### 1.4 现有 API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/oms/orders` | 列表（分页/筛选） |
| GET | `/api/v1/oms/orders/{source_type}/{source_id}` | 详情 |
| GET | `/api/v1/oms/orders/export` | CSV 导出（17 列） |

**缺失**：状态变更 API、批量操作、状态历史查询。

### 1.5 数据库

- 93 个 Alembic 迁移
- `orders` / `order_items` 已存在
- **无 `order_status_history` 表**

---

## 二、B2B / B2C 订单模型调查

| 维度 | B2C | B2B |
|---|---|---|
| `business_model` | `B2C` | `B2B` |
| 订单来源 | WooCommerce | 内部 B2B 销售 |
| 支付状态 | `unpaid`/`partially_paid`/`paid`/`refunded` | `overdue`/`partially_paid`/`written_off` |
| 履约信号 | Woo 物流状态 | **tracking number（必需）** |
| 现有服务 | `order_service` / `fulfillment_service` | `b2b_fulfillment_service` / `b2b_sales_service` / `b2b_credit_service` |

**结论**：B2B/B2C 共用 `orders` 表，通过 `business_model` 区分；状态映射已分离处理。

---

## 三、订单状态机设计（Phase 1）

### 3.1 生命周期状态机（`order_status`）

```
created ──confirm──> confirmed ──fulfill──> fulfilling ──ship──> shipped ──deliver──> delivered
   │                    │                    │                   │
   │                    │                    │                   └──cancel──> cancelled
   │                    │                    └──fail──> failed
   │                    └──cancel──> cancelled
   └──fail──> failed
```

**允许的转换**：
| From | To | 触发 |
|---|---|---|
| `created` | `confirmed` | 支付确认 / 人工确认 |
| `created` | `cancelled` | 客户取消 / 超时 |
| `created` | `failed` | 创建失败 |
| `confirmed` | `fulfilling` | 开始履约 |
| `confirmed` | `cancelled` | 履约前取消 |
| `fulfilling` | `shipped` | 发货 |
| `fulfilling` | `failed` | 履约失败 |
| `shipped` | `delivered` | 签收确认 |
| `shipped` | `cancelled` | 退货（转 refunded） |
| `delivered` | `refunded` | 退款 |
| `unknown` | `*` | 禁止（需人工介入） |

**终态**：`delivered`、`cancelled`、`refunded`、`failed`

### 3.2 支付状态机（`payment_status`）

```
unpaid ──pay──> paid
  │              │
  ├──partial──> partially_paid ──pay──> paid
  │              │
  └──overdue──> overdue ──pay──> paid
                 │
                 └──writeoff──> written_off
paid ──refund──> refunded
```

**铁律**：支付状态**只能由支付网关 webhook 或人工确认**触发，**禁止从生命周期推断**。

### 3.3 履约状态机（`fulfillment_status`）

```
unfulfilled ──partial──> partial ──complete──> fulfilled
     │                        │
     └──cancel──> unknown     └──fail──> unknown
```

**B2B 额外要求**：`fulfilled` 必须有 `tracking_number`；否则保持 `unknown`。

### 3.4 状态变更审计

每次变更写入 `order_status_history`：
```sql
CREATE TABLE order_status_history (
    id UUID PRIMARY KEY,
    workspace_id UUID NOT NULL,
    order_id UUID NOT NULL REFERENCES orders(id),
    dimension VARCHAR(16) NOT NULL,      -- order|payment|fulfillment
    from_status VARCHAR(24),
    to_status VARCHAR(24) NOT NULL,
    actor VARCHAR(64) NOT NULL,          -- user:<id> | system:<name> | webhook
    reason TEXT,
    trace_id VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_order_status_history_order ON order_status_history(order_id, created_at DESC);
```

---

## 四、Service / API / Model 变更

### 4.1 新建 Service

| 文件 | 职责 |
|---|---|
| `backend/app/services/order_status_service.py` | 状态机校验 + 转换 + 审计 + Outbox |
| `backend/app/services/order_batch_service.py` | 批量状态操作 |

**关键方法**：
```python
async def transition(
    session, *, order_id: UUID, dimension: str,
    to_status: str, actor: str, reason: str | None,
) -> OrderStatusResult
```
- 校验：当前状态 → 目标状态是否允许
- 三维独立性校验
- 写入 `order_status_history`
- 发布 `order.status_changed` 事件到 Outbox

### 4.2 新建 API（`backend/app/api/v1/endpoints/oms.py` 扩展）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/oms/orders/{order_id}/status` | 单条状态变更 |
| POST | `/api/v1/oms/orders/batch/status` | 批量状态变更 |
| GET | `/api/v1/oms/orders/{order_id}/status-history` | 状态历史 |
| GET | `/api/v1/oms/orders/{order_id}/allowed-transitions` | 允许的转换（前端用） |

**权限**：
- 状态变更：`require_role("admin", "operations")`
- 批量操作：`require_role("admin")`
- 历史查询：`require_role("admin", "operations", "viewer")`

### 4.3 Model 变更

| 文件 | 变更 |
|---|---|
| `backend/app/models/order_status_history.py` | **新建** `OrderStatusHistory` 模型 |
| `backend/app/models/order.py` | 新增 `status_history` relationship |

### 4.4 Schema（Pydantic）

| 文件 | 变更 |
|---|---|
| `backend/app/schemas/oms.py` | 新增 `StatusTransitionRequest`、`StatusTransitionResponse`、`BatchStatusRequest`、`StatusHistoryItem` |

---

## 五、Outbox/Inbox 集成

### 5.1 事件类型

| 事件 | Payload |
|---|---|
| `order.status_changed` | `{order_id, dimension, from, to, actor, trace_id}` |
| `order.batch_status_changed` | `{order_ids, dimension, to, count, actor, trace_id}` |

### 5.2 复用现有 Outbox

- `outbox_service.py`（已实现 at-least-once）
- 事务内写入 `outbox_events`
- 消费方：通知、报表、AI Agent（只读）

### 5.3 幂等

- Consumer inbox（现有机制）
- 事件 ID 作为幂等键

---

## 六、数据库迁移计划

| # | 迁移 | 内容 |
|---|---|---|
| 1 | `00XX_add_order_status_history` | 建表 + 索引 |
| 2 | `00XX_seed_status_history_from_orders` | 从现有 `orders` 回填初始状态（可选） |

**回滚**：
- 迁移 1：`DROP TABLE order_status_history`
- 迁移 2：`DELETE FROM order_status_history`（谨慎）

**数据兼容**：不修改现有 `orders` 表结构 → 向后兼容。

---

## 七、前端交互设计

### 7.1 页面

| 页面 | 功能 |
|---|---|
| `/oms/orders`（现有） | 列表 + 筛选 |
| `/oms/orders/:id`（新增） | 详情 + 状态时间线 + 操作按钮 |
| `/oms/orders/batch`（新增） | 批量选择 + 批量操作 |

### 7.2 交互

- 状态操作按钮**只显示允许的转换**（调用 `allowed-transitions`）
- 状态变更需填写 `reason`（可选，但批量必填）
- 时间线展示 `order_status_history`
- 操作后刷新列表 + 时间线

### 7.3 前端文件

| 文件 | 变更 |
|---|---|
| `frontend/src/api/oms.ts` | 新增 4 个 API 函数 |
| `frontend/src/pages/OmsOrderDetail.tsx` | 新建 |
| `frontend/src/pages/OmsOrders.tsx` | 新增批量选择 |

---

## 八、权限与审计设计

### 8.1 RBAC

| 操作 | 角色 |
|---|---|
| 单条状态变更 | `admin`, `operations` |
| 批量状态变更 | `admin` |
| 状态历史查询 | `admin`, `operations`, `viewer` |
| 导出 | `admin`, `operations` |

### 8.2 审计

- `order_status_history`（业务审计）
- `operation_log_service`（系统审计，复用）
- `trace_id` 全链路

### 8.3 多租户

- `WorkspaceMixin` 强制 `workspace_id` 隔离
- `assert_workspace_access` 校验

---

## 九、测试及验收标准

### 9.1 单元测试

| 文件 | 覆盖 |
|---|---|
| `backend/tests/test_order_status_service.py` | 状态机转换 + 非法转换拒绝 |
| `backend/tests/test_oms_status_api.py` | API 权限 + 参数校验 |
| `backend/tests/test_order_batch_service.py` | 批量操作 + 部分失败 |

**覆盖率**：核心域 ≥ 80%

### 9.2 集成测试

- 状态变更 → Outbox 事件 → consumer 消费
- 批量操作 → 事务原子性
- 多租户隔离

### 9.3 验收标准

| # | 标准 |
|---|---|
| 1 | ruff 全绿 |
| 2 | 单测 ≥ 80% |
| 3 | 集成测试通过 |
| 4 | CI Required Gate 通过 |
| 5 | 无 PII/密钥泄露 |
| 6 | 三维独立性不被破坏 |
| 7 | 状态变更全部写入审计 |

---

## 十、回滚策略

| 场景 | 回滚 |
|---|---|
| 迁移失败 | `alembic downgrade -1` |
| 服务异常 | 回滚代码 + `alembic downgrade` |
| 数据异常 | 从备份恢复（`order_status_history` 可清空重建） |
| 前端异常 | 回滚前端构建 |

**前提**：迁移前备份 `orders` + `order_status_history`。

---

## 十一、风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 状态机设计错误 | 业务流转阻塞 | 先写测试 + ChatGPT 审核 |
| 三维独立性被破坏 | 数据不一致 | 单元测试强制校验 |
| 批量操作性能 | 超时 | 分批 + 事务大小限制 |
| 迁移回填错误 | 数据丢失 | 迁移前备份 + dry-run |
| 权限越权 | 安全 | RBAC + 多租户校验 |

---

## 十二、实施顺序（建议）

| # | 步骤 | 产出 |
|---|---|---|
| 1 | 本方案 ChatGPT 审核 | 批准 |
| 2 | 迁移 1（`order_status_history`） | Alembic |
| 3 | `OrderStatusHistory` 模型 | Model |
| 4 | `order_status_service` | Service + 单测 |
| 5 | 4 个 API | Endpoint + 测试 |
| 6 | Outbox 事件 | Service + 集成测试 |
| 7 | 前端页面 | UI |
| 8 | 验收 | CI + ChatGPT + Owner |

---

## 十三、当前边界

- 本次仅规划，**未开始编码**
- 生产自动部署：**FROZEN**
- 生产运行时核验：**PENDING OWNER**
- PR #79：OPEN

---

## 十四、下一步

1. ChatGPT 审核本方案
2. Owner 确认决策 A/B/C（状态管理权 / 库存起点 / 扣减时机）
3. 批准后按第十二节实施
