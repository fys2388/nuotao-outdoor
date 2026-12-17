# O2 — OMS 运维手册

> 阶段：`NUOTAO-OMS-PHASE1-OPS-HANDOVER`（READ ONLY）
> 基线 commit：`237a276`
> 事实来源：`backend/app/core/config.py`、`backend/app/main.py`、
> `backend/app/core/logging.py`、`backend/app/core/database.py`、
> `backend/app/api/v1/endpoints/health.py`、`backend/alembic/`、`backend/app/scripts/init_db.py`。
>
> **命令标记约定**（本阶段**只记录，不执行**任何有副作用命令）：
>
> | 标记 | 含义 |
> |---|---|
> | `[只读]` | 不改变任何状态，可在任何有权限的环境执行 |
> | `[本地测试]` | 只允许在本地开发环境执行 |
> | `[有副作用·仅记录]` | 会改变状态，本阶段**不执行**，仅作为运维预案记录 |

---

## 一、服务架构与依赖

```
浏览器 / 调用方
      │  HTTPS
      ▼
前端控制台 (Vite SPA, 默认 :3000，dev 代理到后端 :8000)
      │  /api/v1
      ▼
FastAPI 应用 (app.main:app, 默认 :8000)
      ├── PostgreSQL 16   (业务库，asyncpg 驱动)
      ├── Redis           (app.state.redis，lifespan 中创建)
      └── 备份调度器      (database_backup_service，每日定时)
```

**启动钩子实际做了什么**（`app/main.py::lifespan`，第 53–78 行）：

1. 创建 Redis 客户端 → `app.state.redis`
2. 注册 M6 工具处理器（`m6_tool_registry.register_m6_tool_handlers`）
3. 若 `BACKUP_SCHEDULER_ENABLED` 为真，启动备份调度器
4. **不建表、不跑 migration**

> 这一点很关键：**启动不会自动建表**。新建环境必须先执行 migration，见第四节。

**已被临时禁用的组件**：Worker 与 Scheduler 在进程内被禁用
（`main.py` 注释："Worker + Scheduler temporarily disabled in-process for API
stability. Run them separately via run_worker.py"）。

---

## 二、环境区分

配置项 `environment`（别名 `ENVIRONMENT` 或 `APP_ENV`），取值
`development | staging | production`，默认 `development`。

| 环境 | 典型取值 | 注意事项 |
|---|---|---|
| development | `development` | 可使用本地库、可执行 `[本地测试]` 命令 |
| staging | `staging` | 结构应与 production 一致，禁止指向生产库 |
| production | `production` | 仅允许 `[只读]`；`/docs` 在此环境关闭（`docs_url` 受 `is_production` 控制） |

**OMS 相关开关**（`app/core/config.py`）：

| 配置项 | 默认 | 说明 |
|---|---|---|
| `OMS_READ_ENABLED` | **`False`** | 关闭时统一订单视图返回"未启用"提示（503 分支） |
| `OMS_READ_MAX_OFFSET` | `10000` | 列表最大偏移 |
| `OMS_READ_MAX_LIMIT` | `200` | 列表最大页大小 |
| `OMS_EXPORT_MAX_ROWS` | `10000` | 订单 CSV 导出上限 |
| `OMS_EXPORT_BATCH_SIZE` | `500` | 批次导出每批行数 |

> 常见误判：新环境上线后"订单页空白"，多数是 `OMS_READ_ENABLED` 仍为 `False`。

**其他关键配置**：

| 配置项 | 默认 | 说明 |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://nuotao:…@localhost:5432/nuotao` | asyncpg 驱动 |
| `REDIS_URL` | `redis://localhost:6379/0` | |
| `JWT_SECRET_KEY` | **空字符串** | 生产为空时**故意 fail closed**（安全设计，勿改） |
| `LOG_LEVEL` | `INFO` | |
| `BACKUP_SCHEDULER_ENABLED` | `True` | |

---

## 三、启动 / 停止 / 健康检查

### 3.1 启动

