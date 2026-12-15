# O1 — OMS Phase 1 能力总览（功能交付矩阵）

> 阶段：`NUOTAO-OMS-PHASE1-OPS-HANDOVER`（READ ONLY）
> 基线 commit：`237a276`（分支 `os-p13-l3`）
> 事实来源：`backend/app/api/v1/endpoints/oms.py`、`backend/app/schemas/oms.py`、
> `backend/app/services/`、`backend/app/core/principal.py`、`backend/alembic/versions/`、
> `backend/tests/test_oms*.py`、Git 历史。
> 本文所有路径均相对 `backend/`，除非另有说明。

---

## 一、权限模型（先看这一节，后面各模块只引用）

权限常量定义在 `app/core/principal.py`：

| 常量 | 字符串值 | 含义 |
|---|---|---|
| `PERM_OMS_STATUS_READ` | `oms.order.status.read` | 读取订单状态与历史 |
| `PERM_OMS_STATUS_UPDATE` | `oms.order.status.update` | 单笔状态变更 |
| `PERM_OMS_BATCH_STATUS` | `oms.order.batch.status` | 批量状态变更与批次记录 |
| `PERM_OMS_RECOVER_FAILED` | `oms.order.recover_failed` | 恢复失败订单 |
| `PERM_OMS_MANUAL_OVERRIDE` | `oms.order.manual_override` | 人工越权覆盖 |
| `PERM_OMS_EXPORT` | `oms.order.export` | 把订单数据导出到系统外 |

角色 → 权限：

- `_OPERATOR_PERMISSIONS`：operator 的常规权限集合（**不含** `EXPORT`）
- `_OPERATOR_WITH_EXPORT = _OPERATOR_PERMISSIONS | {PERM_OMS_EXPORT}`
- `ROLE_PERMISSIONS`：
  - `admin` → 全部
  - `operator` → `_OPERATOR_WITH_EXPORT`
  - `operations` / `system` / `integration` → `_OPERATOR_PERMISSIONS`（**不含** `EXPORT`）

**结论**：**持有 `oms.order.export` 的角色恰好是 `admin` 与 `operator` 两个**。
这条在 `tests/test_oms_b3c_export.py::test_no_role_inherits_export_implicitly`
中被全表扫描断言，防止后续被无意放宽。

另有两条旧式守卫：`OperatorUser = Depends(require_role("operator"))`，
其实现是"`admin` 直接放行，其余角色必须**精确等于** `operator`"。
B1 的订单列表与订单导出使用它。

---

## 二、B1 — 单笔订单状态 API

| 项 | 内容 |
|---|---|
| 业务目的 | 让运营按状态机变更**单笔**订单的状态维度，并留下可审计记录 |
| 主体 commit | `db02d91` `feat(oms): single-order status API with trusted principal (Phase 1-B1)` |
| 整改 commit | `aa637d2`、`0ca4314`、`df117e7`、`276c22a`、`0730822`（B1-R1…R5） |
| 测试 | `tests/test_oms_status_api.py` |

### API

| 方法 | 路径 | 处理函数 |
|---|---|---|
| `POST` | `/api/v1/oms/orders/{order_id}/status` | `transition_order_status` |
| `GET` | `/api/v1/oms/orders/{order_id}/status-history` | `get_order_status_history` |
| `GET` | `/api/v1/oms/orders/{order_id}/allowed-transitions` | `get_allowed_transitions` |
| `GET` | `/api/v1/oms/orders` | `list_unified_orders`（`OperatorUser`） |
| `GET` | `/api/v1/oms/orders/{source_type}/{source_id}` | `get_unified_order`（`OperatorUser`） |
| `GET` | `/api/v1/oms/orders/export` | `export_unified_orders`（`OperatorUser`） |

**权限**：状态变更通过 `principal: CurrentPrincipal` 传入，
由服务层按维度检查对应权限；列表/详情/导出走 `require_role("operator")`。

**幂等**：状态变更接受 `Idempotency-Key` 请求头（`Header(alias="Idempotency-Key")`，
最长 128）。重放时**重新检查特殊权限**（B1-R1/R2 的整改点），
不因"之前成功过"就跳过鉴权。

### 核心数据模型

- `orders`（B2C）与 `b2b_orders`（B2B）是**两张表**，由统一视图投影到同一列表；
  `source_id` 是各自表的主键，`order_key = "<source_type>:<source_id>"`。
- `order_status_history`：只追加的审计表（migration `0098`）。
- `operation_logs`：操作日志（**无 migration**，见 O3 / TD-002）。
- `outbox_events`：事务内事件（migration `0096`）。

### 正常业务流程

