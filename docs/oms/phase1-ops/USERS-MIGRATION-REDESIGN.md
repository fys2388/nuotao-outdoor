# NUOTAO-OMS-USERS-MIGRATION-REDESIGN — 设计报告

> 阶段：**只读调查 + 设计**。本阶段未新增/修改任何 migration，未修改 ORM 模型，
> 未连接生产数据库，未执行任何 DDL。所有数据库操作均为 `SELECT` / `information_schema` 查询。

- 基线 commit：`c23ec9b`
- 分支：`os-p13-l3`
- 授权来源：ChatGPT 对 `NUOTAO-OMS-PHASE1-TD002-TD003-REMEDIATION-R1` 的裁定，
  仅授权「设计和只读调查，不授权编码实施」。

---

## 1. 问题陈述

`users` 表存在于 ORM 模型，但**整个 Alembic 迁移链没有任何一个 revision 创建它**。
后果不是「表结构有点偏差」，而是：

- 用 `alembic upgrade head` 建出的新库，**完全没有 `users` 表**；
- 因此无法创建管理员、无法登录、权限体系整体不可用；
- `0068_add_mfa_columns` 因表不存在而静默跳过，即使后续补建表，MFA 列也会缺失。

---

## 2. 只读调查证据

### E1 — `users` ORM 模型（`backend/app/models/user.py`）

14 列（12 自有 + `TimestampMixin` 2 列）：

| 列 | 类型 | 可空 | 备注 |
|---|---|---|---|
| `id` | `Uuid` | NO | PK，Python 端 `default=uuid4`，**无 server_default** |
| `username` | `String(50)` | NO | `unique=True, index=True` |
| `email` | `String(255)` | YES | `unique=True, index=True` |
| `full_name` | `String(100)` | YES | |
| `hashed_password` | `String(255)` | NO | |
| `role` | `String(50)` | NO | Python 端 `default="viewer"` |
| `is_active` | `Boolean` | NO | Python 端 `default=True` |
| `last_login_at` | `DateTime(timezone=True)` | YES | |
| `mfa_enabled` | `Boolean` | NO | Python 端 `default=False`，**模型未声明 index** |
| `mfa_secret` | `String(64)` | YES | |
| `mfa_backup_codes` | `AI_JSON` | YES | `AI_JSON = JSON().with_variant(JSONB(), "postgresql")` |
| `mfa_enabled_at` | `DateTime(timezone=True)` | YES | |
| `created_at` | `DateTime(timezone=True)` | NO | `server_default=now()` |
| `updated_at` | `DateTime(timezone=True)` | NO | `server_default=now()`，`onupdate=now()` |

`Base` 是裸 `DeclarativeBase`（`app/core/database.py:30`），**没有 `naming_convention`**，
因此索引名由 SQLAlchemy 默认规则生成（`ix_users_<col>`）。

### E2 — 迁移链中 `users` 的唯一出现点

对 `backend/alembic/versions/*.py` 全量检索 `users`：**只命中 `0068_add_mfa_columns.py`**。
没有任何 revision 执行 `op.create_table("users", ...)`。

`0068` 的守卫（`0068_add_mfa_columns.py:38-46`）：

```python
def upgrade():
    if context.is_offline_mode():
        _add_mfa_columns()      # 离线模式无连接可 inspect，直接生成 DDL
        return
    if not _has_users_table():  # 在线模式：表不存在 → 静默 return
        return
    _add_mfa_columns()
```

同样的守卫模式也用于 `0087_b2b_pii_encryption.py`，是项目内既有约定。

### E3 — 数据库实证（`information_schema` / `pg_indexes`，只读）

| 库 | 建库方式 | `to_regclass('public.users')` | revision |
|---|---|---|---|
| `oms_td002_verify` | 仅 migration | **NULL（不存在）** | `0100` |
| `oms_td003_diff` | 仅 migration | **NULL（不存在）** | `0100` |
| `oms_test` | `create_all` | 存在，14 列 | `0099` |

`oms_test` 中 `users` 的实际索引（共 3 个）：

```
ix_users_email      CREATE UNIQUE INDEX ix_users_email    ON public.users (email)
ix_users_username   CREATE UNIQUE INDEX ix_users_username ON public.users (username)
users_pkey          CREATE UNIQUE INDEX users_pkey        ON public.users (id)
```

**注意：`oms_test` 没有 `idx_users_mfa_enabled`**，而 `0068` 会创建该索引。
这是「模型 / `create_all` / 迁移」三者的索引不一致，见 E7。

### E4 — 应用启动不执行 `create_all`

递归检索 `backend/app`、`backend/tests`、`backend/scripts` 中的 `create_all`：

