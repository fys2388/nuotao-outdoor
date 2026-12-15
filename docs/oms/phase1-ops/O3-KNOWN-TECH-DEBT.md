# O3 — OMS Phase 1 已知技术债清单

> 阶段：`NUOTAO-OMS-PHASE1-OPS-HANDOVER`（READ ONLY）
> 基线 commit：`237a276`（分支 `os-p13-l3`）
> 调查方式：只读读取源码、migration、测试与 Git 历史；未修改任何业务代码。
>
> **证据规则**：每条结论都标注来源。凡未能在当前环境核实的，标
> `NEEDS VERIFICATION` 并写明需要什么证据才能定性——不做推断式结论。

---

## 严重程度定义

| 级别 | 含义 |
|---|---|
| **HIGH** | 可能阻断核心业务动作，或已在真实路径上产生错误行为 |
| **MEDIUM** | 降低可维护性/可观测性，或阻塞质量门禁，但不直接阻断业务 |
| **LOW** | 体验或整洁度问题，影响有限 |

---

## TD-001 — `App.tsx` 的 `BrowserRouter.future` 类型错误

| 项 | 内容 |
|---|---|
| 文件 | `frontend/src/App.tsx`（第 8 行） |
| 严重程度 | **MEDIUM** |
| 状态 | 未修复（复核明确不授权顺手修改） |

**现象**

```
src/App.tsx(8,7): error TS2322: Type '... future: { v7_startTransition: boolean;
v7_relativeSplatPath: boolean; }' is not assignable to type
'IntrinsicAttributes & BrowserRouterProps'.
Property 'future' does not exist on type 'IntrinsicAttributes & BrowserRouterProps'.
```

**证据**

- `npm run typecheck` 输出如上，且 `git stash` 移除本次全部改动后**同样报这一条**，
  说明它早于 B3-D 存在。
- `react-router` 升级到 v7 后移除了 `BrowserRouter` 的 `future` prop。

**影响**

- `npm run typecheck` 无法完全通过，CI 若以 typecheck 为门禁会红。
- 运行时不受影响（多余 prop 被忽略），但类型检查的价值被削弱。

**建议方案**

独立评估：确认 `react-router` 版本，删除 `future` prop，或改用 v7 的等价写法。
需在单独分支、单独 commit 中处理，并跑一次全量 e2e 确认路由行为不变。

**是否需要 Owner 授权**：是（跨模块，且触及应用入口）。

---

## TD-002 — `operation_logs` 没有 migration，且 `app/` 不使用 `create_all`

| 项 | 内容 |
|---|---|
| 涉及文件 | `backend/app/models/operation_log.py`、`backend/app/models/__init__.py`、`backend/alembic/versions/`、`backend/app/main.py` |
| 严重程度 | **HIGH（代码层面确凿；生产实际表结构 NEEDS VERIFICATION）** |
| 状态 | 未修复 |

### 调查过程与证据

**1. 模型确实存在，但未在模型包中导出**

```
app/models/operation_log.py:13  class OperationLog(Base):
app/models/operation_log.py:16  __tablename__ = "operation_logs"
```

`app/models/__init__.py` 中检索 `operation_log` / `OperationLog` → **0 处命中**。

**2. 但模型被服务层间接导入，因此会注册进 `Base.metadata`**

```
app/services/operation_log_service.py:14  from app.models.operation_log import OperationLog as OperationLogModel
app/services/order_status_service.py:48   from app.models.operation_log import OperationLog
```

实测四种导入方式的 `Base.metadata.tables`：

| 导入方式 | 注册表数 | 含 `operation_logs` |
|---|---|---|
| `import app.models`（仅模型包） | 146 | **否** |
| `import app.services`（包本身，不含子模块） | 0 | 否 |
| `import app.services.order_status_service` | 147 | **是** |
| `import app.main`（真实启动入口） | 149 | **是** |