1. 客户端 `POST /orders/{id}/status`，携带 `target_status`、`reason` 与可选
   `expected_current_status`（乐观并发）。
2. 服务层校验：权限 → 状态机允许的转换 → 期望当前状态 → 行锁。
3. 在同一事务内写：订单状态、`order_status_history`、`operation_logs`、
   `outbox_events`。
4. 返回新状态与 `history_id`。

### 异常处理

- 状态机不允许的转换 → 422；
- 期望当前状态不匹配 → 409（并发冲突）；
- 权限不足 → 403；
- `IntegrityError` 恢复路径上**再次检查权限**（B1-R3）。

---

## 三、B2 — 批量状态 API

| 项 | 内容 |
|---|---|
| 业务目的 | 一次请求对最多 100 笔订单执行同一状态变更，且单笔失败不影响其他单笔 |
| 主体 commit | `783e4bf` `feat(oms): batch status API with per-item transactions (Phase 1-B2)` |
| 整改 commit | `64a5e3a`（B2-R1：约束派生 item key、覆盖中止路径） |
| 设计文档 | `docs/NUOTAO-OMS-PHASE1-B2-DESIGN.md` 及 `-R1-R3-SUPPLEMENT.md` |
| 测试 | `tests/test_oms_batch_api.py`、`tests/test_oms.py` |

### API

`POST /api/v1/oms/orders/batch/status` → `transition_order_status_batch`

请求头 `Idempotency-Key`（可选但**强烈建议**，客户端必填）；
请求体 `BatchStatusIn`：`items[{order_id, idempotency_key?}]`、`dimension`、
`target_status`、`expected_current_status?`、`reason?`、`metadata?`。

**上限 `MAX_BATCH_ITEMS = 100`**。

### 核心语义

- **每笔订单独立 session、独立事务**：一笔业务失败只影响该笔。
- 每笔 outcome 为 `success` / `failed` / `uncertain` / `skipped` 之一。
- `skipped` = 批次内重复订单。
- `uncertain` = 提交结果未知（未预期异常、未知 `IntegrityError`、commit 异常），
  **不可自动重试**。
- 整个批次可 `aborted`，此时 `abort_reason` 必填，取值为
  `INFRASTRUCTURE_ERROR` / `COMMIT_OUTCOME_UNKNOWN` / `UNKNOWN_INTEGRITY_ERROR` /
  `UNEXPECTED_ERROR`。

### 幂等

`Idempotency-Key` 决定派生 `batch_id` 与每笔的 item key。
**同一 key 配不同请求内容 → 409 `IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST`**。

---

## 四、B3-A — 批次持久化与查询

| 项 | 内容 |
|---|---|
| 业务目的 | 把每次批量操作落库，使"这批做了什么、哪笔失败"在请求结束后仍可查 |
| 主体 commit | `d87926f`（step 1）→ `814089e`（step 2）→ `d419f78`（step 3/4）→ `c501980`（PG 证据） |
| 整改 commit | `1c1d7aa`（R1/R2/R3） |
| 设计文档 | `docs/NUOTAO-OMS-PHASE1-B3-DESIGN.md` |
| migration | `0099_batch_operations`（**不得修改**） |
| 测试 | `tests/test_oms_batch_operation_api.py`、`tests/test_oms_b3a_remediation.py` |

### API

| 方法 | 路径 |
|---|---|
| `GET` | `/api/v1/oms/batch-operations`（`status` / `operation_type` / `page` / `page_size`） |
| `GET` | `/api/v1/oms/batch-operations/{operation_id}` |
| `GET` | `/api/v1/oms/batch-operations/{operation_id}/items`（`outcome` / `page` / `page_size`） |

### 数据模型

`batch_operations`：

- `UNIQUE(workspace_id, batch_id)`；
- 约束：`processed = succeeded + failed + uncertain + skipped + not_executed`，
  `processed <= total`；
- `aborted` 必须有 `abort_reason`；
- **不保存原始 `batch_key`**（只存派生的 `batch_id`）。

`batch_operation_items`：

- `UNIQUE(workspace_id, operation_id, order_id)`；
- outcome 六态：`pending` / `succeeded` / `failed` / `uncertain` / `skipped` /
  `not_executed`。

### 关键实现约束

**批次记录在"每笔订单的事务内"写入**，与订单状态、History、OperationLog、
Outbox 以及该笔的成功结果**同事务提交**。因此不会出现"订单改了但批次记录没写"
或反之。

---

## 五、B3-B — 失败重提

