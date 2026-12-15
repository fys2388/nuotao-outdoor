# NUOTAO OMS Phase 1-B3 — 批量操作业务工作流设计方案

> 状态：**设计待审批，未开始编码**
> 基线：`02fdabcaf4ef681ed44484d45490875e9064187c`（B2 ACCEPTED / CLOSED）
> 分支：`os-p13-l3`
> 日期：2026-12-15

---

## 零、B3 必须继承的 B2 边界

| 边界 | 含义 | B3 不得违反 |
|---|---|---|
| **逐笔独立事务** | 每笔订单一个 session、一个 commit | 不得把部分成功报成整批成功/失败 |
| **无 batch-level response cache** | `batch_key` 只是派生种子 | 重提必须用**新**操作标识，并显式关联原操作 |

**这两条是本方案所有设计的前提。**

---

## 一、数据模型方案

### 1.1 为什么需要新增持久化

B2 的批次结果只存在于响应体中。一旦客户端丢失响应，就无法：

- 查询"那次批量操作到底做了什么"
- 筛选"哪些订单失败了"
- 重提失败项并保留与原操作的关联
- 导出供运营核对

因此需要两张表。

### 1.2 `batch_operations`（批次主记录）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | UUID PK | 内部主键 |
| `workspace_id` | UUID NOT NULL | 租户隔离 |
| `batch_id` | String(64) NOT NULL | **确定性派生**（同 B2），审计标识 |
| `batch_key` | String(128) NULL | 客户端种子；可为空 |
| `operation_type` | String(32) NOT NULL | 如 `order_status_transition` |
| `dimension` | String(16) NOT NULL | `order` / `payment` / `fulfillment` |
| `target_status` | String(24) NOT NULL | |
| `expected_current_status` | String(24) NULL | |
| `request_fingerprint` | String(64) NOT NULL | 请求体 SHA-256 |
| `actor_id` | String(64) NOT NULL | 来自 Principal |
| `actor_type` | String(16) NOT NULL | 来自 Principal |
| `source` | String(16) NOT NULL | 来自 Principal（api / admin / system） |
| `status` | String(16) NOT NULL | `running` / `completed` / `aborted` |
| `total` | Integer NOT NULL | 请求项数 |
| `processed` | Integer NOT NULL DEFAULT 0 | 实际处理数 |
| `succeeded` | Integer NOT NULL DEFAULT 0 | |
| `failed` | Integer NOT NULL DEFAULT 0 | |
| `uncertain` | Integer NOT NULL DEFAULT 0 | |
| `skipped` | Integer NOT NULL DEFAULT 0 | |
| `abort_reason` | String(48) NULL | |
| `parent_operation_id` | UUID NULL FK → 自身 | **重提关联原操作** |
| `trace_id` | String(64) NULL | |
| `created_at` | Timestamptz NOT NULL | |
| `completed_at` | Timestamptz NULL | |

**约束**：
- `UNIQUE (workspace_id, batch_id)`
- `INDEX (workspace_id, created_at DESC)` — 列表查询
- `INDEX (workspace_id, status)`
- `INDEX (workspace_id, parent_operation_id)` — 重提链
- `CHECK status IN ('running','completed','aborted')`
- `CHECK actor_type IN ('user','system','integration')`

### 1.3 `batch_operation_items`（逐笔结果）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | UUID PK | |
| `workspace_id` | UUID NOT NULL | 冗余，便于按租户直查 |
| `operation_id` | UUID NOT NULL FK → `batch_operations(id)` | |
| `order_id` | UUID NOT NULL | |
| `outcome` | String(16) NOT NULL | `success` / `failed` / `uncertain` / `skipped` |
| `error_code` | String(48) NULL | |
| `http_status` | Integer NULL | |
| `detail` | Text NULL | 不含 PII |
| `retryable` | Boolean NOT NULL DEFAULT false | |
| `from_status` | String(24) NULL | |
| `to_status` | String(24) NULL | |
| `history_id` | UUID NULL | 关联 `order_status_history` |
| `replayed` | Boolean NOT NULL DEFAULT false | |
| `idempotency_key` | String(128) NULL | 实际使用的每笔键 |
| `created_at` | Timestamptz NOT NULL | |