- `app/` 下 **0 处**；
- 仅出现在 `tests/conftest.py`、`tests/test_concurrency_approval_postgres.py`、
  `tests/test_order_status_service.py`、`scripts/verify_b3{a,b,c}_postgres.py`、
  `scripts/verify_r36_postgres.py`。

结论：**新环境按标准流程部署后，`users` 表不会被任何环节创建。**

`0068` 的 docstring 写「`users` 表……由应用启动 `Base.metadata.create_all` 创建」，
**该描述与当前代码不符**（`app/` 中已无 `create_all`）。这条过时注释是问题长期
未被发现的原因之一。

### E5 — 没有任何外键或 relationship 指向 `users`

对 `app/models/*.py` 与 `alembic/versions/*.py` 检索 `ForeignKey("users.`、
`users.id`、`relationship("User"`、`back_populates="user"`：**全部 0 命中**。

推论：`users` 是孤立表，**在 head 位置新建它不会引发任何外键依赖失败**。
这也解释了为何现有空库升级能返回 rc=0——没有 FK 会暴露缺表。

### E6 — 验证脚本已自认「迁移链不能产生可用 schema」

`backend/scripts/verify_b3a_postgres.py:187-191` 原文注释：

```
# Some tables predate alembic and are created by Base.metadata, so the
# migration chain alone does not produce a usable schema. create_all
# with checkfirst skips everything alembic already built.
```

验证脚本用 `create_all` 绕过；**生产部署没有这个绕过**。

### E7 — 模型与迁移的 MFA 索引不一致

| 来源 | `idx_users_mfa_enabled` |
|---|---|
| `0068` 迁移 | **创建** |
| ORM 模型 | **未声明**（`mfa_enabled` 无 `index=True`） |
| `create_all` 产物（`oms_test`） | **不存在** |

另：`0068` 给 `mfa_enabled` 加了 `server_default=false`，而模型只有 Python 端
`default=False`。所以「跑过 0068 的旧库」与「`create_all` 库」在这一列上本就不同。

### E8 — 运行时实证：新库 `init_db` 直接失败

在 `oms_td003_diff`（revision `0100`、无 `users` 表）上执行
`python -m app.scripts.init_db`：

```
👤 检查默认管理员用户...
❌ 创建管理员失败: relation "users" does not exist
[SQL: SELECT ... FROM users WHERE users.role = $1::VARCHAR]
```

这是本设计最强的一条证据：**新库不是「少一张表」，而是「初始化流程当场报错中断」**。

### E9 — `system_settings` 同源问题（本阶段不修复）

`app/models/system_setting.py`：15 列，主键 `id` 为整型自增，含 `extra_config` JSON。
`alembic/versions/*.py` 中 **0 处提及**，同样属 KNOWN GAP。
按裁定：**保持 KNOWN GAP，不与 `users` 修复捆绑。**

---

## 3. 迁移依赖图

```
0001 … → 0067
              └→ 0068 (users 加 4 列 MFA + idx_users_mfa_enabled)   ← users 不存在时静默跳过
                    └→ 0069 → … → 0098 → 0099 → 0100 (head)
                                                        └→ [拟] 0101 users 建表
```

要点：

- `0068` 的 `down_revision = "0067"`，`0069` 的 `down_revision = "0068"`（已核对）。
- `0068` **没有**创建 `users` 表，只对它加列，且加了守卫。
- `0069` → `0100` 之间**没有任何** revision 触碰 `users`。
- 因此 `users` 的唯一缺失点就是「从未被创建」，与迁移顺序无关。

---

## 4. 方案对比与决策

| 方案 | 做法 | 结论 |
|---|---|---|
| A | 追加 `0101`，仅 `create_table` 建基础列 | ❌ 新库仍缺 MFA 列（`0068` 已跳过，不会重跑） |
| B | 改写 `0068` 的 `down_revision`，把它排到建表之后 | ❌ 改写已发布迁移，破坏既有库的 `alembic_version` 链，风险不可控 |
| C | 追加 `0101_users_table`，**建表自带 MFA 4 列 + 3 索引**，对已有表幂等 | ✅ **推荐** |
| D | 应用启动时 `create_all` 兜底 | ❌ 与「生产用 migration 管理 schema」原则冲突，且 `create_all` 不建 `idx_users_mfa_enabled` |

**决策：方案 C。**

理由：`0101` 自身就包含 MFA 列，所以「`0068` 在新库跳过 → MFA 永久缺失」这个
连锁问题被彻底切断；同时 `0068` 保持原样，既有库的迁移历史不被改写。

---

## 5. 新库方案（方案 C 的实施形态）

`0101_users_table.py`：