| 项 | 内容 |
|---|---|
| 业务目的 | 让运营可以安全地重跑失败项，同时杜绝把"结果未知"当成失败重跑 |
| 主体 commit | `ff68383` |
| 整改 commit | `178fb7e`（B3-B R1：`new_batch_key` 改为必填） |
| 测试 | `tests/test_oms_b3b_retry.py`、`tests/test_oms_batch_remediation.py` |

### API

`POST /api/v1/oms/batch-operations/{operation_id}/retry-failed`

请求体 `BatchRetryIn`：

- `new_batch_key` —— **必填**（服务端从不生成）；
- `item_ids?` —— 可选子集。

### 语义

- 仅 `failed` 且 `retryable=true` 可重提；
- `uncertain` **一律拒绝**，与 `retryable` 标志无关（不依赖标志）；
- `COMMIT_OUTCOME_UNKNOWN` / `ITEM_PERSISTENCE_UNKNOWN` 单独列出并禁止；
- `parent_operation_id` 由服务端写入，并纳入 `request_fingerprint`
  （仅在非 `None` 时追加，保持与 B3-A 的兼容）。

### 错误码

| 错误码 | 触发 |
|---|---|
| `NOTHING_TO_RETRY` | 没有可重提项 |
| `ITEM_NOT_IN_OPERATION` | 子集含不属于该批次的记录 |
| `ITEM_NOT_RETRYABLE` | 子集含不可重提项（含 `uncertain`） |
| `RETRY_REQUIRES_NEW_BATCH_KEY` | 缺少 `new_batch_key` |

---

## 六、B3-C — 批次 CSV 导出

| 项 | 内容 |
|---|---|
| 业务目的 | 把一批的逐笔结果导出成可离线核对的 CSV |
| 主体 commit | `ab10152` |
| 整改 commit | `76d54f6`（C-10 公式注入完整性 + 权限收紧） |
| 补证文档 | `docs/NUOTAO-OMS-PHASE1-B3-C-FINAL-SUPPLEMENT.md` |
| 测试 | `tests/test_oms_b3c_export.py`（50 项） |

### API

`GET /api/v1/oms/batch-operations/{operation_id}/items/export`

**双权限**：`oms.order.batch.status` **且** `oms.order.export`，缺一不可。

### 行为

- 状态 `running` → 409 `OPERATION_NOT_COMPLETED`；
- `completed` / `aborted` → 允许；
- **先计数后输出**：超过 `MAX_EXPORT_ROWS = 10000` → 413 `EXPORT_LIMIT_EXCEEDED`；
- 排序 `order_id ASC`（确定性）；
- `session.stream()` + `yield_per=500`，块 64KB。

### 响应头

```
Content-Type: text/csv; charset=utf-8
Content-Disposition: attachment; filename="batch-operation-{operation_id}.csv"
Cache-Control: no-store
X-Content-Type-Options: nosniff
```

### 九列固定顺序

`order_id, outcome, from_status, to_status, error_code, http_status, replayed,
retryable, created_at`

`created_at` 用 **item 自身**的时间戳，ISO 8601 UTC + `Z`。

### 公式注入防护（C-10）

统一由 `app/core/csv_safety.py` 的 `sanitize_cell()` / `write_row()` 处理：

- 跳过**所有** Unicode 可忽略前导字符（`str.isspace()` 或类别 `Cc`/`Cf`），
  覆盖 NBSP `\u00a0`、全角空格 `\u3000`、行/段分隔符、BOM、零宽空格；
- 仅当跳过后的**第一个可见字符**是 `= + - @` 时前置 `'`。

因此 `\t=1+1` 被防护，而 `\tSUM(A1)`、`\u00a0hello` 不被破坏。

**输出层防护，不修改数据库原值**。与 B1 的 `_safe_text` 相互独立。

---

## 七、B3-D — 前端批次管理

| 项 | 内容 |
|---|---|
| 业务目的 | 让运营在管理后台完成"选订单 → 确认 → 执行 → 看结果 → 重提 → 导出" |
| 主体 commit | `90aa869`（第一批：API 客户端 + 批量入口 + 结果面板）<br>`fd87b33`（第二批：批次记录 + 详情 + 导出） |
| 整改 commit | `237a276`（B1 导出错误提示，附带修复结构化错误解析） |
| 测试 | `frontend/e2e/b3d-batch-operations.spec.ts`、`frontend/e2e/b3d-full-batch.spec.ts`、`frontend/e2e/b1-export-errors.spec.ts` |

### 页面与路由

| 路由 | 组件 | 作用 |
|---|---|---|
| `/oms/orders` | `OmsOrders.tsx` | 统一订单列表 + 复选框 + 批量入口 + 批次记录入口 |
| `/oms/batches` | `OmsBatchOperations.tsx` | 批次列表（服务端分页 + 状态筛选） |
| `/oms/batches/:operationId` | `OmsBatchOperationDetail.tsx` | 批次详情 + 逐笔分页筛选 + 重提 + 导出 |