**约束**：
- `UNIQUE (workspace_id, operation_id, order_id)` — 同一批次内不重复
- `INDEX (workspace_id, operation_id, outcome)` — 按结果筛选
- `INDEX (workspace_id, order_id)` — 按订单反查历史批次
- `CHECK outcome IN ('success','failed','uncertain','skipped')`

### 1.4 与 `order_status_history` 的关系

`batch_operation_items.history_id` → `order_status_history.id`。

**不是**外键约束（因为历史表是 append-only 且带触发器，加 FK 会妨碍清理策略），而是**逻辑关联** + 索引。

`order_status_history.audit_metadata.batch_id` 保留 B2 的写入（不变）。

### 1.5 幂等键与重提策略

| 场景 | 行为 |
|---|---|
| 首次执行 | `batch_id = derive_batch_id(workspace, batch_key)`；每笔键 = item key 或 `derive_item_key(batch_key, order_id)` |
| **重提失败项** | **必须使用新的 `batch_key`**（客户端生成或服务端生成 `retry-<uuid>`）；新批次记录 `parent_operation_id` |
| 重提时已成功的订单 | 不在重提范围内（只重提 `outcome=failed` 且 `retryable=true`） |
| 重提时用旧 `batch_key` | **拒绝**，返回 422 `RETRY_REQUIRES_NEW_BATCH_KEY` |

**为什么不允许用旧 key 重提**：B2 没有 batch-level response cache，用旧 key 会让"这次重提"和"上次执行"的审计身份混在一起。新 key + `parent_operation_id` 既保持独立身份，又保留关联。

---

## 二、API 方案

### 2.1 端点清单

| 方法 | 路径 | 说明 | 优先级 |
|---|---|---|---|
| GET | `/api/v1/oms/batch-operations` | 批次列表（分页、筛选） | P0 |
| GET | `/api/v1/oms/batch-operations/{operation_id}` | 批次详情 + 汇总 | P0 |
| GET | `/api/v1/oms/batch-operations/{operation_id}/items` | 逐笔结果（分页、按 outcome 筛选） | P0 |
| POST | `/api/v1/oms/batch-operations/{operation_id}/retry-failed` | 重提失败项 | P0 |
| GET | `/api/v1/oms/batch-operations/{operation_id}/items/export` | CSV 导出 | P1 |

**权限**：
| 端点 | 权限 |
|---|---|
| 全部读 | `PERM_OMS_BATCH_STATUS` |
| 重提 | `PERM_OMS_BATCH_STATUS` + 每笔的 `PERM_OMS_STATUS_UPDATE`（由 `transition()` 内部检查） |
| 导出 | `PERM_OMS_BATCH_STATUS` + `PERM_OMS_EXPORT`（复用现有导出权限） |

### 2.2 列表

```http
GET /api/v1/oms/batch-operations?status=completed&operation_type=order_status_transition&from=...&to=...&page=1&page_size=20
```

响应：

```json
{
  "total": 42,
  "page": 1,
  "page_size": 20,
  "items": [
    {
      "operation_id": "uuid",
      "batch_id": "b_...",
      "batch_key": "client-key",
      "operation_type": "order_status_transition",
      "dimension": "order",
      "target_status": "confirmed",
      "status": "completed",
      "total": 10, "succeeded": 8, "failed": 2, "uncertain": 0, "skipped": 0,
      "abort_reason": null,
      "actor_id": "u-1", "actor_type": "user", "source": "api",
      "parent_operation_id": null,
      "created_at": "...", "completed_at": "..."
    }
  ]
}
```

### 2.3 详情

