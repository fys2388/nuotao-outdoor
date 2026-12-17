# NUOTAO-OMS-USERS-MIGRATION-PREFLIGHT-SCRIPT-REMEDIATION-R1

> 授权来源：ChatGPT 对 `NUOTAO-OMS-USERS-MIGRATION-STAGING-VALIDATION-PLAN-R1`
> （`993c3c0`）的裁定 —— **CONDITIONAL ACCEPTED**，
> 下一阶段 **PREFLIGHT-SCRIPT-REMEDIATION-R1 — AUTHORIZED**。

## 裁定汇总

| 复核事项 | 裁定 |
|---|---|
| 1. S-D 范围修正 | PASS |
| 2. `count(*)` 措辞 | PASS |
| 3. Deploy dry-run 不兼容 | P1 已知限制，当前不修改 workflow；未来自动迁移前必须修复 |
| 4. S-B/S-C 回滚依赖备份 | 原则接受，**要求恢复演练** |
| 5. 无 staging 凭据时交付脚本和方案 | 交付形式接受 |
| 6. Owner / CI 执行当前预检脚本 | **暂不授权** |

## 允许修改

- `backend/scripts/inspect_staging_users.py`
- `backend/tests/test_oms_users_migration.py`
- `docs/oms/phase1-ops/USERS-MIGRATION-STAGING-VALIDATION-PLAN.md`

## 不允许修改

- `backend/alembic/versions/0101_users_table.py`
- `.github/workflows/deploy.yml`
- `deploy-production.sh`

## 暂不授权

Owner / CI 使用当前版本执行正式 staging 预检；staging migration；production 操作；
merge；部署。修复完成并复核通过后，才授权执行只读预检并回传 `pre_0101.json`。

---

## 10 项修复要求与实施

| # | 要求 | 实施 |
|---|---|---|
| 1 | 移除 `DATABASE_URL` 通用 fallback，防止误连接其他环境 | `--database-url` 缺失时**只**读 `STAGING_DATABASE_URL`；两者都没有则退出码 2，绝不回退到 `DATABASE_URL` |
| 2 | 完整读取 Alembic revision，不能用 `LIMIT 1` | 读取 `alembic_version` **全部行**；多于一行视为异常并报告 |
| 3 | 比较 PostgreSQL 实际类型长度 | 列比较纳入 `character_maximum_length`；`varchar(50)` 与 `varchar(255)` 视为不同 |
| 4 | 报告缺失的非 MFA 核心列 | 新增 `missing_core_columns`：10 个非 MFA 列中缺失的（0101 不补，但会阻断应用） |
| 5 | 统一 `public` schema 与实际查询对象，检查 relation 类型 | 所有查询显式 `table_schema='public'`；用 `pg_class.relkind` 判定 `r`（表）/`v`（视图）/`m`（物化视图）等，非 `r` 即阻断 |
| 6 | 区分「缺失 `mfa_enabled` 且表中已有数据」 | 单独情形 **S-F**：`ADD COLUMN ... NOT NULL` 无默认值，在有数据的表上会失败 |
| 7 | 检查预存 ownership marker | 表已有标记但非本迁移写入（revision < 0101）→ 阻断；标记值不符 → 阻断 |
| 8 | 检查索引有效性和约束定义 | 索引增加 `pg_index.indisvalid` / `indisready` 判定；约束列出 `pg_get_constraintdef` |
| 9 | 同时报告所有异常，不允许单一分类掩盖其他问题 | `blocking` 是**列表**，`situation` 只是主要分类；所有问题并列输出 |
| 10 | 为阻断状态提供可靠的机器可识别结果 | `--json` 输出 `blocked: true/false`；进程退出码 **3 = 阻断**（0 正常，2 无法运行） |

### 退出码

| 码 | 含义 |
|---|---|
| 0 | 检查完成，**未发现阻断问题** |
| 2 | 无法运行（无 URL、连接失败） |
| 3 | 检查完成，**发现阻断问题**（`blocked: true`） |

CI / Owner 应以此退出码为准，而不是解析自然语言输出。

---

## 实测结果（12 个分支，本地 PostgreSQL）

