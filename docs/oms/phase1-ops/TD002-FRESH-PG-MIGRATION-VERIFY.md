# TD-002 新库 migration 实验报告

> 实验编号：`NUOTAO-OMS-TD002-FRESH-PG-MIGRATION-VERIFY`
> 授权：`ChatGPT`（LIMITED SCOPE，仅限本次隔离新库实验）
> 执行基线 commit：`5434c92`（OPS-HANDOVER 交付）
> 分支：`os-p13-l3`

---

## 一、结论（先看这里）

在**全新空库**上**只执行** `alembic upgrade head`（不跑 `create_all`、
不启动应用、不跑 `init_db.py`）后：

```
alembic_version: 0099
public.operation_logs: NULL          ← 不存在
RESULT: operation_logs ABSENT after migration-only init
```

**TD-002 由此获得直接观测证据**（不再是推断）：

> 仅靠现有 Alembic migration 初始化的 PostgreSQL 数据库，
> **没有 `operation_logs` 表**；而 `order_status_service` 会向它写入，
> 因此该环境下的**订单状态转换会失败**。

**注意**：本实验验证的是 **TD-002**（单表迁移完整性），**不是 TD-008**
（生产运行时核实）。TD-008 状态不变，仍为 `NEEDS VERIFICATION`。

---

## 二、实验数据库隔离证明

连接的是本机回环地址上的临时 PostgreSQL 实例：

```
target instance: 127.0.0.1:53078  new database: oms_td002_verify
server: PostgreSQL 16.2 on x86_64-pc-mingw64, compiled by gcc.exe ... 64-bit
server_addr: 127.0.0.1/32:53078
data_directory: C:/temp/dsh/b3a-pg
```

| 检查项 | 结果 | 说明 |
|---|---|---|
| 服务地址 | `127.0.0.1/32:53078` | **回环地址**，非外部主机 |
| 数据目录 | `C:/temp/dsh/b3a-pg` | 本地临时目录（`temp` 路径） |
| 端口 | `53078` | 与项目测试实例一致，非生产端口 |
| 是否生产库 | **否** | 无生产凭据参与，未连接任何外部主机 |

隔离性检查在**建库之前**执行；若不满足回环地址条件，脚本会直接中止
（`ISOLATION_UNCONFIRMED`）而不是另找主机。

---

## 三、初始数据库为空的证据

建库后、migration 前，立即查询：

```
tables_before_migration: 0
operation_logs_before: None
```

- `pg_tables` 中（排除 `pg_catalog` / `information_schema`）**表数为 0**；
- `to_regclass('public.operation_logs')` 返回 **`None`**。

**结论**：迁移前该库确实为空，不存在"沿用旧表"的可能。

---

## 四、实际执行的 Alembic 命令及输出

### 4.1 命令

```bash
cd backend
PYTHONPATH=. \
APP_ENV=test \
JWT_SECRET_KEY=test-secret-key-for-unit-tests-only-0123456789abcdef \
DATABASE_URL='postgresql+asyncpg://postgres:@127.0.0.1:53078/oms_td002_verify' \
python -m alembic upgrade head
```

**退出码：`0`**

### 4.2 输出（节选，完整日志 11986 字节）

```
INFO  [alembic.runtime.migration] Running upgrade  -> 0001, baseline: establish the migration mechanism
INFO  [alembic.runtime.migration] Running upgrade 0001 -> 0002, brain core schema: workspace, event_log, products, rule
INFO  [alembic.runtime.migration] Running upgrade 0002 -> 0003, order domain: orders, order_items and order rule seeds
INFO  [alembic.runtime.migration] Running upgrade 0003 -> 0004, product intelligence: sources, cost history, scores, an...
INFO  [alembic.runtime.migration] Running upgrade 0004 -> 0005, product intelligence completeness: landed cost model, c...
...
INFO  [alembic.runtime.migration] Running upgrade 0095 -> 0096, 0096: R2-A Transactional Outbox tables.
INFO  [alembic.runtime.migration] Running upgrade 0096 -> 0097, 0097: R2-B Goods Receipt + Inventory Movement.
INFO  [alembic.runtime.migration] Running upgrade 0097 -> 0098, 0098: OMS Lifecycle Phase 1-A — order status audit.
INFO  [alembic.runtime.migration] Running upgrade 0098 -> 0099, 0099: OMS Lifecycle Phase 1-B3 — batch operation records.
```

**全部 migration 成功执行，无失败、无中断。**

---

## 五、最终 revision

```
alembic_version: 0099
```

与 `alembic heads` 报告一致（`0099 (head)`）。

---

## 六、`operation_logs` 存在性查询（决定性）

```sql
SELECT version_num FROM alembic_version;
-- 0099

SELECT count(*) FROM pg_tables
 WHERE schemaname NOT IN ('pg_catalog','information_schema');
-- 150

SELECT to_regclass('public.operation_logs');
-- NULL

SELECT to_regclass('public.batch_operations');
-- batch_operations

SELECT to_regclass('public.batch_operation_items');
-- batch_operation_items

SELECT to_regclass('public.order_status_history');
-- order_status_history

SELECT to_regclass('public.outbox_events');
-- outbox_events
```

