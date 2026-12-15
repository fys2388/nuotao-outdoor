# O4 — OMS 故障处理 Runbook

> 阶段：`NUOTAO-OMS-PHASE1-OPS-HANDOVER`（READ ONLY）
> 基线 commit：`237a276`
>
> 命令标记沿用 O2：`[只读]` / `[本地测试]` / `[有副作用·仅记录]`。
> 本阶段**不执行**任何有副作用命令。
>
> **总原则**：先只读判断，再决定是否处置；任何会改变业务数据的动作都必须
> 有人确认。**结果未知 ≠ 失败**，这是本 Runbook 反复强调的一条。

---

## 通用前置检查（所有场景都先做这三步）

```bash
# 1. [只读] 应用是否存活
curl -fsS http://<host>:8000/api/v1/healthz

# 2. [只读] 数据库与迁移是否一致
cd backend && alembic current && alembic heads

# 3. [只读] 关键表是否存在
psql "$DATABASE_URL_PSQL" -c "SELECT to_regclass('public.operation_logs'),
  to_regclass('public.batch_operations'),
  to_regclass('public.batch_operation_items'),
  to_regclass('public.order_status_history');"
```

若第 3 步任一为 `NULL`，先跳到 **R7：关键表缺失**，不要继续后续处置。

---

## R1 — 批次长时间停在 `running`

### 判断依据

```sql
-- [只读] 找出运行超过 30 分钟仍未结束的批次
SELECT operation_id, batch_id, status, total, processed,
       succeeded, failed, uncertain, skipped, not_executed,
       abort_reason, created_at
FROM batch_operations
WHERE status = 'running'
  AND created_at < now() - interval '30 minutes'
ORDER BY created_at;
```

```sql
-- [只读] 看该批次的逐笔分布
SELECT outcome, count(*)
FROM batch_operation_items
WHERE operation_id = '<operation_id>'
GROUP BY outcome;
```

### 判断原则

| 观察 | 含义 |
|---|---|
| `processed` 仍在增长 | 批次仍在推进，**不要干预** |
| `processed` 长时间不变，且无 `pending` 项 | 进程可能已中断，记录残留为 `running` |
| 存在大量 `pending` 项 | 执行被中断 |

### 处置原则

1. **先只读查询，不擅自中止批次**；
2. 核对应用进程是否在该时间段重启过（容器重启 / 部署 / OOM）；
3. 若确认进程已中断且批次不会再推进，**升级到 Owner**，由 Owner 决定是否人工
   修正状态——**不要**直接 `UPDATE batch_operations`；
4. 在 Owner 确认前，该批次的相关订单**不要**再发起新的批量变更。

### 禁止动作

- ❌ 直接改数据库把 `running` 改成 `completed` / `aborted`
- ❌ 在未核实逐笔结果前对同一批订单重新提交
- ❌ 用新 `batch_key` 重跑整批（会绕过幂等保护）

---

## R2 — 批次执行失败（有 `failed` 项）

### 判断依据

```bash
# [只读] 看失败项的错误码分布
curl -fsS -H "Authorization: Bearer $TOKEN" \
  "http://<host>:8000/api/v1/oms/batch-operations/<operation_id>/items?outcome=failed&page=1&page_size=50"
```

```sql
-- [只读] 错误码聚合
SELECT error_code, http_status, retryable, count(*)
FROM batch_operation_items
WHERE operation_id = '<operation_id>' AND outcome = 'failed'
GROUP BY error_code, http_status, retryable
ORDER BY count(*) DESC;
```

### 处置原则

1. 先按 `error_code` 分类，**区分业务失败与基础设施失败**；
2. 只有 `failed` 且 `retryable=true` 才可重提；
3. 若失败集中在某个外部数据源（如 WooCommerce 不可用），先修数据源，
   再重提——否则重提只会再失败一次；
4. 重提必须带**新的** `new_batch_key`。

### 重提命令

```bash
# [有副作用·仅记录] 仅重提指定 item（本阶段不执行）
curl -fsS -X POST -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"new_batch_key":"ops-retry-<uuid>","item_ids":["<item_id>"]}' \
  "http://<host>:8000/api/v1/oms/batch-operations/<operation_id>/retry-failed"
```

### 禁止动作

- ❌ 对 `retryable=false` 的失败项强行重提（服务端会拒绝，不要试图绕过）
- ❌ 用同一个 `new_batch_key` 重试两次不同内容（会触发 409）

---

## R3 — 出现 `uncertain`（结果未知）

### 为什么这是最需要谨慎的一类

`uncertain` 表示**提交结果未知**：原操作可能已生效，也可能没有。
它**不是失败**。把它当失败重跑，可能造成重复执行。

### 判断依据

```sql
-- [只读] 列出 uncertain 项
SELECT order_id, error_code, detail, created_at
FROM batch_operation_items
WHERE operation_id = '<operation_id>' AND outcome = 'uncertain';
```

