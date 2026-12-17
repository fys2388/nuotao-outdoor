# NUOTAO-OMS-USERS-MIGRATION-STAGING-VALIDATION-PLAN-R1

> 授权来源：ChatGPT 对 `NUOTAO-OMS-USERS-MIGRATION-SOURCE-REVIEW-R1`（commit `b9307ea`）
> 的裁定 —— **SOURCE REVIEW ACCEPTED / CLOSED**，并授权本阶段
> **方案编制与只读预检**。
>
> **当前不授权**：staging 实际执行 `upgrade head`、staging `downgrade` / 数据修改、
> production migration / 写入、merge / 部署 / 解除生产部署冻结。

- 已验收基线：实施 `68d93ff`（主提交 `1a2f4a5`）+ 源码复核修复 `b9307ea`
- 分支：`os-p13-l3`

---

## 0. 本阶段的实际边界（先如实说明）

ChatGPT 要求「只读确认 staging 当前 Alembic revision、PostgreSQL 版本和 `users`
表结构」。**当前环境不具备执行该只读预检的条件**：

| 条件 | 状态 | 证据 |
|---|---|---|
| staging 数据库直连凭据 | ❌ 无 | 仓库内无 staging `.env`；凭据在服务器 `/opt/nuotao/backend/.env`，由 CI secrets 注入 |
| GitHub Actions 触发权限 | ❌ 无 | `gh auth status` → `The token in keyring is invalid` |
| SSH 到 staging 主机 | ❌ 无 | `deploy.yml` 使用 `secrets.SERVER_HOST` / `secrets.SSH_PRIVATE_KEY`，本地无该密钥 |

因此本阶段交付的是**可执行方案 + 预检脚本**，而不是预检结果。
预检必须由具备 staging 访问权的一方（Owner 或 CI）执行。

**不宣称任何 staging 状态已被核实。**

---

## 1. 只读预检（供有权限者执行）

### 1.1 预检脚本

随本方案提交 `backend/scripts/inspect_staging_users.py`。它**只执行 SELECT**
与 `information_schema` / `pg_*` 目录查询，不含任何 DDL/DML。

采集项：

| 项 | 查询 |
|---|---|
| Alembic 当前 revision | `select version_num from alembic_version` |
| 全部已应用 revision | `select version_num from alembic_version`（单行，Alembic 单 head） |
| PostgreSQL 版本 | `select version()` |
| `users` 是否存在 | `select to_regclass('public.users')` |
| 列定义 | `information_schema.columns`：列名、类型、可空、默认值、序号 |
| 主键 | `pg_constraint where contype='p'` |
| 索引定义 | `pg_indexes.indexdef` |
| 表注释（归属标记） | `select obj_description('public.users'::regclass, 'pg_class')` |
| 行数 | `select count(*) from users`（**不读取也不输出任何账号字段**；这是对业务表的一次读取，不是「完全不接触业务数据」） |

脚本对缺失的 `users` 表、缺失的 `alembic_version` 均正常返回，不抛错。

### 1.1.1 脚本自身的验证

预检脚本的行为已纳入 `backend/tests/test_oms_users_migration.py`：

| 测试 | 断言 |
|---|---|
| `test_inspection_script_classifies_every_situation` | 在独立 PostgreSQL 数据库上构造 S-A / S-C / S-D / S-E / S-B 五种状态，逐一断言脚本给出的判定，并断言 S-D 报出 **MFA 列**差异、S-E 报出索引差异，以及「非 MFA 列不符仍是 S-B 但带 `other_column_problems`」 |
| `test_inspection_script_reads_no_account_fields` | 源码层面断言脚本只读 `count(*)`，不 select `username` / `email` / `hashed_password`，且不含任何 `insert` / `update` / `delete` / `drop` / `alter` |

运行结果：

| 环境 | `test_oms_users_migration.py` |
|---|---|
| PostgreSQL | 29 passed，0 skipped |
| SQLite | 13 passed，16 skipped（16 项 `@pg` 用例） |

### 1.2 判定：staging 属于哪种情况

