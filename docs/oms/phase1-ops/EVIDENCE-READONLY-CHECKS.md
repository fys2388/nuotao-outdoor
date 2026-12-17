# 只读检查证据（OPS-HANDOVER）

> 阶段：`NUOTAO-OMS-PHASE1-OPS-HANDOVER`（READ ONLY）
> 基线 commit：`237a276`
> 本文记录本阶段**实际执行过的只读命令与结果**，供复核逐条核对。
>
> 所有命令均为只读：不写数据库、不建表、不跑 migration、不改文件。
> 唯一写入的是本阶段新增的 Markdown 文档（见第五节）。

---

## 一、Git 基线

```bash
$ git rev-parse HEAD
237a276181ee466a4867547a6fc52e4e764fdd55

$ git status --short
（调查开始时为空）
```

**结论**：调查起点工作区干净。

---

## 二、TD-002 / TD-003 的只读证据

### 2.1 模型定义与引用关系

```bash
$ grep -n "__tablename__\|^class " backend/app/models/operation_log.py
13: class OperationLog(Base):
16: __tablename__ = "operation_logs"
```

```bash
$ grep -rn "operation_log import\|import operation_log" backend/app/
app/services/operation_log_service.py:14:  from app.models.operation_log import OperationLog as OperationLogModel
app/services/order_status_service.py:48:   from app.models.operation_log import OperationLog
```

```bash
$ grep -c "operation_log" backend/app/models/__init__.py
0
```

**结论**：模型存在，**未在模型包中导出**，但被两个 service 间接导入。

### 2.2 `Base.metadata` 在不同导入入口下的差异

每种入口在独立进程中执行（避免 import 缓存互相影响）：

| 导入方式 | 注册表数 | 含 `operation_logs` |
|---|---|---|
| `import app.models` | 146 | **否** |
| `import app.services` | 0 | 否 |
| `import app.services.order_status_service` | 147 | **是** |
| `import app.main`（真实启动入口） | 149 | **是** |

**结论**：真实启动路径会注册该模型。因此"模型包未导出"**不足以**说明模型缺失。

### 2.3 migration 中是否创建该表

```bash
$ grep -rl "operation_logs" backend/alembic/versions/ | wc -l
0

$ ls backend/alembic/versions/*.py | wc -l
95
```

**结论**：**95 个 migration 中，0 个创建 `operation_logs`**。

### 2.4 应用是否用 `create_all` 建表

```bash
$ grep -rn "create_all" backend/app/
（无匹配）
```

```bash
$ grep -n "lifespan\|create_all\|init_db" backend/app/main.py
53: async def lifespan(app: FastAPI) -> AsyncIterator[None]:
93:     lifespan=lifespan,
```

`lifespan` 内容（第 53–78 行）：创建 Redis 客户端 → 注册 M6 工具处理器 →
启动备份调度器 → `yield`。**不建表**。

`app/scripts/init_db.py`：连接检查 + 创建默认管理员，输出提示
"请运行: alembic upgrade head"。**不建表**。

**结论**：`app/` 中没有 `create_all`，启动与初始化脚本都不建表。

### 2.5 PostgreSQL 实测

```bash
$ DATABASE_URL='postgresql+asyncpg://postgres:@127.0.0.1:53078/oms_test' alembic current
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
0099 (head)
```

```sql
-- 只读：表存在性
operation_logs:        ['oms_test_schema', 'public']
batch_operations:      ['oms_test_schema', 'public']
batch_operation_items: ['oms_test_schema', 'public']
order_status_history:  ['oms_test_schema', 'public']
outbox_events:         ['oms_test_schema', 'public']
orders:                ['oms_test_schema', 'public']
b2b_orders:            ['oms_test_schema', 'public']
alembic_version[public] = 0099
alembic_version[oms_test_schema] = <none> (UndefinedTableError)
```

**同时成立**：alembic 已到 head（`0099`）**且** `operation_logs` 存在。

**推断**：既然没有 migration 创建它，这张表来自 `create_all`
（B3-A 的 PostgreSQL 验证脚本使用 `create_all`）。

**证据边界（诚实标注）**：数据库无法追溯建表来源，因此上句是**推断**。
要获得直接观测，需在**只读 `alembic upgrade head` 的全新库**上执行
`SELECT to_regclass('public.operation_logs')`——这需要建库权限，
**超出本阶段"只读"授权，未执行**，标记 `NEEDS VERIFICATION`。

### 2.6 附带发现：alembic 拒绝非 PostgreSQL 驱动

```bash
$ DATABASE_URL='sqlite+aiosqlite:///C:/temp/dsh/b3d-e2e.db' alembic current
ValueError: Alembic async migrations require a PostgreSQL URL using asyncpg.
Got driver 'sqlite+aiosqlite'. Refusing to fall back to a synchronous or
non-PostgreSQL driver.
```