```json
{
  "operation_id": "uuid",
  "batch_id": "b_...",
  "status": "aborted",
  "total": 10, "processed": 4, "succeeded": 2, "failed": 1, "uncertain": 1, "skipped": 0,
  "abort_reason": "INFRASTRUCTURE_ERROR",
  "request_fingerprint": "sha256...",
  "parent_operation_id": null,
  "children": [{ "operation_id": "uuid", "created_at": "..." }],
  "retryable_count": 1,
  "trace_id": "..."
}
```

`children` 让调用方看到"这个批次被重提过几次"。

### 2.4 逐笔结果

```http
GET /api/v1/oms/batch-operations/{operation_id}/items?outcome=failed&page=1&page_size=50
```

响应逐笔，字段与 B2 的 `BatchStatusItemOut` 一致，**加上** `retryable` 与 `idempotency_key`。

**不返回** `detail` 中的任何 PII（服务层保证）。

### 2.5 重提失败项

```http
POST /api/v1/oms/batch-operations/{operation_id}/retry-failed
{
  "new_batch_key": "retry-2026-12-15-001",   // 可选；缺省由服务端生成 retry-<uuid>
  "item_ids": ["item-uuid-1", "item-uuid-2"] // 可选：只重提指定项
}
```

响应：与 B2 的 `BatchStatusOut` 结构一致，**加上** `parent_operation_id`。

#### 可重提判定（B3-B 裁定表，逐行实现，不得放宽）

| 原 outcome | `retryable` | 是否允许重提 | 说明 |
|---|---|---|---|
| `failed` | `true` | **允许** | 唯一默认允许的组合 |
| `failed` | `false` | 拒绝 | 业务失败且不可自动重试 |
| `uncertain` | 任意 | **拒绝** | 必须先核实原操作未生效；**不得**因 `retryable` 而放行 |
| `succeeded` | 任意 | 拒绝 | 已生效 |
| `skipped` | 任意 | 拒绝 | 批次内重复订单，不默认重提 |
| `not_executed` | 任意 | 拒绝 | 循环未到达，需重新发起新批次 |

**不确定提交结果的保护不可绕过**：`COMMIT_OUTCOME_UNKNOWN` 与
`ITEM_PERSISTENCE_UNKNOWN` 一律不可自动重提。换新 `batch_key`、指定子集、
重复点击都不能绕过——这三条路径必须走同一条判定。

#### 请求校验

| 情况 | 响应 |
|---|---|
| 原 operation 不属于当前 workspace | 404（不泄露存在性） |
| 无权限 | 403 |
| 无可重提项 | 422 `NOTHING_TO_RETRY` |
| `new_batch_key` 与原批次相同 | 422 `RETRY_REQUIRES_NEW_BATCH_KEY` |
| `new_batch_key` 已被同 workspace 使用 | 409 `IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST` |
| `item_ids` 中有不属于该 operation 的 id | 422 `ITEM_NOT_IN_OPERATION`（防跨租户 id 猜测） |
| `item_ids` 指向不可重提的项 | 422 `ITEM_NOT_RETRYABLE`（含原因码） |

#### 身份与关联

- 每次重提创建**新的** child operation（新 `batch_id`），不复用父 operation；
- `parent_operation_id` **只由服务端**写入，请求体不接受该字段；
- 原 operation 与原 item 结果**不可覆盖**：重提只读它们；
- 重提请求本身受批次级幂等保护——与首次执行共用 `open_operation` 的
  fingerprint 校验，因此重复提交同一个 `new_batch_key` 不会产生第二个批次。

#### 与父批次的关系

child operation 记录自己的 `dimension` / `target_status` /
`expected_current_status`，从父 operation 继承（重提是"同一个意图再试一次"），
因此 fingerprint 只由 `new_batch_key` 与订单集合决定。

### 2.6 CSV 导出

```http
GET /api/v1/oms/batch-operations/{operation_id}/items/export
```

#### 九个字段（顺序固定，B3-C 裁定）