| 情况 | 触发条件 | 0101 的行为 | 阻断 |
|---|---|---|---|
| **S-A** | 无 `users` 表 | 建 14 列 + 3 索引 + 归属标记 | 否 |
| **S-B** | `users` 完整 | 只补 `idx_users_mfa_enabled`，**不写**归属标记 | 否 |
| **S-C** | 缺 MFA 列，但 `mfa_enabled` 在（或表为空） | 逐列补缺 | 否 |
| **S-D** | **MFA 列**类型 / 长度 / 可空性不符 | **报错停止** | **是** |
| **S-E** | `idx_users_mfa_enabled` 定义不符（含部分索引、UNIQUE） | **报错停止** | **是** |
| **S-F** | 表**已有数据**且缺 `mfa_enabled` | `ADD COLUMN ... NOT NULL` 无默认值，PostgreSQL 在有数据的表上**直接失败** | **是** |
| **S-X** | 名为 `users` 的对象不是普通表（视图 / 外部表 / 分区表） | 0101 无法管理 | **是** |

除情形之外，以下情况也会**独立阻断**，且与情形并列报告：

| 阻断码 | 含义 |
|---|---|
| `ambiguous_revision` | `alembic_version` 多于一行（不再用 `LIMIT 1` 掩盖） |
| `not_a_table` | `users` 的 `relkind` 不是 `r` |
| `missing_core_column` | 缺 10 个非 MFA 核心列之一（0101 不创建，但应用需要） |
| `mfa_column_mismatch` | 4 个 MFA 列之一与模型不符 |
| `mfa_index_mismatch` | MFA 索引定义不符 |
| `mfa_enabled_not_nullable_on_populated_table` | 情形 S-F |
| `invalid_index` | 任一索引 `indisvalid` / `indisready` 为假 |
| `unexpected_owner_marker` | 表注释存在但不等于 `nuotao.migration_owner=0101` |
| `owner_marker_without_revision` | 注释是归属标记，但 Alembic 尚未到 `0101`，说明标记不是本迁移写的 |

**预检结论必须落到上表某一格且 `blocked=false`**，否则不进入执行阶段。

### 1.2.1 退出码（机器可识别）

| 码 | 含义 |
|---|---|
| `0` | 检查完成，无阻断 |
| `2` | 无法运行（无 URL、连接失败） |
| `3` | 检查完成，**存在阻断** |

调用方必须依据退出码或 JSON 的 `blocked` 字段分支，**不得解析自然语言输出**。

### 1.2.2 不会误连其他环境

`--database-url` 缺省时**只**读取 `STAGING_DATABASE_URL`。
**不使用 `DATABASE_URL` 作为 fallback**——否则一次疏忽就会把开发库或生产库当成
staging 来检查。两者都没有时直接返回退出码 2。

---

### 1.3 S-D 的判定范围与 0101 的管理范围必须一致

`0101` 在**已有表**上只协调 4 个 MFA 列和 MFA 索引，**不校验其余 10 列**。
因此预检脚本把列差异分成两组，避免让报告暗示 0101 会验证所有历史列：

| 组 | 内容 | 对判定的影响 |
|---|---|---|
| `column_problems` | 4 个 MFA 列的类型 / 可空性不符 | **决定 S-D**（0101 会因此拒绝） |
| `other_column_problems` | 其余 10 列的类型 / 可空性不符 | **不影响判定**，只作为 `WARNING` 输出 |

也就是说：`role` 是 `integer` 时，0101 照常执行，预检给出 S-B/S-C 加一条警告；
`mfa_secret` 是 `integer` 时，0101 会拒绝，预检给出 S-D。

这一边界由测试 `test_inspection_script_classifies_every_situation` 固化
（其中包含一个「非 MFA 列不符 → 仍是 S-B，但有 `other_column_problems`」的断言）。

---

## 2. 必须提前知道的一个坑：`deploy.yml` 的 dry-run 与本迁移不兼容

`.github/workflows/deploy.yml` 的 "Staging validation" 步骤会执行：

```
alembic upgrade head --sql > /tmp/nuotao_migration_dryrun.sql
```