```bash
# [本地测试] 开发环境启动后端
cd backend
PYTHONPATH=. uvicorn app.main:app --host 127.0.0.1 --port 8000

# [本地测试] 前端开发服务器（默认 3000，代理 /api/v1 → 127.0.0.1:8000）
cd frontend && npm run dev
```

生产启动方式与进程管理（systemd / 容器）**不在本仓库文档范围内**，
`NEEDS VERIFICATION`：需核对部署脚本。

### 3.2 停止

```bash
# [有副作用·仅记录] 停止监听 8000 的进程（仅示意，本阶段不执行）
# Linux:  kill -TERM <pid>
# Windows: Stop-Process -Id <pid>
```

停止前建议先确认没有长时间 `running` 的批次（见第六节）。

### 3.3 健康检查

```bash
# [只读] 存活检查（liveness）
curl -fsS http://<host>:8000/api/v1/healthz
```

**已知限制**：当前只有 liveness，**没有区分"依赖是否可用"的 readiness 端点**
（见 O3 / TD-006）。因此 `/healthz` 返回 200 **不代表**数据库或 Redis 可用。

依赖可用性需单独核实：

```bash
# [只读] 数据库连通性（只读事务）
psql "$DATABASE_URL_PSQL" -c "SELECT 1;"

# [只读] Redis 连通性
redis-cli -u "$REDIS_URL" PING
```

> 注意 `DATABASE_URL` 是 `postgresql+asyncpg://`（SQLAlchemy 方言前缀），
> `psql` 需要 `postgresql://` 形式，请自行转换或在运维脚本中维护独立变量。

---

## 四、数据库连接与迁移检查

### 4.1 连通性与当前版本

```bash
# [只读] 数据库连通
psql "$DATABASE_URL_PSQL" -c "SELECT version();"

# [只读] 当前已应用的 migration 与 head
cd backend
alembic current
alembic heads
```

**判断标准**：`alembic current` 应等于 `alembic heads`。
不相等说明有未应用的 migration，**不要**在未评估影响前执行升级。

### 4.2 应用 migration

```bash
# [有副作用·仅记录] 升级到最新（本阶段不执行；执行前必须备份并评估影响）
alembic upgrade head
```

### 4.3 ⚠ 已知风险：模型集合与 migration 集合不一致

`Base.metadata` 中约 149 张表，而 `alembic/versions/` 只有 95 个 migration，
且已确认至少 **`operation_logs` 存在于模型中但没有任何 migration 创建它**。

**运维含义**：仅用 `alembic upgrade head` 初始化的库，**可能缺少
`operation_logs` 等表**，而 `order_status_service` 会向它写入 → 订单状态转换失败。

**核实方法（只读）**：

```sql
-- [只读] 关键表是否存在
SELECT to_regclass('public.operation_logs')      AS operation_logs,
       to_regclass('public.batch_operations')    AS batch_operations,
       to_regclass('public.batch_operation_items') AS batch_operation_items,
       to_regclass('public.order_status_history') AS order_status_history,
       to_regclass('public.outbox_events')       AS outbox_events;
```

任一为 `NULL` 即表示缺表。详细分析与修复建议见 **O3 / TD-002、TD-003**。

### 4.4 初始化管理员

```bash
# [有副作用·仅记录] 仅在首次部署时执行；需要 INITIAL_ADMIN_PASSWORD
python -m app.scripts.init_db
```

该脚本只做：连接检查 → 若无 admin 则用 `INITIAL_ADMIN_PASSWORD` 创建 →
**提示**手动执行 `alembic upgrade head`（它自己不建表）。

---

## 五、Redis 依赖与异常排查

**用途**：`app.state.redis`（限流、缓存等）。`lifespan` 中创建，
`finally` 中 `aclose()`。

**症状**：应用启动失败或接口 500，日志出现 Redis 连接错误。

```bash
# [只读] 连通性
redis-cli -u "$REDIS_URL" PING          # 期望 PONG
redis-cli -u "$REDIS_URL" INFO server   # 版本与运行时长
redis-cli -u "$REDIS_URL" DBSIZE        # 当前库 key 数量
```