| 序号 | 字段 | 说明 |
|---|---|---|
| 1 | `order_id` | 订单 ID |
| 2 | `outcome` | 执行结果 |
| 3 | `from_status` | 原状态 |
| 4 | `to_status` | 目标状态 |
| 5 | `error_code` | 错误代码 |
| 6 | `http_status` | HTTP 状态码 |
| 7 | `replayed` | 是否幂等重放（`true`/`false`） |
| 8 | `retryable` | 是否允许重提（`true`/`false`） |
| 9 | `created_at` | ISO 8601 UTC，带 `Z` |

**`created_at` 的来源**：`batch_operation_items` 自身带 `created_at`
（`DateTime(timezone=True)`，`server_default=func.now()`），因此导出的是
**item 行的创建时间**，不是 operation 的创建时间。无需为导出修改 B3-A 数据模型。

**明确排除**：客户姓名 / 邮箱 / 电话 / 地址 / 订单备注 / 任何 PII；
原始 `batch_key`；`request_fingerprint`；`detail`（即使已脱敏）；
`history_id` / `idempotency_key` / `trace_id`；数据库连接信息与认证信息。

#### 数据范围与状态门槛

- 只导出 `operation_id` 下的 item 行，**所有查询带 `workspace_id`**；
- 不接受 `item_id` 或任何可扩大范围的参数；
- 包含全部 outcome（`succeeded` / `failed` / `uncertain` / `skipped` /
  `not_executed` / `pending`）；
- **`completed` 与 `aborted` 允许导出**（两者都是终态）；
- **`running` 返回 409 `OPERATION_NOT_COMPLETED`**——中途导出的文件会被误读为
  最终结果。

#### 数量上限与流式读取

- `MAX_EXPORT_ROWS = 10_000`；
- 超限返回 **413 `EXPORT_LIMIT_EXCEEDED`**；
- **先计数再流式输出**：不允许先吐一部分 CSV 再发现超限；
- 用 `session.stream()` + `yield_per=EXPORT_BATCH_SIZE` 分批读取，
  峰值对象数不随导出行数增长；
- 排序 `order_id ASC`，重复导出得到相同文件。

#### CSV 公式注入防护（强制）

电子表格会在**去掉 CSV 引号之后**把 `=...` 当作公式执行，所以仅靠
`QUOTE_MINIMAL` 无法防护。唯一可靠的缓解是改变单元格内容。

| 层 | 做法 |
|---|---|
| 1 | 识别公式前导字符 `=` `+` `-` `@` |
| 2 | 先跳过前导空白与控制字符（空格 / TAB / CR / LF / VT / FF / NUL）再判断 |
| 3 | 命中则在**首字符前**加单引号 `'`（电子表格视为字面量） |
| 4 | 用 `csv.writer` 处理逗号、引号、换行 |
| 5 | UTF-8 **带 BOM**（`utf-8-sig`），行终止 `CRLF` |

防护只发生在**输出层**，不修改数据库原始值。

实现位置：`app/core/csv_safety.py`（`sanitize_cell` / `write_row`）。
B1 的订单导出保留它自己较窄的 `_safe_text`，**本阶段的收紧不影响已验收的
B1 响应**。

#### 权限

必须**同时**具备：

```
PERM_OMS_BATCH_STATUS  AND  PERM_OMS_EXPORT
```

（`oms.order.export`，B3-C 新增）。缺任一返回 403；未知或跨 workspace
operation 返回 404。

**授予范围与既有导出端点一致**：`admin` 与 `operator`。

既有订单导出 `GET /api/v1/oms/orders/export` 使用
`require_role("operator")`，该实现放行 `admin`，其余角色必须精确匹配
`operator` —— 因此 `operations` 原本**不能**导出。本阶段不扩大这一范围：

| 角色 | `PERM_OMS_EXPORT` |
|---|---|
| `admin` | ✓ |
| `operator` | ✓ |
| `operations` | ✗（既有导出端点同样 403） |
| `viewer` | ✗ |
| `system` / `integration` | ✗（机器身份不获得文件导出） |

#### 响应头

```
Content-Type: text/csv; charset=utf-8
Content-Disposition: attachment; filename="batch-operation-{operation_id}.csv"
Cache-Control: no-store
X-Content-Type-Options: nosniff
```