**结论 1**：`operation_logs` **会**被注册进 `Base.metadata`，因为真实启动路径
`app.main` 会连带导入 `order_status_service`。所以"模型没在 `__init__.py` 导出"
**不足以**说明模型缺失——这条报告本身是**误报**。

**3. 但 alembic 从未创建这张表**

`backend/alembic/versions/` 共 **95 个** migration 文件，
检索 `operation_logs` → **0 个文件命中**。

当前最新 migration 为 `0099_batch_operations.py`（head 之前依次为
`0098_order_status_history`、`0097_goods_receipt_inventory_movement`、
`0096_outbox_events`）。

**结论 2**：**没有任何 migration 创建 `operation_logs`**。

**4. 应用代码不使用 `create_all`，启动钩子也不建表**

- 在 `backend/app/**` 全量检索 `create_all` → **0 处命中**（除测试/临时脚本）。
- `app/main.py` 的 `lifespan`（第 53–78 行）只做三件事：
  创建 Redis 客户端、注册 M6 工具处理器、启动备份调度器——**不建表**。
- `app/scripts/init_db.py` 只做连接检查与创建默认管理员，并在输出里
  **提示用户手动执行** `alembic upgrade head`——**不建表**。

**结论 3**：仅按 `alembic upgrade head` 初始化的数据库**不会**有
`operation_logs` 表，但应用会向它写入。

**5. 实测：`alembic current` 报告已到 head，而该表依然存在**

在本地 PostgreSQL 测试库（`oms_test`）上执行只读检查：

```
$ alembic current
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
0099 (head)

$ # 表存在性（只读）
operation_logs:        ['oms_test_schema', 'public']
batch_operations:      ['oms_test_schema', 'public']
batch_operation_items: ['oms_test_schema', 'public']
order_status_history:  ['oms_test_schema', 'public']
alembic_version[public] = 0099
```

**这两件事同时成立**：
- alembic 已经到 head（`0099`）；
- `operation_logs` 在 `public` schema 中存在。

既然 95 个 migration 里没有任何一个创建它，那么这张表**只可能**来自
`Base.metadata.create_all()`（B3-A 的 PostgreSQL 验证脚本
`backend/scripts/verify_b3c_postgres.py` 与 `tests` 均使用 `create_all`）。

> **证据边界**：数据库本身无法追溯建表来源，因此"由 `create_all` 创建"
> 是**推断**而非直接观测。要得到直接观测，需要在一个**全新的、只执行
> `alembic upgrade head`** 的 PostgreSQL 库上查询
> `SELECT to_regclass('public.operation_logs')`——这属于"建库"操作，
> 超出本阶段"只读"授权，因此**未执行**，标记为
> `NEEDS VERIFICATION（需授权的新库实验）`。

**6. 附带发现：alembic 拒绝非 PostgreSQL 驱动**

```
ValueError: Alembic async migrations require a PostgreSQL URL using asyncpg.
Got driver 'sqlite+aiosqlite'. Refusing to fall back to a synchronous or
non-PostgreSQL driver.
```

这条来自 `alembic/env.py` 的显式拒绝。它的含义是：
**SQLite（测试与本地 e2e 用）从不执行 migration**，只能靠 `create_all` 建表。

这正是 TD-003 的具体机制：**测试环境与部署环境走两条完全不同的建表路径**，
所以"测试全绿"无法证明"部署可用"。

### 影响

`order_status_service` 在每次订单状态转换时写入 `OperationLog`。
若表不存在，写入会失败，进而**订单状态转换整体失败**——这属于核心业务动作。

旁证：B3-A 的 PostgreSQL 验证脚本使用 `Base.metadata.create_all()` 建库，
因此**测试证据掩盖了这个问题**；而在真实部署（alembic 建库）路径下它会暴露。

### 为什么 B3-A/B3-B/B3-C 的 PostgreSQL 验证没发现

验证脚本显式 `create_all`，走的是"模型驱动建表"路径，而不是 alembic 路径。
两者在建表集合上**不一致**——这本身就是 TD-003 的来源。