**处置顺序**：

1. 确认 `REDIS_URL` 指向正确实例（尤其 `development` 与 `production` 混用）；
2. 确认网络与认证；
3. 若 Redis 短暂不可用，观察应用是否自愈（客户端为 `Redis.from_url`，
   连接在首次使用时建立）。

---

## 六、OMS API 检查

### 6.1 统一订单视图

```bash
# [只读] 需要 operator 权限或 admin
curl -fsS -H "Authorization: Bearer $TOKEN" \
  "http://<host>:8000/api/v1/oms/orders?limit=5"
```

**常见响应含义**：

| 状态 | 含义 | 处置 |
|---|---|---|
| 200 | 正常 | — |
| 403 | 无 `operator` 角色或 Workspace 权限 | 见第九节 |
| 503 | `OMS_READ_ENABLED=false` | 确认该环境的开关 |

### 6.2 批量操作状态查询

```bash
# [只读] 批次列表（服务端分页 + 状态筛选）
curl -fsS -H "Authorization: Bearer $TOKEN" \
  "http://<host>:8000/api/v1/oms/batch-operations?status=running&page=1&page_size=20"

# [只读] 单个批次汇总（含 total/processed/succeeded/failed/uncertain/skipped/not_executed）
curl -fsS -H "Authorization: Bearer $TOKEN" \
  "http://<host>:8000/api/v1/oms/batch-operations/<operation_id>"

# [只读] 逐笔结果（按 outcome 筛选）
curl -fsS -H "Authorization: Bearer $TOKEN" \
  "http://<host>:8000/api/v1/oms/batch-operations/<operation_id>/items?outcome=uncertain&page=1&page_size=50"
```

**关键字段判读**：

- `processed = succeeded + failed + uncertain + skipped + not_executed`
  （数据库约束保证）；
- `not_executed = total - processed`，通常因批次中止而产生；
- `abort_reason` 非空说明批次中止，取值见 O1 第三节。

**直接查库（只读）**：

```sql
-- [只读] 最近 20 个批次
SELECT operation_id, batch_id, status, total, processed,
       succeeded, failed, uncertain, skipped, not_executed,
       abort_reason, created_at, completed_at
FROM batch_operations
ORDER BY created_at DESC
LIMIT 20;

-- [只读] 某批次的异常项
SELECT outcome, count(*)
FROM batch_operation_items
WHERE operation_id = '<operation_id>'
GROUP BY outcome;
```

---

## 七、批次失败与重提

### 7.1 判断能不能重提

| 逐笔 outcome | 是否可重提 | 依据 |
|---|---|---|
| `succeeded` | 否 | 已成功 |
| `failed` + `retryable=true` | **是** | 允许 |
| `failed` + `retryable=false` | 否 | 错误不可自动重试 |
| `uncertain` | **否** | 结果未知，必须先人工核实 |
| `skipped` | 否 | 批次内重复 |
| `not_executed` | 否 | 因批次中止未执行 |

**重要**：`uncertain` 与 `retryable` 标志无关，服务端**一律拒绝**。

### 7.2 执行重提

```bash
# [有副作用·仅记录] 重提失败项（本阶段不执行）
# new_batch_key 必填，服务端从不生成；每次重提必须是新的 key
curl -fsS -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"new_batch_key":"ops-retry-<uuid>","item_ids":["<item_id>"]}' \
  "http://<host>:8000/api/v1/oms/batch-operations/<operation_id>/retry-failed"
```

**错误码处置**：

| 错误码 | 含义 | 处置 |
|---|---|---|
| `NOTHING_TO_RETRY` | 没有可重提项 | 检查是否全为 `uncertain` |
| `ITEM_NOT_IN_OPERATION` | 子集含别的批次的记录 | 核对 `item_id` |
| `ITEM_NOT_RETRYABLE` | 子集含不可重提项 | **不要**自行缩小集合，重新确认 |
| `RETRY_REQUIRES_NEW_BATCH_KEY` | 缺 `new_batch_key` | 补上 |