文件名只由 `operation_id` 派生，不含任何用户可控文本。空结果仍返回带表头的
合法 CSV。

---

## 三、管理后台交互方案

> **状态**：B3-D 为 **NOT AUTHORIZED**。本章是实现前的设计基线，
> 已按 B3-B / B3-C 的裁定同步（`sessionStorage`、`uncertain` 不可重提、
> `new_batch_key` 必填）。**未经授权不得开始编码。**

### 3.1 批量选择订单

- 订单列表页增加复选框 + "批量操作"按钮
- 选中后弹出操作面板：选择目标状态、填写 reason
- 前端校验：同一批次的订单必须同状态（否则提示分批）
- 上限 100 笔（与后端 `MAX_BATCH_ITEMS` 一致）

### 3.2 操作确认与客户端 key

- 显示：`N 笔订单` / `目标状态` / `当前状态`
- **必须**勾选"我确认这些订单都将变更为 X"
- 生成客户端 `batch_key`（`crypto.randomUUID()`）

**存储介质：`sessionStorage`（已裁定，不用 `localStorage`）**

| 对比 | `sessionStorage` | `localStorage` |
|---|---|---|
| 页面刷新 | 保留 | 保留 |
| 标签页关闭 | **清除** | 保留 |
| 浏览器重启 | **不保留** | 通常保留 |
| 跨会话残留风险 | 较低 | 较高 |
| 误重放风险 | 较低 | 较高 |

理由：批量操作依赖幂等 key，旧 key 意外参与新批次的代价远大于"换标签页要重新操作"。

**key 生命周期规则（强制）**：

1. 每次**新批次**生成**新的** `batch_key`；
2. 同一批次**刷新页面**时恢复原 key（从 `sessionStorage` 读取）；
3. 同一批次**网络重试**必须**复用**原 key；
4. 新批次**不得复用**旧 key；
5. 批次**完成或明确取消**后清理该 key；
6. **关闭标签页不要求跨标签页恢复**批次。

**不允许**：

- 前端自行生成或修改服务端的 `request_fingerprint`；
- 因为前端更换 key 而绕过服务端对 `uncertain` 的拒绝。

**`sessionStorage` 不是安全边界**：真正的幂等性与防重复执行仍由后端保证。

### 3.3 执行进度与结果

- 同步请求（B2 已是同步返回），前端显示 loading
- 结果面板：`成功 N / 失败 M / 未确定 K / 跳过 S`
- `aborted=true` 时高亮显示中止原因（`INFRASTRUCTURE_ERROR` /
  `COMMIT_OUTCOME_UNKNOWN` / `UNKNOWN_INTEGRITY_ERROR` / `UNEXPECTED_ERROR`）

### 3.4 成功 / 失败 / 未执行区分

| outcome | 展示 | 可重提 |
|---|---|---|
| `succeeded` | 绿色 | **否** |
| `failed` + `retryable=true` | 红色 + 错误码 | **是** |
| `failed` + `retryable=false` | 红色 + 错误码 + "不可自动重试" | **否** |
| `uncertain` | 橙色 + "结果未知，请先核实" | **否**（`retry_refusal()` 一律拒绝） |
| `skipped` | 灰色 + "批次内重复" | **否** |
| `not_executed` | 灰色 + "因批次中止未执行" | **否** |

> `uncertain` 在 UI 上**不得**显示"重试"按钮。它与
> `COMMIT_OUTCOME_UNKNOWN` / `ITEM_PERSISTENCE_UNKNOWN` 一样，必须先由人核实
> 原操作未生效，换 key 或点第二次都不能绕过。

### 3.5 失败筛选与重提

- 结果面板顶部筛选：`只看失败` / `只看可重提`
  （可重提 = `failed` 且 `retryable=true`，与服务端 `retry_refusal()` 一致）