```sql
-- [只读] 交叉核实该订单是否其实已经变更成功
SELECT order_id, from_status, to_status, created_at, actor_id
FROM order_status_history
WHERE order_id IN ('<order_id_1>', '<order_id_2>')
ORDER BY created_at DESC;
```

```sql
-- [只读] 看订单当前真实状态
SELECT id, status, payment_status, fulfillment_status, updated_at
FROM orders
WHERE id IN ('<order_id_1>', '<order_id_2>');
```

### 处置原则

1. **人工核实**：用上面的 `order_status_history` 与 `orders` 对照，
   判断该订单是否已经达到目标状态；
2. **已生效** → 不需要重提，只需在业务上确认并记录；
3. **未生效** → 也不能直接重提，必须先由 Owner 明确授权，
   因为服务端会一律拒绝 `uncertain`，任何"绕过"手段都是违规操作；
4. 在核实完成前，该订单**不要**参与新的批量操作。

### 禁止动作

- ❌ 自动重试 `uncertain`
- ❌ 通过前端"放弃旧批次并提交"来间接重跑（这不改变后端对 `uncertain` 的拒绝）
- ❌ 修改 `batch_operation_items.outcome` 把它改成 `failed`

---

## R4 — 重提冲突（409 / 422）

### 4.1 `409 IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST`

**原因**：同一个 `Idempotency-Key` 被用于**内容不同**的请求。

**处置**：

1. `[只读]` 确认该 key 之前提交过什么（看 `batch_operations.batch_id` 对应的
   记录）；
2. 这不是错误数据，而是幂等保护在起作用——**旧批次可能已经执行**；
3. 若要发起新请求，必须使用**新的** key，并明确这是一次新批次。

```sql
-- [只读] 按 batch_id 查历史
SELECT operation_id, batch_id, status, total, processed, created_at
FROM batch_operations
WHERE batch_id = '<batch_id>';
```

### 4.2 `422 ITEM_NOT_RETRYABLE`

**原因**：重提子集里包含不可重提项（`uncertain`、`retryable=false`、
或不属于该批次）。

**处置**：

1. `[只读]` 重新拉取该批次的逐笔结果，确认哪些真的可重提；
2. **不要**自行缩小集合后静默重提——要让人明确知道被排除了哪些；
3. 若被排除项包含 `uncertain`，转 R3。

### 4.3 `422 NOTHING_TO_RETRY`

**原因**：该批次没有可重提项。

**处置**：转 R3（如果都是 `uncertain`）或确认已全部成功。

### 4.4 `422 RETRY_REQUIRES_NEW_BATCH_KEY`

**原因**：缺少 `new_batch_key`。服务端从不生成该 key。

**处置**：补上新的 key 重试。

---

## R5 — CSV 导出失败

### 5.1 先分清是哪种导出

| 导出 | 端点 | 上限 |
|---|---|---|
| 订单列表导出 | `GET /api/v1/oms/orders/export` | `OMS_EXPORT_MAX_ROWS`（默认 10000） |
| 批次逐笔导出 | `GET /api/v1/oms/batch-operations/{id}/items/export` | `MAX_EXPORT_ROWS`（10000） |

### 5.2 按状态码处置

| 状态 | 错误码 | 判断 | 处置 |
|---|---|---|---|
| 409 | `OPERATION_NOT_COMPLETED` | 批次仍 `running` | 等结束；若卡住转 R1 |
| 413 | `EXPORT_LIMIT_EXCEEDED` | 超过 10000 行 | 按 `outcome` 筛选后分批导出 |
| 403 | — | 缺 `oms.order.export` 或 `oms.order.batch.status` | 转 R6 |
| 404 | — | ID 错误或跨 Workspace | 核对归属（转 R6） |
| 400 | — | 订单导出超出上限 | 缩小时间范围 |
| 503 | — | 两个订单来源均不可用 | 检查数据源连通性 |
| 200 但 `x-oms-partial: true` | — | 文件不完整 | 提示业务方，补全后重导 |

### 5.3 判定"导出成功"的唯一标准

**只有 HTTP 2xx 才开始下载**。前端已按此实现：
失败时不会产生文件，并会显示可读原因。

**运维须知**：如果用户说"导出了但文件是空的/损坏的"，先确认响应状态码，
不要假设是数据问题。

### 5.4 关于导出文件里的 `'=1`

这是**公式注入防护**的正常结果（跳过 Unicode 前导空白后若首字符为
`= + - @` 则前置 `'`）。**不是数据错误**，不要试图"修掉"。

### 禁止动作

- ❌ 为了导出而调大 `MAX_EXPORT_ROWS`
- ❌ 绕过双权限（`batch.status` + `export`）
- ❌ 把失败响应当作成功文件交付给业务方

---