### 7.3 前端（管理后台）路径

`/oms/batches` → 批次详情 → 勾选可重提项 → 「重提选中项」。
前端会自动生成新的 `new_batch_key`，并在成功后跳转到新批次。

**运维须知**：用户在后台"放弃旧批次并提交"时，**不会撤销**后端已经执行或仍在
执行的旧批次。旧批次必须到批次记录中核实——这条规则已写入前端提示。

---

## 八、CSV 导出故障排查

### 8.1 两种导出，别混

| 导出 | 端点 | 上限 | 权限 |
|---|---|---|---|
| 订单列表导出（B1） | `GET /api/v1/oms/orders/export` | `OMS_EXPORT_MAX_ROWS=10000` | `require_role("operator")` |
| 批次逐笔导出（B3-C） | `GET /api/v1/oms/batch-operations/{id}/items/export` | `MAX_EXPORT_ROWS=10000` | `batch.status` **且** `export` |

### 8.2 故障分类

| 现象 | 状态/错误码 | 原因 | 处置 |
|---|---|---|---|
| 批次导出被拒 | 409 `OPERATION_NOT_COMPLETED` | 批次仍 `running` | 等批次完成或中止 |
| 批次导出被拒 | 413 `EXPORT_LIMIT_EXCEEDED` | 超过 10000 行 | 缩小范围（按 outcome 筛选后分批导出） |
| 无权限 | 403 | 缺 `oms.order.export` 或 `oms.order.batch.status` | 见第九节 |
| 批次不存在 | 404 | operation_id 错误或跨 Workspace | 核对归属 |
| 订单导出被拒 | 400 | 超出订单导出上限 | 缩小时间范围 |
| 订单导出不可用 | 503 | 两个订单来源均不可用 | 检查 WooCommerce/B2B 数据源连通性 |
| 下载内容异常 | 200 但 `x-oms-partial: true` | 部分订单来源不可用，文件不完整 | 前端会提示；需补全后重导 |

### 8.3 验证导出内容

```bash
# [只读] 检查响应头（不落盘）
curl -fsS -D - -o /dev/null \
  -H "Authorization: Bearer $TOKEN" \
  "http://<host>:8000/api/v1/oms/batch-operations/<operation_id>/items/export"
```

期望头：`Content-Type: text/csv; charset=utf-8`、
`Content-Disposition: attachment; filename="batch-operation-<id>.csv"`、
`Cache-Control: no-store`、`X-Content-Type-Options: nosniff`。

### 8.4 公式注入防护（不要绕过）

导出层会对所有字符串单元格做公式注入防护：跳过 Unicode 可忽略前导字符后，
若第一个可见字符是 `= + - @`，则前置 `'`。

因此看到 `'=1`、`'\xa0=1+1` 这类值**是预期行为**，不是数据错误。
该防护**只作用于导出**，数据库原值不变。

---

## 九、权限不足与 Workspace 隔离

### 9.1 权限矩阵速查

| 操作 | 需要的权限 | 持有者 |
|---|---|---|
| 读订单状态/历史 | `oms.order.status.read` | `_OPERATOR_PERMISSIONS` 各角色 |
| 单笔状态变更 | `oms.order.status.update` | 同上 |
| 批量状态变更、批次查询 | `oms.order.batch.status` | 同上 |
| **导出到系统外** | `oms.order.export` | **仅 `admin` 与 `operator`** |

`operations` / `system` / `integration` 角色**不持有** `oms.order.export`，
这是 B3-C 复核后收紧的结果，有测试锁死。

### 9.2 Workspace 隔离

- 所有 OMS 查询按 `principal.workspace_id` 过滤；
- 跨 Workspace 访问表现为 **404**（而不是 403），避免泄露"该资源存在"；
- 若看到 404 但确定 ID 正确，先核实当前登录身份所属 Workspace。