它**只生成、不执行**，因此不会造成破坏。但它会**为 0101 生成 `CREATE TABLE users`**，
因为离线模式没有连接、无法 inspect，`0101` 按既有约定（与 `0068` / `0087` 一致）
无条件输出建表 DDL。

后果：

- **对 S-A（staging 无 `users`）**：生成的 SQL 正确。
- **对 S-B / S-C（staging 已有 `users`）**：生成的 SQL **是错的**，实际执行会
  `relation "users" already exists`。dry-run 本身仍会「成功」（只看生成是否报错），
  因此这个错误**不会被 CI 发现**。

**处置要求**：

1. staging 属 S-B / S-C 时，**不得**执行该 dry-run 生成的 SQL；
2. 实际执行必须走 `alembic upgrade head`（在线模式），由 0101 的逐列协调逻辑处理；
3. 本项应登记为 deploy workflow 的已知限制，需在后续单独修正
   （不在本阶段授权范围内）。

---

## 3. 迁移前检查清单（执行阶段前置条件）

| # | 检查 | 通过标准 |
|---|---|---|
| P1 | 预检结论已落表 | 属 S-A ~ S-E 之一，且已记录证据 |
| P2 | 若为 S-D / S-E | **停止**，先人工核对差异，不得执行 |
| P3 | staging 当前 revision | 必须 `<= 0100`；若已是 `0101` 则说明已执行过，需先查历史 |
| P4 | 备份已完成并校验 | 见 §4 |
| P5 | 应用实例状态 | 建议停写或确认无并发写；0101 建表/加列本身不锁业务表，但建表会短暂影响 |
| P6 | 执行者具备回滚决策权 | 见 §6 回滚限制 |

---

## 4. 备份与恢复

### 4.1 备份（执行前，必须）

```bash
# 结构 + 数据，仅 users 相关 + 全库结构
pg_dump --format=custom --no-owner --no-privileges \
        --file=/var/backups/nuotao/staging_pre_0101_$(date +%Y%m%d_%H%M%S).dump \
        "$STAGING_DATABASE_URL"

# 单独留存 users 的数据副本（便于定向恢复）
pg_dump --format=plain --data-only --table=public.users \
        "$STAGING_DATABASE_URL" > /var/backups/nuotao/users_pre_0101.sql
```

**校验**（不校验的备份等于没有备份）：

```bash
pg_restore --list <dumpfile> | head -50      # 能列出目录项
psql "$STAGING_DATABASE_URL" -c "select count(*) from users"   # 记录基线行数
```

### 4.2 恢复

```bash
# 仅在明确决定回滚时执行；0101 的 downgrade 不会自动做这件事
pg_restore --clean --if-exists --no-owner --dbname="$STAGING_DATABASE_URL" <dumpfile>
```

**恢复会覆盖期间产生的所有写入**，因此恢复前必须先冻结写入。

---

## 5. 执行步骤（本阶段不执行，仅定义顺序）

```bash
# 1. 冻结写入（按运维既有流程）
# 2. 备份 + 校验（§4.1）
# 3. 记录执行前状态（运行预检脚本，留存输出）
python backend/scripts/inspect_staging_users.py --json > pre_0101.json

# 4. 确认 revision <= 0100
alembic current

# 5. 执行迁移（在线模式，绝不用 --sql 的输出）
alembic upgrade head

# 6. 记录执行后状态
python backend/scripts/inspect_staging_users.py --json > post_0101.json

# 7. 应用冒烟：登录 + 管理员可读（见 §7）
# 8. 解冻写入
```

**禁止**：把 §2 的 dry-run SQL 拿去执行。

---

## 6. 失败停止条件与回滚限制

### 6.1 立即停止（不重试）

| 条件 | 处置 |
|---|---|
| `0101` 抛「column already exists with a different definition」 | 停止。**禁止**手工改列类型绕过 |
| `0101` 抛「index ... covers [...]」或「is a partial index」 | 停止。**禁止**直接 `DROP INDEX` 了事，先查来源 |
| 迁移中途数据库连接中断 | 停止。事务已回滚；重跑前重新预检 |
| 迁移后登录失败 | 停止并回滚应用版本，**不要**再跑 `downgrade` |

