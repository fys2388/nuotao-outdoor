# NUOTAO-BUSINESS-ROADMAP-2.0

> Nuotao AI OS 2.0 业务开发总路线图
> 状态：**规划阶段，未开始编码**
> 日期：2026-12-13
> 依据：ChatGPT 优先级裁定（P0 OMS → P1 库存 → P2 报表 → P3 AI Agent → P4 B2B）
> 基线：`origin/main` = `1cbe339`（OS-P1-3 + L3 已合并）

---

## 一、五方向优先级（ChatGPT 裁定）

| 优先级 | 方向 | 理由 |
|---|---|---|
| **P0** | **OMS 订单管理完善** | 已有 R2-C 基础（状态映射 `r2c-oms-v2` + 订单模型）；补齐状态机即可形成履约闭环；是其他方向的数据入口 |
| **P1** | 库存与收货管理 | R2-B 已交付收货；库存扣减依赖订单状态机（P0 产出）；中国直发阶段先做供应商可供量 |
| **P2** | 数据分析与报表 | 依赖 P0/P1 产生的结构化数据；先 PostgreSQL，规模需要时再扩展 |
| **P3** | AI Agent 能力建设 | 依赖 P0-P2 的数据底座；先提升现有 5 个 Agent，不新增角色 |
| **P4** | B2B / 代理商体系 | 三阶段最后一步（中国直发 → 海外仓 → B2B）；佣金/结算复杂，后期再做 |

**依赖关系（R2 修订，按 ChatGPT 终审 1.1）**：

原表述 `OMS 状态机 → 库存扣减 → 报表指标 → AI 建议 → B2B 结算` 作为总体方向可接受，但**不是严格的单向依赖链**。正式定义如下：

| 模块 | 提供 | 消费 |
|---|---|---|
| **OMS** | 订单生命周期、状态变更事件 | — |
| **Inventory** | 库存流水、库存可用量 | OMS 的订单需求事件 |
| **BI** | 经营指标 | **同时**消费 OMS 与 Inventory 数据 |
| **AI Agent** | 建议 | 消费 OMS / Inventory / BI 的数据与业务服务 |
| **B2B** | 独立业务域 | 复用 OMS、Inventory、客户与报价能力 |

**关键修正**：
- BI **并行消费** OMS 与 Inventory，不是 OMS → Inventory → BI 的串行链
- **B2B 结算不是其他模块的下游必然结果**。B2B 涉及账期、信用额度、应收账款、佣金、对账，应**独立设计**
- 各域通过 **Services + Outbox/Inbox** 协作，不通过直接改对方数据表

**长期架构约束（R2 新增，ChatGPT 1.2）**：

> **业务域之间不得通过直接修改对方数据表实现业务协作。**

| 禁止 | 说明 |
|---|---|
| OMS 不直接修改库存余额 | 必须通过 Inventory Service 或事件 |
| Inventory 不直接修改订单状态 | 必须通过 OMS Service 或事件 |
| BI 不直接修改业务数据 | 只读 |
| Agent 不直接操作数据库 | 只通过白名单 Service Tools |

---

## 二、现有代码复用策略

### 2.1 已实现（可直接复用）

| 模块 | 文件 | 状态 |
|---|---|---|
| **OMS 状态映射** | `backend/app/services/oms_status_mapping.py` | ✅ `r2c-oms-v2`，三维独立（order/payment/fulfillment） |
| **订单模型** | `backend/app/models/order.py` | ✅ `Order` + `OrderItem`，含三维状态 + 金额字段 |
| **OMS 服务** | `backend/app/services/oms_service.py` | ✅ 列表/详情/导出 |
| **OMS 端点** | `backend/app/api/v1/endpoints/oms.py` | ✅ `GET /api/v1/oms/orders`、`/{source}/{id}`、`/export` |
| **订单服务** | `backend/app/services/order_service.py` | ✅ 基础 CRUD |
| **订单同步** | `backend/app/services/order_sync_service.py` | ✅ 外部系统同步 |
| **履约服务** | `backend/app/services/fulfillment_service.py` | ✅ 履约流程 |
| **B2B 履约** | `backend/app/services/b2b_fulfillment_service.py` | ✅ B2B 履约 |
| **收货服务** | `backend/app/services/goods_receipt_service.py` | ✅ R2-B |
| **库存服务** | `backend/app/services/inventory_service.py` | ✅ 基础库存 |
| **退款服务** | `backend/app/services/refund_service.py` | ✅ 退款 |
| **采购订单** | `backend/app/services/purchase_order_service.py` | ✅ 采购 |
| **Outbox** | `backend/app/services/outbox_service.py` | ✅ Transactional Outbox |
| **可观测性** | `backend/app/main.py` trace 中间件 | ✅ OS-P1-3 + L3 |

### 2.2 需新建（按方向）

| 方向 | 需新建 |
|---|---|
| **P0 OMS** | 状态机服务、状态变更 API、批量操作、状态审计表 |
| P1 库存 | 库存台账、预留/扣减、盘点、预警 |
| P2 报表 | 指标聚合服务、看板 API |
| P3 AI | 现有 5 Agent 的工具扩展（通过 services 层） |
| P4 B2B | 代理商佣金、结算对账 |

---

## 三、阶段里程碑

### P0：OMS 订单管理完善（第一项）

| 里程碑 | 交付 |
|---|---|
| **M0.1** | 状态机设计文档（`NUOTAO-OMS-LIFECYCLE-PHASE1-PLAN.md`） |
| **M0.2** | 状态流转服务 + 审计表 + Alembic 迁移 |
| **M0.3** | 状态变更 API（单条 + 批量） |
| **M0.4** | Outbox 事件（状态变更） |
| **M0.5** | 前端状态操作 UI |
| **M0.6** | 测试 + 验收 |