### 关键业务约束（前端）

| 约束 | 实现位置 |
|---|---|
| 只允许 B2C 订单进入批量集合 | `OmsOrders.tsx::isSelectable`（B2B 在 `b2b_orders`，批量端点只写 `orders`） |
| 跨页选择集合不被翻页/筛选改变 | `Map<内部订单ID, OmsOrder>` |
| 上限 100 | `MAX_BATCH_ITEMS` |
| 未勾选确认不得提交 | Form 校验器（e2e 断言**不产生任何网络请求**） |
| 幂等 key 生命周期 | `src/hooks/useBatchKey.ts`（`sessionStorage`） |
| `uncertain` 无重试入口 | 结果面板与详情页均显示"需人工核实" |
| 分页/筛选走服务端 | 查询参数，不在浏览器过滤 |

### 幂等 key 生命周期

`sessionStorage['oms.batch.pending'] = { key, signature }`：

| 情况 | 行为 |
|---|---|
| 无已存 key | 生成并保存 |
| signature 相同 | **复用**（刷新恢复、网络重试） |
| signature 不同 | 返回 `conflict`，**不生成新 key**，要求用户显式确认 |
| 提交成功 | 清除 |
| 网络/服务异常 | **保留**，重试复用 |

`signature` 是本地请求描述（订单集合 + 维度 + 目标 + 期望 + reason），
**不是**后端的 `request_fingerprint`——前端从不计算或发送该值。

**重要业务规则**：放弃本地 key **不会撤销**后端已经执行或仍在执行的旧批次；
旧批次的真实结果必须到批次记录中核实。

---

## 八、能力矩阵总表

| 阶段 | 能力 | 端点 | 关键权限 | 主要模型 | 验收 commit |
|---|---|---|---|---|---|
| B1 | 单笔状态变更 + 历史 + 允许转换 | `POST /orders/{id}/status` 等 | 维度对应权限 | `orders`、`order_status_history`、`operation_logs`、`outbox_events` | `db02d91` |
| B1 | 统一只读视图 + 订单 CSV 导出 | `GET /orders`、`/orders/export` | `require_role("operator")` | 同上（只读） | `00b4ca0` |
| B2 | 批量状态变更（每笔独立事务） | `POST /orders/batch/status` | `CurrentPrincipal` | 同上 | `783e4bf` |
| B3-A | 批次记录与查询 | `GET /batch-operations*` | `CurrentPrincipal` | `batch_operations`、`batch_operation_items` | `d87926f`…`1c1d7aa` |
| B3-B | 失败重提 | `POST /batch-operations/{id}/retry-failed` | `CurrentPrincipal` | 同上 | `ff68383`、`178fb7e` |
| B3-C | 批次 CSV 导出 | `GET /batch-operations/{id}/items/export` | `batch.status` **且** `export` | 同上 | `ab10152`、`76d54f6` |
| B3-D | 管理后台批次操作 | 前端页面 | 由后端裁决 | — | `90aa869`、`fd87b33` |

---

## 九、测试证据索引

| 测试文件 | 覆盖 |
|---|---|
| `tests/test_oms.py` | 统一视图投影与基础查询 |
| `tests/test_oms_status_api.py` | B1 单笔状态变更 |
| `tests/test_oms_export.py` | B1 订单 CSV 导出 |
| `tests/test_oms_batch_api.py` | B2 批量 API |
| `tests/test_oms_batch_operation_api.py` | B3-A 查询端点 |
| `tests/test_oms_b3a_remediation.py` | B3-A 三项整改 |
| `tests/test_oms_b3b_retry.py` | B3-B 重提与拒绝规则 |
| `tests/test_oms_batch_remediation.py` | B2-R1 / B3 相关整改 |
| `tests/test_oms_b3c_export.py` | B3-C 导出（50 项，含 Unicode 矩阵与权限持有者） |
| `frontend/e2e/b3d-full-batch.spec.ts` | B3-D 全链路 8 项 |
| `frontend/e2e/b1-export-errors.spec.ts` | B1 导出错误提示 4 项 |

最近一次回归记录（B3-C 补证时）：**222 passed, 2 skipped, 0 failed**；
PostgreSQL 16.2 验证 **RESULT: PASS**。
B3-D 两批的 e2e：**8 passed, 0 failed, 0 flaky**。

> 说明：PostgreSQL 证据由独立脚本 `backend/scripts/verify_b3c_postgres.py`
> 提供，而非 pytest 夹具——原因见 O2「测试环境的已知限制」。