**对照结果**：

| 表 | 存在 | 有对应 migration |
|---|---|---|
| `batch_operations` | ✅ | `0099` |
| `batch_operation_items` | ✅ | `0099` |
| `order_status_history` | ✅ | `0098` |
| `outbox_events` | ✅ | `0096` |
| **`operation_logs`** | **❌ NULL** | **无** |

**这张表与同批次的四张表形成鲜明对比**：四张有 migration 的表全部建了出来，
唯独没有 migration 的 `operation_logs` 缺失。这排除了"migration 整体没跑起来"
或"查询写错了"这类替代解释。

---

## 七、对 TD-002 的结论与证据边界

### 7.1 结论

| 事项 | 认定 | 证据强度 |
|---|---|---|
| `operation_logs` 未在 `app.models` 单独导入时注册 | 已证实 | 实测（146 表，无该表） |
| 真实启动入口 `app.main` 能注册该模型 | 已证实 | 实测（149 表，含该表） |
| Alembic 95 个 migration 没有创建该表 | 已证实 | 全量检索 |
| 正常启动与 `init_db.py` 不负责建表 | 已证实 | 源码 |
| PostgreSQL 测试库存在该表 | 已证实 | 实测 |
| 测试库中的表由 `create_all` 创建 | **推断**（本次未推翻也未证实） | 无 migration + B3-A 脚本用 `create_all` |
| **全新库只跑 migration 后不存在该表** | **已证实（本次）** | **本实验直接观测** |

### 7.2 证据边界（仍然存在的未知）

1. **生产环境状态仍未核实**（TD-008）。
   本实验证明的是"只跑 migration 的新库会缺表"，
   但**不能**推出"生产一定缺表"——生产可能曾用 `create_all` 初始化过。
   要关闭 TD-008，需在有权限的生产环境执行只读查询：

   ```sql
   SELECT to_regclass('public.operation_logs');
   ```

2. **"测试库中的表由 `create_all` 创建"仍是推断**。
   本次实验没有（也不被允许）去追溯 `oms_test` 库中该表的创建来源。

3. **未验证"补上 migration 后应用是否能正常工作"**。
   本实验只验证"缺表"这一事实，没有、也不被允许写 migration 或验证修复效果。

### 7.3 一个附带观测：漂移是双向的

- 迁移后 `pg_tables` 共 **150** 张表；
- `import app.main` 后 `Base.metadata` 共 **149** 张表。

既然 `operation_logs` 在模型集合中却不在 migration 结果中，
那么必然还存在**至少一张只在 migration 中、不在模型中的表**
（否则 150 应等于 149 − 1 = 148）。

这个方向相反的不一致进一步支持 **TD-003**：
两套 schema 描述之间存在**双向**漂移，不只是"模型多了一张表"。

---

## 八、明确列出未执行的禁止事项

| 禁止项 | 是否执行 |
|---|---|
| 连接生产数据库 | ❌ 未执行 |
| 使用生产数据库凭据 | ❌ 未执行 |
| 运行 `create_all` | ❌ 未执行 |
| 运行应用启动流程 | ❌ 未执行 |
| 运行 `init_db.py` | ❌ 未执行 |
| 修改业务代码 | ❌ 未执行 |
| 修改配置 | ❌ 未执行 |
| 修改 Alembic migration | ❌ 未执行 |
| 修改现有数据库 | ❌ 未执行 |
| 修改测试数据库（`oms_test`） | ❌ 未执行 |
| 删除数据库或清理资源 | ❌ 未执行 |
| WooCommerce 生产写 | ❌ 未执行 |
| 合并 PR、部署 | ❌ 未执行 |
| 启动 1-C / M5 / M6 | ❌ 未执行 |
| 修改已验收关闭的历史交付文档 | ❌ 未执行 |

**本实验唯一的写入**是：创建了一个新数据库 `oms_td002_verify`（授权允许），
以及在本仓库新增本报告文件。

**关于新库的后续处置**：按授权"本次不授权删除数据库"，
`oms_td002_verify` **保留未删**，由 Owner 决定后续处置。

---

## 九、本实验对仓库的影响

```
新增：docs/oms/phase1-ops/TD002-FRESH-PG-MIGRATION-VERIFY.md（本文件）
未修改：任何业务代码、配置、migration、测试、历史交付文档
```

**未修改 `O3-KNOWN-TECH-DEBT.md`**——它是已验收交付（`5434c92`）的一部分，
本报告不改写它。是否把"直接证实"结论合并回 O3，由复核裁定。

---

## 十、下一步建议（不自动执行）

1. **TD-002 修复**：新增一个 migration（如 `0100_operation_logs`），
   以 `app/models/operation_log.py` 为准建表，并在
   `app/models/__init__.py` 导出该模型，使两套集合一致。
   这属结构性变更，**需要 Owner 授权**。

2. **TD-003 修复**：增加只读一致性检查（比较 `Base.metadata.tables`
   与全部 migration 中出现的表名），纳入 CI。同样**需要授权**。

3. **TD-008**：在生产/预发环境执行只读的 `to_regclass` 查询，
   取得真实证据后再决定修复优先级。

**本报告不构成上述任何工作的授权。**