### P1：库存与收货管理

| 里程碑 | 交付 |
|---|---|
| M1.1 | 库存台账模型（供应商库存 vs 自有库存分离） |
| M1.2 | 预留/扣减/释放逻辑（订单状态联动） |
| M1.3 | 盘点 + 预警 |
| M1.4 | 收货入库联动（R2-B 扩展） |

### P2：数据分析与报表

| 里程碑 | 交付 |
|---|---|
| M2.1 | 指标定义（订单/履约/库存/利润） |
| M2.2 | 聚合服务 + 看板 API |
| M2.3 | 前端看板 |

### P3：AI Agent 能力建设

| 里程碑 | 交付 |
|---|---|
| M3.1 | 现有 5 Agent 的工具扩展（通过 services 白名单） |
| M3.2 | 评测集扩充 |
| M3.3 | 人工审批队列增强 |

### P4：B2B / 代理商体系

| 里程碑 | 交付 |
|---|---|
| M4.1 | 代理商账户 + 等级 |
| M4.2 | 佣金规则 + 结算 |
| M4.3 | 对账 |

---

## 四、PostgreSQL 数据架构演进

### 4.1 现状

- 93 个 Alembic 迁移
- 核心表：`orders`、`order_items`、`goods_receipts`、`inventory`、`outbox_events`
- `WorkspaceMixin` 多租户隔离

### 4.2 演进原则

1. **最小闭环优先**：先满足 P0，不为未来过度建模
2. **事件表**：状态变更写入 `outbox_events`（复用现有 Outbox）
3. **审计表**：状态变更写 `order_status_history`（新建）
4. **不引入数据仓库**：先用 PostgreSQL 物化视图/聚合表

### 4.3 P0 新增表

| 表 | 字段 | 用途 |
|---|---|---|
| `order_status_history` | `id`, `order_id`, `from_status`, `to_status`, `dimension`, `actor`, `reason`, `trace_id`, `created_at` | 状态变更审计 |

---

## 五、Outbox/Inbox 事件集成

### 5.1 复用现有 Outbox

- `outbox_service.py`（15094 bytes）
- 事件类型：`order.status_changed`、`inventory.reserved`、`inventory.deducted`
- 消费方：通知、报表、AI Agent（只读）

### 5.2 幂等

- Consumer inbox（现有机制）
- 事件 ID 幂等键

---

## 六、AI Agent 三阶段发展路线

| 阶段 | 内容 | 依赖 |
|---|---|---|
| **阶段 1**（P0-P2 期间） | 5 个现有 Agent 读取结构化数据（订单/库存/报表），输出建议 | P0-P2 数据 |
| **阶段 2** | Agent 工具扩展（状态变更建议、补货建议） | 阶段 1 + 人工审批队列 |
| **阶段 3** | 多 Agent 协作（产品经理 → 营销 → 供应链 → 客服） | 阶段 2 + 评测集 |

**铁律**：Agent 只做建议，关键业务动作（发货/退款/改价）必须人工审批。

---

## 七、Owner 决策事项（ChatGPT 已给出建议）

### 7.1 必须决策

| 决策 | ChatGPT 建议 |
|---|---|
| **A. OMS 状态管理权** | WooCommerce = B2C 外部订单来源；Nuotao OMS = 内部履约管理中心；通过状态映射同步，**不允许双方无限覆盖** |
| **B. 库存管理起点** | 先建台账模型，供应商库存与自有库存**分开**；中国直发初期重点：供应商可供量/采购确认/收货/履约；自有仓为海外仓阶段预留 |
| **C. 库存扣减时机** | 订单确认 → 预留；订单取消 → 释放；发货确认 → 实际扣减；退货入库 → 验货后增加可用 |

### 7.2 可以延后

| 问题 | 建议 |
|---|---|
| 独立 BI 数据仓库 | 先 PostgreSQL，规模需要时再扩展 |
| 向量数据库 | 暂不需要 |
| 新 AI Agent | 暂不需要，先提升现有 5 个 |
| 全面事件驱动架构 | 继续复用 Outbox，不全面重构 |
| 复杂代理商佣金系统 | B2B 后期再做 |
| 自动补货 | 先做 AI 建议 + 人工审批 |

---

## 八、各阶段完成条件与验收标准

| 阶段 | 完成条件 | 验收 |
|---|---|---|
| **P0 OMS** | 状态机实现 + API + Outbox + 前端 + 测试 | ChatGPT 审核 + Owner 验收 |
| P1 库存 | 台账 + 扣减 + 盘点 + 预警 | 同上 |
| P2 报表 | 指标 + API + 看板 | 同上 |
| P3 AI | 工具扩展 + 评测 | 同上 |
| P4 B2B | 佣金 + 结算 | 同上 |

**通用验收**：
- ruff 全绿
- 单测 ≥ 80%（核心域）
- 集成测试通过
- CI Required Gate 通过
- 无 PII/密钥泄露

---

## 九、当前边界（不变）

- 生产自动部署：**FROZEN**
- 生产运行时核验：**PENDING OWNER**
- 生产 `.env` 修改：**冻结**（P0 目录身份未确认）
- PR #79：OPEN
- 本次仅规划，**未开始编码**

---

## 十、下一步

1. ChatGPT 审核本路线图
2. Owner 确认优先级与决策 A/B/C
3. 进入 P0 OMS Phase 1（`NUOTAO-OMS-LIFECYCLE-PHASE1-PLAN.md`）