### 6.2 `downgrade` 的实际可用性（重要）

`0101.downgrade()` **默认失败**，这是设计而非缺陷：

| 情形 | 行为 |
|---|---|
| 表由 `0101` 创建（有归属标记）且 0 行 | 删除表，revision 回 `0100` |
| 表由 `0101` 创建但**有行** | **拒绝**，表与数据保留 |
| 表在 `0101` 之前就存在（S-B/S-C） | **拒绝**，即使为空 |
| 无法检查状态（离线） | **拒绝** |

因此：

- **S-A 且执行后未写入任何账号** → 可 `downgrade` 回到 `0100`。
- **S-A 且已创建管理员** → `downgrade` **不可用**，只能 `pg_restore`。
- **S-B / S-C** → `downgrade` 永远不可用，回滚只能靠备份恢复。

**执行前必须明确 staging 属于哪种情况，并据此写好回滚预案。**

---

## 7. 迁移后验收标准

| # | 验收项 | 通过标准 |
|---|---|---|
| V1 | revision | `alembic_version.version_num = '0101'` |
| V2 | 表存在 | `to_regclass('public.users')` 非空 |
| V3 | 列结构 | 14 列，名称/类型/可空性与 `User` 模型逐项一致 |
| V4 | MFA 索引 | `idx_users_mfa_enabled` 存在、覆盖 `(mfa_enabled)`、非 UNIQUE、非部分索引 |
| V5 | 其他索引 | `ix_users_username`、`ix_users_email` 为 UNIQUE；`users_pkey` 在 `id` |
| V6 | 数据完整 | 行数与迁移前基线**一致**（S-B/S-C）；S-A 为 0 或 `init_db` 后 1 |
| V7 | 归属标记 | S-A → 等于 `nuotao.migration_owner=0101`；S-B/S-C → **为 NULL**（不该被本迁移认领） |
| V8 | 应用冒烟 | 管理员可登录；`/api/v1` 健康检查通过 |
| V9 | 幂等 | 再次 `alembic upgrade head` 返回 0 且无变更 |

---

## 8. 证据留存要求

执行者必须提交：

1. `pre_0101.json` 与 `post_0101.json`（预检脚本 `--json` 输出，含 revision、PG 版本、列、索引、行数、归属标记）。
   **必须用标准 JSON parser 验证文件可解析**，而不是只检查文件已生成：

   ```bash
   python -c "import json,sys; json.load(open(sys.argv[1]))" pre_0101.json
   ```

   没有 `--json` 时输出是人读格式，重定向得到的不是 JSON——这正是必须显式传参的原因；
   同时确认退出码与 JSON 的 `blocked` 一致，不一致视为预检结果异常。
2. 备份文件路径、大小、`pg_restore --list` 前 50 行、迁移前后行数基线；
3. `alembic current` 与 `alembic upgrade head` 的完整终端输出（含退出码）；
4. 冒烟测试的命令与输出；
5. 执行时间窗口与执行人；
6. 若中途失败：失败点、回滚动作、最终 revision 与数据状态。

**没有以上证据，不得声称 staging 验证通过。**

---

## 9. 本阶段未做（逐项确认）

- ❌ 未连接 staging 数据库（无凭据）
- ❌ 未执行 staging `upgrade head`
- ❌ 未执行 staging `downgrade`
- ❌ 未连接 production、未执行 production migration
- ❌ 未修改 `system_settings`
- ❌ 未 merge、未部署、未解除 PR #79 / R7 冻结
- ❌ 未启动 1-C / M5 / M6

新增：`backend/scripts/inspect_staging_users.py`（只读）、本方案文档。

---

## 10. 请复核

1. 只读预检因无 staging 凭据而无法执行，方案改为「脚本 + 判定表 + 证据要求」，是否接受？
2. §2 的 deploy dry-run 不兼容问题是否需要在执行前先修 workflow？
3. §6.2 的回滚实际可用性（S-B/S-C 只能靠备份恢复）是否接受？
4. 判定表 S-A ~ S-E 是否覆盖完整？
5. 是否授权下一步：由 Owner / CI 执行只读预检并回传 `pre_0101.json`？