## R6 — Workspace 访问失败 / 权限不足

### 判断依据

```bash
# [只读] 当前身份
curl -fsS -H "Authorization: Bearer $TOKEN" http://<host>:8000/api/v1/auth/me
```

```sql
-- [只读] 资源归属
SELECT operation_id, workspace_id FROM batch_operations WHERE operation_id = '<id>';
```

### 处置原则

1. **403**：角色/权限不足。按 O1 第一节的角色→权限表核对；
   特别注意 `oms.order.export` **只给 `admin` 与 `operator`**；
2. **404 但 ID 确定正确**：几乎总是 **Workspace 不匹配**
   （跨 Workspace 故意返回 404，避免泄露资源存在性）；
3. **503**：`OMS_READ_ENABLED=false`，不是权限问题。

### 禁止动作

- ❌ 直接改数据库里的 `workspace_id` 来"打通"
- ❌ 给 `operations` / `system` / `integration` 角色授予 `oms.order.export`
  （这会破坏 B3-C 已验收的最小权限结论）

---

## R7 — 关键表缺失（`operation_logs` 等）

### 现象

- 订单状态变更报错，日志出现 `no such table: operation_logs`（SQLite）
  或 PostgreSQL 的 `relation "operation_logs" does not exist`；
- 或 `SELECT to_regclass('public.operation_logs')` 返回 `NULL`。

### 为什么会发生（已核实的根因）

- `OperationLog` 模型定义在 `app/models/operation_log.py`，
  **`app/models/__init__.py` 未导出它**，但被 `operation_log_service` 与
  `order_status_service` 间接导入，因此**会**注册进 `Base.metadata`；
- **`alembic/versions/` 的 95 个 migration 中，0 个创建 `operation_logs`**；
- `app/` 中**没有 `create_all`**，`lifespan` 与 `init_db.py` **都不建表**。

**结论**：仅用 `alembic upgrade head` 初始化的库会缺这张表。
详细证据见 **O3 / TD-002**。

### 处置原则

1. **核实，不要假设**：先用 `to_regclass` 确认该环境是否真的缺表；
2. 若确认缺表，**升级到 Owner**——修复需要新增 migration，属结构性变更，
   超出本阶段授权；
3. 在修复前，避免对缺表环境发起订单状态变更（会持续失败）。

### 禁止动作

- ❌ 手工 `CREATE TABLE operation_logs ...`（会造成迁移漂移）
- ❌ 在生产执行 `Base.metadata.create_all()`
- ❌ 因为"模型没在 `__init__.py` 导出"就断定生产缺表——**必须先核实**

---

## R8 — 用户"放弃旧批次"后的误解

### 场景

运营在管理后台遇到"检测到未完成的批次"，点击"放弃旧批次并提交"后，
以为原来的批次被取消了。

### 必须澄清的事实

> **放弃本地保存的批次标识，不会撤销后端已经执行或仍在执行的旧批次。**
> 旧批次的真实结果必须到**批次记录**中核实。

### 处置

1. `[只读]` 查该用户近期批次：`GET /api/v1/oms/batch-operations?page=1`；
2. 找到旧批次，看它的 `status` 与逐笔结果；
3. 若旧批次仍有 `uncertain`，按 R3 处理；
4. 告知业务方：这是一次**新批次**，不是旧批次的撤销或重跑。

### 禁止动作

- ❌ 向业务方承诺"已经取消旧批次"
- ❌ 删除或修改旧批次记录来"清理"

---

## 附：一页速查

| 现象 | 第一步 | 禁止 |
|---|---|---|
| 批次卡 `running` | 查 `processed` 是否增长 | 改数据库状态 |
| 有 `failed` | 按错误码分类 | 重提 `retryable=false` |
| 有 `uncertain` | **人工核实**是否已生效 | 自动重试 / 改 outcome |
| 409 幂等冲突 | 查旧批次是否已执行 | 复用旧 key 提交新内容 |
| 422 不可重提 | 重新拉取逐笔结果 | 静默缩小集合 |
| 导出 409 | 等批次结束 | — |
| 导出 413 | 按 outcome 分批导出 | 调大上限 |
| 导出 403 | 查角色与双权限 | 放宽角色权限 |
| 访问 404 | 查 Workspace 归属 | 改 `workspace_id` |
| 缺 `operation_logs` | `to_regclass` 核实 → 升级 Owner | 手工建表 |
| 用户说"取消了旧批次" | 澄清并查批次记录 | 承诺已取消 |

---

## 本阶段边界声明

本 Runbook 为**只读调查与文档产物**：

- 未修改任何业务代码、配置、migration 或数据库；
- 未执行任何标记为 `[有副作用·仅记录]` 的命令；
- 未连接生产数据库，未执行 WooCommerce 生产写；
- 未合并 PR，未部署，未解冻 PR #79 / R7，未启动 1-C / M5 / M6。