```sql
-- [只读] 核实某批次归属
SELECT operation_id, workspace_id, batch_id, status
FROM batch_operations
WHERE operation_id = '<operation_id>';
```

### 9.3 排查顺序

1. 确认 token 有效（`GET /api/v1/auth/me`）`[只读]`；
2. 确认角色与权限（见 O1 第一节的角色→权限表）；
3. 确认 Workspace 归属（上面 SQL）；
4. 确认 `OMS_READ_ENABLED` 是否为 `True`。

---

## 十、日志定位与故障升级

### 10.1 日志事实

- 由 `app/core/logging.py::setup_logging()` 配置；
- **单一 `StreamHandler(sys.stdout)`**，级别取 `LOG_LEVEL`（默认 `INFO`）；
- **没有文件 handler** → 日志去向完全取决于进程管理方式
  （容器日志驱动 / systemd journal / 重定向）。
- 日志中带 `trace=` 前缀字段（如 `app.core.metrics | trace=-`），可用于串联请求。

```bash
# [只读] 从进程标准输出收集（按部署方式选择其一）
# 容器：  docker logs --since 1h <container>
# systemd：journalctl -u <service> --since "1 hour ago"
```

### 10.2 定位顺序

1. **时间**：先锁定故障时间窗，再按 `trace=` 聚合；
2. **模块**：OMS 相关日志多来自 `app.services.order_status_service`、
   `app.services.oms_service`、`app.services.operation_log_service`；
3. **数据**：用第六、七节的只读 SQL 交叉验证日志结论；
4. **审计**：`operation_logs` / `order_status_history` 提供"谁在何时改了什么"。

```sql
-- [只读] 某订单最近的状态变更审计
SELECT created_at, from_status, to_status, reason, actor_id, actor_type, source
FROM order_status_history
WHERE order_id = '<order_id>'
ORDER BY created_at DESC
LIMIT 20;
```

### 10.3 升级路径

| 级别 | 触发条件 | 动作 |
|---|---|---|
| L1 | 单个请求失败、可重试 | 按 O4 Runbook 处置 |
| L2 | 某批次大范围失败 / `uncertain` 增多 | 保留批次记录，通知业务负责人 |
| L3 | 表缺失、迁移不一致、数据源不可用 | 立即升级到 Owner，**不擅自修复** |
| L4 | 疑似数据泄露或权限越界 | 立即升级 Owner + 安全负责人 |

---

## 十一、测试环境的已知限制

记录这些限制，是为了让后来者不会把"测试通过"误读为"部署一定可用"。

1. **pytest 无法在 PostgreSQL 下使用 `api_client` 夹具**
   `tests/conftest.py` 的 `api_client` 用 `asyncio.run` 播种，
   asyncpg 绑定单事件循环，因此该夹具在 PG 下会失败。
   → PostgreSQL 证据一直由**独立脚本**提供
   （如 `backend/scripts/verify_b3c_postgres.py`），这已被复核接受，
   **不要求重构**。

2. **SQLite 无法验证某些事务语义**
   `order_status_service` 在 SAVEPOINT 内写转换，pysqlite 在 `RELEASE` 时即提交，
   因此"外层 rollback 丢弃转换"只能在 PostgreSQL 上验证。

3. **`create_all` 与 alembic 建表集合不一致**
   测试与 PG 验证脚本都用 `create_all`，而部署用 alembic，
   这正是 TD-002 / TD-003 未被测试暴露的原因。**见 O3**。

4. **前端没有单元测试运行器**
   前端只有 `typecheck` 与 Playwright e2e，纯逻辑靠 e2e 覆盖。**见 O3 / TD-005**。

---

## 十二、本阶段边界声明

本文档为**只读调查产物**：

- 未修改任何业务代码、配置、migration 或数据库；
- 未执行任何 `[有副作用·仅记录]` 命令；
- 未连接生产数据库，未执行 WooCommerce 生产写操作；
- 未合并 PR，未部署，未解冻 PR #79 / R7，未启动 1-C / M5 / M6。