- "重提失败项"按钮：
  - 生成**新的** `batch_key` 并写入 `sessionStorage`（同一批重提重试复用该 key）；
  - 调用 `POST /batch-operations/{operation_id}/retry-failed`；
  - **`new_batch_key` 是必填字段**（B3-B R1），前端不得留空依赖服务端生成；
  - 可选指定 `item_ids` 子集；子集中含不可重提项时服务端返回 422
    `ITEM_NOT_RETRYABLE`，前端应提示而**不得**自行缩小集合。
- 重提后在原批次详情页显示 `children`（服务端上限 20）。

### 3.6 导出入口

- 批次详情页提供"导出 CSV"按钮，调用
  `GET /batch-operations/{operation_id}/items/export`；
- 仅在 `completed` / `aborted` 时启用；`running` 时禁用并提示；
- 需 `oms.order.batch.status` + `oms.order.export` 双权限，缺一则隐藏入口
  （服务端仍会 403，前端隐藏只是体验优化）；
- 超过 10,000 行时服务端返回 413，前端提示"批次过大，无法导出"。

---

## 四、事务与一致性设计

### 4.1 逐笔独立事务（继承 B2）

`transition_batch()` 的行为不变。B3 在其**外层**增加记录：

```python
# 1. 创建 batch_operations 记录（status=running）
# 2. 调用 transition_batch()
# 3. 逐笔结果写入 batch_operation_items
# 4. 更新 batch_operations 汇总 + status
```

**关键**：步骤 3-4 的写入与步骤 2 的每笔事务是**分开**的。

- 若步骤 2 的某笔成功但步骤 3 写入失败 → 该笔订单状态已变，但批次记录缺项
- **缓解**：`batch_operation_items` 的写入在**每笔成功后立即**执行（同一循环内），而不是全部结束后批量写

### 4.2 部分成功语义（继承 B2）

| 场景 | 报告 |
|---|---|
| 全部成功 | `status=completed`, `failed=0` |
| 部分失败 | `status=completed`, `failed>0` |
| 中止 | `status=aborted`, `processed<total` |

**不得**把部分成功报成整批失败。

### 4.3 Outbox 与审计一致性

- 每笔成功转换的 Outbox 事件由 `transition()` 写入（不变）
- `batch_operation_items.history_id` 指向对应的 `order_status_history.id`
- **一致性检查**（只读诊断接口，P2）：给定 `operation_id`，列出所有 `history_id`，检查对应 Outbox 事件是否存在

### 4.4 重试不得重复执行已成功订单

- 重提只处理 `outcome in ('failed','uncertain')`
- 即使客户端错误地包含了已成功订单，服务层也会跳过（`outcome=skipped` + `ALREADY_SUCCEEDED`）
- 每笔的幂等键仍由 `transition()` 唯一索引保护

### 4.5 不假定 batch-level response cache

- 重提必须新 key
- 详情接口每次实时查询数据库，**不**缓存

---

## 五、迁移与兼容性

### 5.1 迁移

**需要 1 个 Alembic migration**（`0099_batch_operations`）：

- 新建 `batch_operations`
- 新建 `batch_operation_items`
- 索引与 CHECK 约束

**无数据回填**：B2 的批次历史没有持久化，无法回填（如实说明）。

### 5.2 不破坏已验收契约

| 项 | 是否改动 |
|---|---|
| B1 状态机 | **不改** |
| B1 三个端点 | **不改** |
| B2 `POST /orders/batch/status` 请求/响应 | **不改**（只在响应中新增 `operation_id`，向后兼容） |
| B2 幂等键语义 | **不改** |
| `order_status_history` 表结构 | **不改** |

**唯一变更**：B2 的批量响应新增 `operation_id` 字段（可选字段，不破坏现有客户端）。

---

## 六、分阶段实施与验收标准

### B3-A：数据模型 + 结果查询（P0）

| 项 | 内容 |
|---|---|
| 迁移 | `0099_batch_operations` |
| Service | `batch_operation_service`：`record_operation()` / `record_item()` / `list_operations()` / `get_operation()` / `list_items()` |
| 端点 | `GET /batch-operations`、`GET /batch-operations/{id}`、`GET /batch-operations/{id}/items` |
| 改造 | B2 的 `transition_batch` 调用后写记录 |
| 测试 | 12 项：记录写入、汇总正确、租户隔离、分页、筛选、404 |