- `revision = "0101"`，`down_revision = "0100"`
- 以 **`create_all` 产物（`oms_test` 实测结构）为基准**，保证新库与测试基准一致
- 建 14 列 + `users_pkey` + `ix_users_username`(unique) + `ix_users_email`(unique)
  + `idx_users_mfa_enabled`
- `mfa_enabled` 是否带 `server_default=false`：**建议不带**，与 `oms_test` 对齐；
  该列在旧库（跑过 `0068`）上带 `server_default`，属既有差异，在报告中登记而非本阶段消除

DDL 草案（示意，本阶段未落盘）：

```python
op.create_table(
    "users",
    sa.Column("id", sa.Uuid(), nullable=False),
    sa.Column("username", sa.String(50), nullable=False),
    sa.Column("email", sa.String(255), nullable=True),
    sa.Column("full_name", sa.String(100), nullable=True),
    sa.Column("hashed_password", sa.String(255), nullable=False),
    sa.Column("role", sa.String(50), nullable=False),
    sa.Column("is_active", sa.Boolean(), nullable=False),
    sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("mfa_enabled", sa.Boolean(), nullable=False),
    sa.Column("mfa_secret", sa.String(64), nullable=True),
    sa.Column("mfa_backup_codes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column("mfa_enabled_at", sa.DateTime(timezone=True), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.PrimaryKeyConstraint("id"),
)
op.create_index("ix_users_username", "users", ["username"], unique=True)
op.create_index("ix_users_email", "users", ["email"], unique=True)
op.create_index("idx_users_mfa_enabled", "users", ["mfa_enabled"])
```

新库升级后的完整序列：

```
0001 → … → 0067 → 0068(跳过) → 0069 → … → 0100 → 0101(建 users 含 MFA 列)
```

结果：`users` 14 列 + 3 索引，`init_db` 可正常创建管理员。E8 的失败被消除。

---

## 6. 旧库方案（向前兼容）

| 场景 | 库现状 | `0101` 行为 | 结果 |
|---|---|---|---|
| S1 | 全新库，`alembic upgrade head` | 建表 | ✅ 完整 |
| S2 | `create_all` 建过 `users`（如 `oms_test`），revision ≤ 0100 | 检测表已存在 → 跳过 | ✅ 不改动数据 |
| S3 | 有 `users`，`0068` 已执行（含 MFA 列） | 跳过 | ✅ 保持 |
| S4 | 有 `users`，`0068` 未执行（revision < 0068） | 先由 `0068` 加列，再 `0101` 跳过 | ✅ 保持 |
| S5 | 有 `users` 但缺部分 MFA 列（手工/异常态） | **检测列缺失并补齐**（而非整体跳过） | ✅ 修复 |
| S6 | `0101` 执行中途失败 | 重跑时按列存在性逐列补齐 | ✅ 幂等 |

**S5 是 S2 的加强版**：不能只判断「表是否存在」就跳过，必须逐列检查
`mfa_enabled / mfa_secret / mfa_backup_codes / mfa_enabled_at` 是否存在，
缺则补。这样才真正满足「已存在 `users` 但缺少部分 MFA 字段的数据库」这一场景。

---

## 7. MFA 字段补齐方案

```
if not has_table('users'):
    create_table(... 含 4 个 MFA 列 ...)
    create_index(ix_users_username, unique)
    create_index(ix_users_email, unique)
    create_index(idx_users_mfa_enabled)
else:
    for col in MFA_COLUMNS:
        if col not in existing_columns('users'):
            add_column(col)
    if 'idx_users_mfa_enabled' not in existing_indexes('users'):
        create_index(idx_users_mfa_enabled)
```

关键：**索引也纳入幂等判断**，因为 `create_all` 库缺 `idx_users_mfa_enabled`（E7）。

---

## 8. 幂等方案

- 在线模式：`sa.inspect(bind)` 取 `get_table_names()` / `get_columns()` / `get_indexes()`，
  全部判断后再决定建表 / 补列 / 建索引；
- 离线模式（`alembic upgrade head --sql`）：沿用 `0068`/`0087` 的既有约定——
  直接生成 DDL，不做 inspect（离线无连接）。**这一点需在设计复核时确认：
  离线 SQL 无法幂等，属已知限制，与既有迁移一致。**
- 重复执行：`alembic` 本身通过 `alembic_version` 保证不重复跑；
  幂等守卫是为了覆盖「`create_all` 已建表但 revision 落后」与「手工补列」两类现实场景。

---

## 9. 回滚方案与数据安全边界

`downgrade()` 的行为需要**显式分档**，不能一律 `DROP TABLE`：

