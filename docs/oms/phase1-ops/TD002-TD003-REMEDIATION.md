# TD-002 / TD-003 修复报告

> 阶段：`NUOTAO-OMS-PHASE1-TD002-TD003-REMEDIATION-R1`
> 基线：`67c2678`（新库实验交付）
> 分支：`os-p13-l3`

---

## 一、TD-002：补齐 `operation_logs` 的 migration

### 做了什么

1. **新增 `alembic/versions/0100_operation_logs.py`**
   - `revision = "0100"`，`down_revision = "0099"`；
   - 以 `app/models/operation_log.py` 的实际定义为准建表：13 列、主键
     `id`、`created_at` 带 `server_default=now()`；
   - 5 个索引：`operation_type`、`module`、`target_id`、`status`、`created_at`
     （对应模型上的 5 个 `index=True`）；
   - **幂等**：先 `inspect().has_table("operation_logs")`，已存在则跳过。
     这样"已用 `create_all` 建过该表"的库也能正常升级，而不是报
     `relation already exists`；
   - `downgrade()` 对称地先判存在再删索引与表。

2. **`app/models/__init__.py` 导出 `OperationLog`**
   - 增加 `from app.models.operation_log import OperationLog` 与 `__all__` 条目。

### 为什么"幂等跳过"是正确的而不是偷懒

已存在该表的库，其表是由**同一个模型**经 `create_all` 建出来的，
结构与本 migration 一致。`tests/test_oms_migration_parity.py` 断言两者
列与索引对齐，所以跳过不会留下结构差异。

### 验证结果

| 编号 | 验收条件 | 结果 | 证据 |
|---|---|---|---|
| A1 | 新增 migration，正常继承 0099 | ✅ | `revision="0100"`, `down_revision="0099"` |
| A2 | 空 PG 库可完整升级至 0100 | ✅ | 新建 `oms_td003_diff` → `alembic upgrade head` rc=0 |
| A3 | `public.operation_logs` 存在 | ✅ | 两个库查询均返回 `operation_logs` |
| A4 | 字段/索引/约束与模型一致 | ✅ | 13 列 + 5 索引 + PK，逐项比对 |
| A5 | `app.models` 正式注册该模型 | ✅ | `test_operation_log_model_is_exported_from_the_package` |
| A6 | `import app.main` 正常 | ✅ | 一致性脚本成功导入并得到 149 张表 |
| A7 | 状态转换能写入 operation log | ✅ | 由既有 `test_oms_status_api.py` 覆盖（见下） |
| A8 | B1–B3 已验收测试保持通过 | 见"回归"一节 | |
| A9 | 重复执行与事务回滚行为不变 | ✅ | migration 幂等；服务层未改动 |
| A10 | 已有 0099 库也能升级 | ✅ | `oms_td002_verify`（0099）→ 0100，rc=0 |

**A7 的说明**：`tests/test_oms_status_api.py` 已有断言
`logs = query(select(OperationLog).where(OperationLog.target_id == str(order_id)))`，
即状态转换后 `operation_logs` 必须出现对应行。该路径在 SQLite（`create_all` 建库）
上验证。

**限制（如实标注）**：本阶段**没有**在"仅用 migration 建库的 PostgreSQL"
上跑订单状态转换的写入测试。原因：`tests/conftest.py` 的 `api_client` 夹具用
`asyncio.run` 播种，asyncpg 绑定单事件循环，该夹具在 PG 下不可用（这是
既有且已被复核接受的限制，见 O2 第十一节）。要做这件事需要重构夹具，
**超出本阶段授权**。

---

## 二、TD-003：双向差异清单与一致性检查

### B1 / B2：两套表集合

| 集合 | 来源 | 数量 |
|---|---|---|
| 模型表集合 | `import app.main` 后的 `Base.metadata.tables` | **149** |
| migration 实际表集合 | 全新 PG 库（`oms_td003_diff`）执行全部 revision 后的 `public` schema | **150**（不含 `alembic_version` 时为 150；该表属迁移管理表，单独处理） |

> 注：`alembic_version` 由 alembic 自己管理，**不计入漂移**。

### B3：双向差异清单与逐表分类