**验收**：执行一次批量操作后，能通过 API 查到批次和逐笔结果，且与响应体一致。

### B3-B：失败筛选 + 重提（P0）

| 项 | 内容 |
|---|---|
| Service | `retry_failed(operation_id, new_batch_key, item_keys)` |
| 端点 | `POST /batch-operations/{id}/retry-failed` |
| 测试 | 10 项：只重提失败项、已成功跳过、旧 key 拒绝、无项 422、新批次关联 `parent_operation_id`、幂等 |

**验收**：重提后原批次 `children` 可见，新批次只包含原失败项。

### B3-C：CSV 导出（P1）

| 项 | 内容 |
|---|---|
| 端点 | `GET /batch-operations/{id}/items/export` |
| 测试 | 5 项：列头、流式、租户隔离、空批次、权限 |

### B3-D：管理后台交互（P2）

| 项 | 内容 |
|---|---|
| 前端 | 订单列表批量选择、操作面板、结果面板、失败筛选、重提 |
| 测试 | E2E（Playwright）6 项 |

### 6.1 PostgreSQL 验证要求

- B3-A 的迁移与查询必须在 PostgreSQL 上验证
- **测试基础设施风险（须先解决）**：见第七节

### 6.2 回滚方案

| 阶段 | 回滚 |
|---|---|
| B3-A | `alembic downgrade` 删除两表；B2 端点行为不变（只是不再写记录） |
| B3-B | 删除 retry 端点；已重提的数据保留（独立批次） |
| B3-C | 删除导出端点 |
| B3-D | 前端回滚 |

---

## 七、测试基础设施风险（B2 验收时记录）

### 7.1 问题

`02fdabc` 中的 PostgreSQL fixture 与独立脚本使用：

```sql
DROP SCHEMA public CASCADE
```

**风险**：若 `TEST_DATABASE_URL` 指向错误数据库，会删除该库整个 `public` schema。

### 7.2 B3 必须加的保护（P0，先于 B3-A 编码）

| 保护 | 实现 |
|---|---|
| **专用测试库** | 数据库名必须以 `_test` 结尾 |
| **fail-closed 校验** | 连接后立即 `SELECT current_database()`，不匹配则拒绝执行 |
| **显式授权** | 需要 `ALLOW_SCHEMA_RESET=1` 环境变量，否则跳过 reset |
| **禁止生产** | 若 `APP_ENV=production` 或库名含 `prod`，直接拒绝 |
| **独立脚本同保护** | `verify_*.py` 脚本共用同一保护函数 |

### 7.3 实现位置

新增 `backend/tests/db_guard.py`（或 `backend/scripts/_db_guard.py`）：

```python
def assert_disposable_test_database(dsn: str) -> None:
    """Fail closed unless the target is clearly a disposable test database."""
```

**这一项应在 B3-A 编码前完成**，作为 B3 的前置。

---

## 八、约束（本方案）

- 本方案**不修改业务代码**，不新增 migration
- 不执行生产 SSH / 部署 / WooCommerce 写入
- 不修改 PR #79，不触碰 R7，不合并 PR
- 不启动 1-C
- 等 ChatGPT 审批后再编码

---

## 九、开放问题（需裁定）

1. `batch_operations` 的 `request_fingerprint` 是否必要？（用于检测"同 key 不同请求"，但 B2 已有每笔的 payload hash）
2. 重提时是否允许部分重提（`item_keys` 参数）？还是只允许"全部失败项"？
3. `batch_operation_items` 是否需要保留 `detail`（错误信息）？可能与 PII 冲突
4. B3-A 是否包含"B2 响应新增 `operation_id`"这一向后兼容变更？
5. `DROP SCHEMA` 保护是否作为 B3-A 的前置（推荐：是）？