| 判定 | 动作 | 理由 |
|---|---|---|
| 表由 `0101` 创建，且 `rows == 0` | `DROP TABLE users` | 无数据损失 |
| 表由 `0101` 创建，但 `rows > 0` | **拒绝回滚并报错** | 有账号数据，`DROP` 即不可恢复 |
| 表在 `0101` 之前就存在（S2/S3/S4） | 只撤销本迁移新建的列/索引，**不删表** | 该表不属于本迁移 |

**数据安全边界（必须写入交付）**：`users` 承载账号与认证凭据，
`downgrade` 默认必须**失败**而不是静默删除。生产环境的回滚需要 DBA 介入 +
备份校验，不接受自动 `DROP`。

---

## 10. 测试矩阵

| # | 场景 | 断言 |
|---|---|---|
| T1 | 全新 PG 库 → `alembic upgrade head` | `to_regclass('users')` 非空；14 列；索引 4 个（`users_pkey` + 2 个 unique + `idx_users_mfa_enabled`） |
| T2 | T1 之后跑 `init_db` | 能创建管理员，退出码 0（回归 E8） |
| T3 | T1 之后逐列比对模型 | 列名/类型/可空性与 `User` 模型一致 |
| T4 | `create_all` 库（S2）→ 升级到 0101 | 表与数据不变；不报错 |
| T5 | 有 `users` 且 `0068` 已执行（S3）→ 升级 | MFA 列不重复添加；索引不重复创建 |
| T6 | 构造缺 `mfa_secret` 的库（S5）→ 升级 | 该列被补齐，其余列不变 |
| T7 | 同一库连跑两次 `upgrade head` | 第二次 rc=0，无变更 |
| T8 | `downgrade` 空表 | 表被删除 |
| T9 | `downgrade` 有数据 | 抛错，表与数据保留 |
| T10 | `alembic upgrade head --sql` 离线 | 生成 DDL 不报错 |
| T11 | `scripts/check_schema_parity.py` | `users` 从 KNOWN GAP 消失 |
| T12 | 现有 OMS 回归（`tests/test_oms*.py` 等） | 0 failed |

---

## 11. 风险清单（身份认证与权限）

| # | 风险 | 等级 | 缓解 |
|---|---|---|---|
| R1 | 新建表 `id` 无 `server_default`，若某处 INSERT 不带 `id` 会失败 | 中 | 保持与模型一致；`uuid4` 由 ORM 生成，已覆盖所有写入路径 |
| R2 | 旧库（跑过 `0068`）与新库 `mfa_enabled.server_default` 不同 | 低 | 已登记为既有差异；如需统一，属后续独立任务 |
| R3 | `idx_users_mfa_enabled` 在模型层缺失，`create_all` 不建 | 中 | `0101` 显式创建；**模型补 `index=True` 需后续授权**（本阶段禁止改模型） |
| R4 | `0101` 若误判「表已存在」整体跳过，会漏补 MFA 列 | 高 | 强制逐列检查（第 7 节），不得只判表存在 |
| R5 | `downgrade` 误删生产账号表 | **高** | 第 9 节分档：有数据即拒绝回滚 |
| R6 | 迁移在生产执行前未验证 | 高 | 需先 staging 验证；本阶段不连生产 |
| R7 | `system_settings` 仍缺表，可能触发同类初始化失败 | 中 | 保持 KNOWN GAP，登记待独立修复 |
| R8 | `0068` docstring 描述过时，误导后续维护者 | 低 | 建议修正注释（属文档改动，需授权） |

---

## 12. 本阶段未做、需后续授权的事项

> **后续状态**：本节列举的四项已由 `NUOTAO-OMS-USERS-MIGRATION-IMPLEMENTATION-R1`
> 实施（`0101` 迁移、模型索引声明、`0068` docstring 文字修正、PG 测试），
> 第 5 项（生产/staging 执行）仍未做。实施证据见
> `docs/oms/phase1-ops/USERS-MIGRATION-IMPLEMENTATION.md`。

1. 新增 `0101_users_table` migration（本阶段只给设计）；
2. 修改 `User` 模型为 `mfa_enabled` 补 `index=True`（本阶段禁止改 ORM 模型）；
3. 修正 `0068` 的过时 docstring；
4. `system_settings` 建表（按裁定不与 `users` 捆绑）；
5. 任何生产/staging 执行。

---

## 13. 可复现的验证命令（只读）

```powershell
# 证据 E3 / E8
python C:\temp\dsh\probe_users.py

# 在仅 migration 的库上复现 E8（预期报 relation "users" does not exist）
cd backend
$env:PYTHONPATH='.'; $env:APP_ENV='test'
$env:JWT_SECRET_KEY='<test-secret-key>'
$env:DATABASE_URL='postgresql+asyncpg://postgres:@127.0.0.1:53078/oms_td003_diff'
python -m app.scripts.init_db
```