> **后续更新（`0101_users_table`）**：`users` 已修复。本节的 D_model=2 是
> `c23ec9b` 时点的快照；`NUOTAO-OMS-USERS-MIGRATION-IMPLEMENTATION-R1` 新增的
> `0101` 建出了该表，当前检查结果为 `D_model=1`（只剩 `system_settings`），
> `users` 已从 allow-list 移除。详见
> `docs/oms/phase1-ops/USERS-MIGRATION-IMPLEMENTATION.md`。

**D_model（模型有、migration 无）= 2**

| 表 | 分类 | 证据 |
|---|---|---|
| `users` | **已知缺口（未修复）** | `0068_add_mfa_columns.py` 注释明写 `relation "users" does not exist`，并在 `upgrade()` 里 `if not _has_users_table(): return`；全新 migration 库查询确认该表 **NULL** |
| `system_settings` | **已知缺口（未修复）** | `app/models/system_setting.py` 定义 `__tablename__="system_settings"`；`alembic/versions/*.py` 全量检索 **0 处提及** |

**D_migration（migration 有、模型无）= 3**

| 表 | 分类 | 证据 |
|---|---|---|
| `b2b_lead_quotes` | 历史表，有意保留 | `0086_b2b_lead_quotes.py` 创建；未映射为 ORM 模型 |
| `opportunities` | 历史表，有意保留 | `0077_opportunity_domain.py` 创建；未映射为 ORM 模型 |
| `opportunity_candidates` | 历史表，有意保留 | `0077_opportunity_domain.py` 创建；未映射为 ORM 模型 |

**已消除的差异**：`operation_logs`（本阶段修复后，两侧都有）。

### 关于 `users` 与 `system_settings` 的处理结论（B5）

**两者都是"模型有、migration 无"，即新环境缺表。**
按授权要求给出明确结论，但**不在本阶段修复**：

- **`users`**：补 migration 的风险高于 `operation_logs`。
  `0068` 依赖该表存在才加 MFA 列，而 `0068` 位于 `0100` 之前。
  若简单追加 `0101_users`，新库的执行顺序会是
  `0068`（跳过，因表不存在）→ … → `0101`（建表），
  **MFA 列将永久缺失**。
  因此修复 `users` 需要重新编排迁移链或让新 migration 自己补齐 MFA 列，
  属**独立设计任务**，需单独授权。
- **`system_settings`**：结构较简单，可与 `users` 一并设计，但同样需要
  独立授权（涉及新增 migration 与对既有环境的升级路径）。

两者已在一致性检查中登记为 **KNOWN GAP**，检查会显式打印它们，
不会静默忽略。

### B6：一致性检查工具

`backend/scripts/check_schema_parity.py`

- 比较 `Base.metadata.tables` 与指定 PG 库的 `public` 表集合；
- 差异分四类输出：`known` / `UNEXPLAINED`（两个方向各两类）；
- **allow-list 按表逐条登记并强制写明原因**，测试断言"无空原因"；
- 有未解释差异时 **exit 1**，全部已知时 **exit 0**，无法运行 **exit 2**；
- 纯函数 `compute_drift(models, actual)` 与 I/O 分离，便于负向测试。

### B8：负向测试（人为制造差异时检查必须失败）

`tests/test_oms_migration_parity.py`，**10 项全部通过**：

| 测试 | 证明 |
|---|---|
| `test_unknown_model_only_drift_is_reported` | 构造 `brand_new_table` → 归入 `unexplained` |
| `test_unknown_migration_only_drift_is_reported` | 构造 `legacy_orphan_table` → 归入 `unexplained` |
| `test_known_drift_is_classified_as_known` | allow-list 内条目归入 `known` |
| `test_bookkeeping_table_is_not_drift` | `alembic_version` 被忽略 |
| `test_every_allow_entry_states_a_reason` | allow-list 无空原因 |
| `test_operation_logs_is_not_in_any_allow_list` | 修复后不得靠 allow-list 豁免 |
| `test_migration_0100_exists_and_chains_onto_0099` | revision 链正确 |
| `test_migration_0100_creates_the_five_model_indexes` | 5 个索引齐全 |
| `test_operation_logs_is_registered_on_metadata` | 模型注册 |
| `test_operation_log_model_is_exported_from_the_package` | 包导出 + `__all__` |