**含义**：SQLite（测试与本地 e2e）**从不执行 migration**，只能 `create_all` 建表。
测试环境与部署环境因此走**两条不同的建表路径**——这是 TD-003 的具体机制。

---

## 三、权限模型只读检查

```bash
$ grep -n "PERM_OMS_" backend/app/core/principal.py
36: PERM_OMS_STATUS_READ: str = "oms.order.status.read"
37: PERM_OMS_STATUS_UPDATE: str = "oms.order.status.update"
38: PERM_OMS_BATCH_STATUS: str = "oms.order.batch.status"
39: PERM_OMS_RECOVER_FAILED: str = "oms.order.recover_failed"
40: PERM_OMS_MANUAL_OVERRIDE: str = "oms.order.manual_override"
45: PERM_OMS_EXPORT: str = "oms.order.export"
```

角色映射：

```
_OPERATOR_PERMISSIONS            = 常规权限（不含 EXPORT）
_OPERATOR_WITH_EXPORT            = _OPERATOR_PERMISSIONS | {PERM_OMS_EXPORT}
ROLE_PERMISSIONS:
  admin       → 全部
  operator    → _OPERATOR_WITH_EXPORT
  operations  → _OPERATOR_PERMISSIONS
  system      → _OPERATOR_PERMISSIONS
  integration → _OPERATOR_PERMISSIONS
```

**结论**：持有 `oms.order.export` 的角色**恰好是 `admin` 与 `operator`**。

该结论有测试锁死：
`backend/tests/test_oms_b3c_export.py::test_no_role_inherits_export_implicitly`
（全表扫描持有者集合）。

---

## 四、API 端点只读检查

`backend/app/api/v1/endpoints/oms.py`，`APIRouter(prefix="/oms")`，共 **12** 个端点：

| 方法 | 路径 | 处理函数 | 声明依赖 |
|---|---|---|---|
| GET | `/orders` | `list_unified_orders` | `OperatorUser` |
| POST | `/orders/batch/status` | `transition_order_status_batch` | `CurrentPrincipal` |
| POST | `/orders/{order_id}/status` | `transition_order_status` | `CurrentPrincipal` |
| GET | `/orders/{order_id}/status-history` | `get_order_status_history` | `CurrentPrincipal` |
| GET | `/orders/{order_id}/allowed-transitions` | `get_allowed_transitions` | `CurrentPrincipal` |
| GET | `/orders/{source_type}/{source_id}` | `get_unified_order` | `OperatorUser` |
| GET | `/orders/export` | `export_unified_orders` | `OperatorUser` |
| GET | `/batch-operations` | `list_batch_operations` | `CurrentPrincipal` |
| GET | `/batch-operations/{operation_id}` | `get_batch_operation` | `CurrentPrincipal` |
| GET | `/batch-operations/{operation_id}/items` | `list_batch_operation_items` | `CurrentPrincipal` |
| GET | `/batch-operations/{operation_id}/items/export` | `export_batch_operation_items` | `CurrentPrincipal`（**双权限**） |
| POST | `/batch-operations/{operation_id}/retry-failed` | `retry_failed_batch_operation` | `CurrentPrincipal` |

---

## 五、本阶段新增文件（唯一写入）

```
docs/oms/phase1-ops/O1-CAPABILITY-MATRIX.md
docs/oms/phase1-ops/O2-OPS-MANUAL.md
docs/oms/phase1-ops/O3-KNOWN-TECH-DEBT.md
docs/oms/phase1-ops/O4-INCIDENT-RUNBOOK.md
docs/oms/phase1-ops/NUOTAO-OMS-PHASE1-NEXT-STAGE-OPTIONS.md
docs/oms/phase1-ops/EVIDENCE-READONLY-CHECKS.md   （本文）
```

**全部为新增 Markdown**；未修改任何已验收关闭的历史交付文档。

---

## 六、零业务代码变更证明

```bash
$ git status --short
?? docs/oms/phase1-ops/
```

```bash
$ git diff --stat
（无输出：没有任何已跟踪文件被修改）
```

```bash
$ git diff --name-only -- backend/ frontend/
（无输出）
```

**结论**：
- `backend/` 与 `frontend/` **零变更**；
- 工作区唯一变化是新增文档目录；
- 未修改 migration、未修改配置、未修改测试。

---

## 七、边界声明

本阶段**未执行**：

- 任何业务代码 / 配置 / migration / 数据库结构变更；
- 任何 `alembic upgrade` 或 `create_all`；
- 任何对数据库的写操作；
- 任何生产环境连接或写入；
- 任何 WooCommerce 生产写；
- PR 合并、部署、PR #79 / R7 解冻、1-C / M5 / M6 启动；
- 任何标记为 `[有副作用·仅记录]` 的命令。

**本文档中的 `[有副作用·仅记录]` 命令均为运维预案，不是执行记录。**