### 需要 Owner 决策的问题

生产/测试/Staging 环境里 `operation_logs` 表**实际是否存在**？

- 若环境用 `alembic upgrade head` 初始化 → **应不存在**（HIGH，需补 migration）
- 若环境曾用 `create_all` 初始化 → 存在，但仍应补 migration 以防新建环境缺失

**`NEEDS VERIFICATION`**：核实方式（**只读**，需相应环境访问权限）：

```sql
-- 只读检查：确认表是否存在及行数
SELECT to_regclass('public.operation_logs') AS table_exists;
SELECT count(*) FROM operation_logs;
```

以及确认该环境的初始化方式：

```bash
# 只读检查：查看已应用到的 migration
alembic current
alembic heads
```

### 建议方案（不在本阶段执行）

新增一个 migration（例如 `0100_operation_logs`），用
`op.create_table(...)` 建立 `operation_logs`，字段以
`app/models/operation_log.py` 的模型定义为准，并在
`app/models/__init__.py` 中导出该模块，使"模型包导出集合"与"migration 建表集合"
一致。同时补一条测试断言：**`Base.metadata` 的每张表都能在 alembic 的
建表集合中找到**（见 TD-003）。

**是否需要 Owner 授权**：**是**（新增 migration 属结构性变更）。

---

## TD-003 — 模型注册集合与 migration 建表集合存在漂移

| 项 | 内容 |
|---|---|
| 严重程度 | **HIGH**（TD-002 的根因，且会持续产生同类问题） |
| 状态 | 未修复 |

**证据**

- `import app.main` 后 `Base.metadata` 含 **149** 张表；
- alembic `versions/` 共 **95** 个 migration；
- 已确认至少 `operation_logs` 在模型集合中但**不在**任何 migration 中。

**影响**

任何"仅用 alembic 建库"的环境都会缺少这些表；而测试用 `create_all` 建库，
因此测试全绿也不代表部署可用。这是一种**结构性盲区**，不是单张表的问题。

**建议方案**

增加一个只读的一致性检查（可在 CI 中运行）：比较
`Base.metadata.tables` 与 alembic 全部 migration 中出现的表名，输出差集。
差异项必须逐条解释：是遗漏的 migration，还是有意不使用 alembic 管理的表。

**是否需要 Owner 授权**：是（新增检查脚本/CI 步骤）。

---

## TD-004 — 错误响应结构化后，前端曾把对象当字符串显示

| 项 | 内容 |
|---|---|
| 严重程度 | **MEDIUM**（B1 导出已修复；批次路径已修复） |
| 状态 | **已修复**（commit `237a276` 与 `fd87b33`） |

**现象**：后端返回 `{"detail": {"code", "message"}}`，前端 `String(detail)`
把对象转成字符串，用户看到 `[object Object]`。

**修复**：新增 `messageFromPayload()`，按 `detail.message` → `detail.code` →
字符串 detail 的顺序读取；B1 订单导出与批次导出**共用同一实现**，避免两套解析。

**残留风险**：其他页面若仍对 `detail` 直接做 `String()`，会有同样问题。
本次只审计了 OMS 两条导出路径。

**建议**：后续对所有 `catch` 中拼接 `err.message` 的位置做一次统一审计。

**是否需要 Owner 授权**：否（属常规缺陷修复，但需纳入后续排期）。

---

## TD-005 — 前端缺少单元测试运行器

| 项 | 内容 |
|---|---|
| 严重程度 | **MEDIUM** |
| 状态 | 未修复 |

**证据**：`frontend/package.json` 中只有 `typecheck`、`build`、`dev`、
`test:e2e:*`（Playwright）等脚本，**没有 `test` / vitest / jest**。

**影响**

- 纯逻辑（如 `batchRequestSignature()`、`resolveBatchKey()` 的分支）
  只能靠 e2e 覆盖，反馈慢、成本高；