| 场景 | 退出码 | situation | 阻断码 |
|---|---|---|---|
| 无 `users` 表 | 0 | S-A | — |
| `users` 完整 | 0 | S-B | — |
| 空表、全部 MFA 列缺失 | 0 | S-C | — |
| `mfa_secret` 为 `integer` | **3** | S-D | `mfa_column_mismatch` |
| MFA 索引是部分索引 | **3** | S-E | `mfa_index_mismatch` |
| 有数据且缺 `mfa_enabled` | **3** | S-F | `mfa_enabled_not_nullable_on_populated_table` |
| `users` 是视图 | **3** | S-X | `not_a_table` |
| `mfa_secret` 长度 200（非 64） | **3** | S-D | `mfa_column_mismatch`（含 length） |
| 非 MFA 列 `username` 长度 200 | 0 | S-B | —（仅 `other_column_problems`） |
| 缺核心列 `role` 等 | **3** | S-B | `missing_core_column` ×4 |
| `alembic_version` 两行 | **3** | S-B | `ambiguous_revision` |
| 有归属标记但 revision 仍是 0100 | **3** | S-B | `owner_marker_without_revision` |

## 测试

| 环境 | `test_oms_users_migration.py` |
|---|---|
| PostgreSQL | **29 passed**，0 skipped |
| SQLite | 13 passed，16 skipped（16 项 `@pg` 用例） |

新增/改写测试：

- `test_inspection_script_classifies_every_situation` —— 覆盖 S-A / S-B / S-C / S-D / S-E / S-F / S-X 七种情形与对应退出码
- `test_a_broken_non_mfa_column_is_only_a_warning` —— 非 MFA 列不符不阻断
- `test_column_length_is_compared_not_just_the_type_name` —— `varchar(200)` vs `varchar(64)` 会被识别
- `test_a_missing_core_column_blocks_even_though_0101_cannot_fix_it`
- `test_an_ambiguous_revision_is_reported` —— 不再被 `LIMIT 1` 掩盖
- `test_an_owner_marker_that_predates_0101_is_rejected`
- `test_exit_codes_are_machine_readable` —— 退出码 2，且确认 `DATABASE_URL` 不会被当作 fallback
- `test_inspection_script_reads_no_account_fields` —— 源码层面只读 `count(*)`

## 未修改（按裁定）

`0101_users_table.py`、`.github/workflows/deploy.yml`、`deploy-production.sh` —— 均未改动。

---

## 第二轮：P1 问题修复

ChatGPT 对 `ae2dcbf` 的裁定为 **CONDITIONAL ACCEPTED — 暂不授权执行预检**：
10 项中 9 项 PASS、1 项 FAIL，另列 3 个 P1 问题。

### P1-1：SQL 未全部限定 schema —— 已修复

`SELECT version_num FROM alembic_version` 与 `SELECT count(*) FROM users`
都受 `search_path` 影响。若连接环境的 `search_path` 前置了同名表的其他 schema，
预检会读错 revision 或统计错表。

修复：两处均改为显式 `public.`，并加了静态测试
`test_no_sql_reads_a_table_without_a_schema` 防止回退。

### P1-2：revision 缺失不能只是 warning —— 已修复

原先没有 `alembic_version` 时只输出 warning，于是「无法证明迁移基线」的库
也可能得到 `blocked=false`。现在四种情况全部阻断：

| 情况 | 阻断码 |
|---|---|
| 无 `alembic_version` 表 | `missing_revision_table` |
| 表存在但 0 行 | `no_revision` |
| 多于一行 | `ambiguous_revision` |
| 单行但不等于 `0100` | `unexpected_revision` |

`EXPECTED_REVISION = "0100"` 是常量：本轮 staging 验证的是 `0100 -> 0101`，
其他基线不是被验证的库。

### P1-3：文档命令与 JSON 输出不一致 —— 已修复

方案文档的命令补上 `--json`，并增加「用标准 JSON parser 验证文件可解析」
这一步，同时要求核对退出码与 `blocked` 是否一致。

### 新增测试

| 测试 | 断言 |
|---|---|
| `test_revision_must_be_present_and_be_the_expected_baseline` | 四种 revision 情形的阻断码；`0100` 保持 `blocked=false` |
| `test_search_path_cannot_redirect_the_inspection` | 构造 `shadow` schema（`alembic_version='0099'`、`users` 只有一列），以 `search_path=shadow,public` 连接，仍得到 `S-B` 且无阻断——若未限定 schema 会读到诱饵 |
| `test_no_sql_reads_a_table_without_a_schema` | 源码中不存在未限定 schema 的表访问 |

### 测试结果

| 环境 | `test_oms_users_migration.py` |
|---|---|
| PostgreSQL | **32 passed**，0 skipped |
| SQLite | 14 passed，18 skipped（18 项 `@pg` 用例） |

### 未修改（按裁定）

`0101_users_table.py`、`deploy.yml`、`deploy-production.sh`。
未连接 staging / production，未执行 migration，未 merge、未 deploy。