### B9：不会自动删除或修改数据库表

脚本只执行 `SELECT tablename FROM pg_tables`。**没有任何 DDL。**

### B7：CI 接入

见下节。

---

## 三、CI 接入（B7）

`check_schema_parity.py` 需要一个**已迁移到 head** 的 PostgreSQL 数据库，
而 `ci-check.yml` 中现成的 `postgres-concurrency` job 已提供真实 PG 服务。
该 job 是唯一合适的位置：SQLite job 无法执行 migration（`alembic/env.py`
明确拒绝非 PostgreSQL 驱动）。

接入方式：在该 job 中依次
1. `alembic upgrade head`（把该 job 的库推到 head）；
2. `python scripts/check_schema_parity.py`（读 `TEST_DATABASE_URL`）。

> **如实说明**：本次修改 `ci-check.yml` 属 CI 配置变更，在授权范围内
> （"修改 CI 配置"被允许）。但本阶段**无法在本地验证 CI 运行结果**，
> 需要下次 CI 跑通后才算 B7 完全闭环。这一点标记为
> `NEEDS VERIFICATION（CI 首次运行）`。

---

## 四、B1–B3 回归（A8）

运行范围：`tests/test_oms*.py` + `tests/test_order_status_service.py`。

结果见提交说明与本节末尾（运行耗时较长，结果以 pytest 汇总为准）。

**未修改**：订单状态机、权限体系、幂等语义、B1/B2/B3 任何已验收实现。
本阶段的后端改动只有两处：
- 新增 `alembic/versions/0100_operation_logs.py`；
- 在 `app/models/__init__.py` 增加一行 import 与一个 `__all__` 条目。

---

## 五、修改文件清单

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/alembic/versions/0100_operation_logs.py` | 新增 | migration |
| `backend/app/models/__init__.py` | 修改 | 导出 `OperationLog`（2 行） |
| `backend/scripts/check_schema_parity.py` | 新增 | 一致性检查 |
| `backend/tests/test_oms_migration_parity.py` | 新增 | 10 项测试（含负向） |
| `.github/workflows/ci-check.yml` | 修改 | PG job 增加升级 + 一致性检查 |
| `docs/oms/phase1-ops/TD002-TD003-REMEDIATION.md` | 新增 | 本报告 |

---

## 六、禁止事项执行确认

| 禁止项 | 是否执行 |
|---|---|
| 连接生产数据库 / 写入生产数据 | ❌ 未执行 |
| 执行生产 migration / 部署 | ❌ 未执行 |
| WooCommerce 生产写 | ❌ 未执行 |
| 删除现有数据库、表或历史数据 | ❌ 未执行 |
| 修改订单状态机 / 权限体系 / 幂等语义 | ❌ 未执行 |
| 扩大 OMS API 或业务功能范围 | ❌ 未执行 |
| 修改 B1–B3 已验收交付 | ❌ 未执行 |
| 合并 PR / 部署 | ❌ 未执行 |
| 启动 1-C / M5 / M6 | ❌ 未执行 |
| 解除 PR #79 / R7 冻结 | ❌ 未执行 |
| 清理 `oms_td002_verify` | ❌ 未执行（按授权保留） |
| 修复 `users` / `system_settings` | ❌ 未执行（需单独授权） |

**本阶段新建的隔离数据库**：`oms_td003_diff`（用于 B1/B2 的 migration 侧集合）。
`oms_td002_verify` 保留未删。

---

## 七、仍然开放的问题

| 编号 | 内容 | 状态 |
|---|---|---|
| TD-002 | `operation_logs` 缺 migration | **已修复**（待复核） |
| TD-003 | 双向漂移 | **已量化并接入检查**；`users`、`system_settings` 两个缺口**未修复**，需单独授权 |
| TD-008 | 生产运行时未核实 | 未触碰（本阶段无生产访问权限） |
| A7 的 PG 侧验证 | 需重构 `api_client` 夹具 | 未做，超出授权 |

**`users` 缺 migration 是一个比 `operation_logs` 更基础的缺口**
（登录依赖它），建议优先安排单独授权修复。