- B3-D 的幂等 key 规则目前由 e2e 的三个用例保证，缺少更细粒度的快速回归。

**建议**：引入 vitest（与 Vite 同源，零额外构建配置），优先覆盖
`useBatchKey` 的纯函数与 `batchErrorCode` / `messageFromPayload`。

**是否需要 Owner 授权**：是（新增开发依赖）。

---

## TD-006 — 健康检查只覆盖存活，不覆盖依赖就绪

| 项 | 内容 |
|---|---|
| 严重程度 | **MEDIUM** |
| 状态 | 未修复 |

**证据**：`app/api/v1/endpoints/health.py:23` 只有
`@router.get("/healthz")`（liveness）。未发现区分"进程活着"与"依赖可用
（数据库 / Redis）"的 readiness 端点。

**影响**：容器编排无法据此判断实例是否可接流量；数据库不可用时实例仍显示健康。

**建议**：新增 readiness 检查（数据库 `SELECT 1`、Redis `PING`），
并与 `/healthz` 分离。

**是否需要 Owner 授权**：是（新增端点）。

---

## TD-007 — 可观测性仅有日志，缺少 OMS 关键指标

| 项 | 内容 |
|---|---|
| 严重程度 | **LOW–MEDIUM** |
| 状态 | 未修复 |

**证据**：项目使用结构化日志（`app/core/logging`，root handler 单例）。
未发现针对 OMS 的指标（如批量操作时长、uncertain 计数、导出失败率）。

**影响**：批量操作出现异常时，只能靠人工查 `batch_operations` 与日志，
无法用仪表盘发现趋势。

**建议**：先补最少的三个计数/直方图，再考虑接入 Prometheus。

**是否需要 Owner 授权**：是（新增埋点）。

---

## TD-008 — 部署与环境配置：生产运行时未核验

| 项 | 内容 |
|---|---|
| 严重程度 | **NEEDS VERIFICATION** |
| 状态 | 未知 |

**已知**：项目宣称 `dev` / `staging` / `prod` 三套环境，密钥走 Secrets。

**未知**：三套环境各自的
- 数据库初始化方式（alembic 还是 create_all）；
- 实际表结构是否与模型一致（直接决定 TD-002 的严重程度）；
- `OMS_READ_ENABLED` 等 OMS 开关在各环境的取值。

**核实方式（只读）**

```bash
# 各环境分别执行
alembic current
alembic heads
```

```sql
SELECT to_regclass('public.operation_logs');
SELECT to_regclass('public.batch_operations');
SELECT to_regclass('public.batch_operation_items');
```

**结论**：本阶段**无法**断定生产环境状态；只能给出核实方法。
需 Owner 授权后在有权限的环境执行。

---

## 汇总

| 编号 | 标题 | 严重程度 | 状态 | 需 Owner 授权 |
|---|---|---|---|---|
| TD-001 | `App.tsx` BrowserRouter.future 类型错误 | MEDIUM | 未修复 | 是 |
| TD-002 | `operation_logs` 无 migration + 无 `create_all` | **HIGH** | 未修复 | 是 |
| TD-003 | 模型集合与 migration 集合漂移 | **HIGH** | 未修复 | 是 |
| TD-004 | 结构化错误被显示为 `[object Object]` | MEDIUM | **已修复** | 否 |
| TD-005 | 前端缺单元测试运行器 | MEDIUM | 未修复 | 是 |
| TD-006 | 健康检查只有 liveness | MEDIUM | 未修复 | 是 |
| TD-007 | OMS 缺关键指标 | LOW–MEDIUM | 未修复 | 是 |
| TD-008 | 生产运行时未核验 | **NEEDS VERIFICATION** | 未知 | 是 |

**优先级建议**：先解 TD-002 / TD-003（同一根因，可能导致订单状态转换在生产失败），
再处理 TD-001（阻塞 typecheck 门禁），其余按迭代排期。

**本阶段边界**：以上全部**只做记录，不做修复**。
