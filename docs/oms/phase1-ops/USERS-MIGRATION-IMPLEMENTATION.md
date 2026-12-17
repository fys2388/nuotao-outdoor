# NUOTAO-OMS-USERS-MIGRATION-IMPLEMENTATION-R1 — 实施报告

> 授权来源：ChatGPT 对 `NUOTAO-OMS-USERS-MIGRATION-REDESIGN`（commit `4197bf9`）的裁定
> —— **DESIGN ACCEPTED / IMPLEMENTATION AUTHORIZED**。
> 基线 commit：`4197bf9`，分支 `os-p13-l3`。

---

## 1. 改了什么

| 文件 | 类型 | 说明 |
|---|---|---|
| `backend/alembic/versions/0101_users_table.py` | 新增 | 建 `users` 表（14 列 + 3 索引），逐列/逐索引幂等，含归属标记 |
| `backend/app/models/user.py` | 修改 | 新增 `__table_args__`，把 MFA 索引显式命名为 `idx_users_mfa_enabled` |
| `backend/alembic/versions/0068_add_mfa_columns.py` | 修改 | **仅 docstring 文字**：删掉"由应用启动 `create_all` 建表"的过时说法 |
| `backend/scripts/check_schema_parity.py` | 修改 | 从 `MODEL_ONLY_ALLOWED` 移除 `users` |
| `backend/tests/test_oms_users_migration.py` | 新增 | 15 项测试（9 项无需数据库，6 项 PG 实证） |
| `docs/oms/phase1-ops/USERS-MIGRATION-IMPLEMENTATION.md` | 新增 | 本文件 |

未改动：`0068` 的 `upgrade()` / `downgrade()` 逻辑、`down_revision`、任何字段定义；
`system_settings`；认证 / 登录 / 密码 / MFA 业务语义；角色权限；B1–B3 已验收交付；状态机与幂等语义。

### 1.1 关于 `0068` 的格式化

对 `0068` 的**有意修改只有 docstring 文字**。但仓库自己的 pre-commit 会跑
`ruff --fix` 与 `ruff format`，它顺带把该文件里的单引号规范成双引号，并把
`from alembic import op` / `from alembic import context` 两行合并为
`from alembic import context, op`。

已用 AST 对比证明这属于纯格式变化：

```
imports identical : True
  old: [('alembic','context',None), ('alembic','op',None),
        ('sqlalchemy.dialects','postgresql',None), (None,'sqlalchemy','sa')]
  new: [('alembic','context',None), ('alembic','op',None),
        ('sqlalchemy.dialects','postgresql',None), (None,'sqlalchemy','sa')]
body identical    : True
```

即：导入集合完全相同，模块 docstring 之外的**可执行体 AST 逐节点相同**——
`revision`、`down_revision`、守卫分支、`op.add_column` / `op.create_index`
的参数值全部未变。测试 `test_0068_execution_logic_and_chain_are_untouched`
把这一点固化下来（断言不依赖引号风格）。

---

## 2. 迁移行为

### 2.1 在线模式（有连接，逐项判断）

```
表不存在
  → 建 14 列 + ix_users_username(unique) + ix_users_email(unique) + idx_users_mfa_enabled
  → COMMENT ON TABLE users IS 'nuotao.migration_owner=0101'

表已存在
  → 逐个检查 4 个 MFA 列
      缺 → ADD COLUMN
      有 → 校验 type 与 nullable，不一致则报错
  → 检查 idx_users_mfa_enabled
      缺 → CREATE INDEX
      有 → 校验列集合与 UNIQUE 属性，不一致则报错
```

**不使用 `has_table()` 后整体 return**（裁定 R4）。已存在表只协调本迁移拥有的
4 个 MFA 列与 1 个索引；其余 10 列归创建方所有，本迁移无权改写。

### 2.2 离线模式（`--sql`）

无连接，无法 inspect。沿用 `0068` / `0087` 的既有约定，无条件输出建表 DDL。
**离线路径不是幂等的，也不得被描述为幂等。**

### 2.3 `downgrade()`

**默认失败。** 仅在以下条件同时成立时才删除：

1. 表存在；
2. 表注释等于 `nuotao.migration_owner=0101`（可靠、持久的创建归属证据）；
3. `count(*) = 0`。

任一不满足 → `RuntimeError`，表与数据保持不动。
- 原本就存在的表（`create_all`、手工建、0068 时代）没有该注释 → **即使为空也拒绝**。
- 行数为 0 **不是**归属证据；`alembic_version` 为 `0101` **也不是**。
- 离线模式 `downgrade --sql` 直接拒绝，因为无法检查状态。

---

## 3. 验收对照（T1–T14）

| 编号 | 要求 | 结果 | 证据 |
|---|---|---|---|
| T1 | 全新 PG 得到完整 `users`、14 列、正确索引 | ✅ | `oms_users_t1`：14 列全 ok；4 索引含 `idx_users_mfa_enabled` |
| T2 | `init_db` 成功创建默认管理员 | ✅ | `admin` / `admin@nuotao.com` / role=admin，bcrypt 60 字符，无重复 |
| T3 | ORM 与数据库逐列一致 | ✅ | 列名/类型/可空性逐项比对全 `[ok]`；`test_oms_users_migration.py` 断言 |
| T4 | 原有 `create_all` 数据完整保留 | ✅ | `oms_users_t4`：升级后 `legacy` 行仍在，仅补上 MFA 索引 |
| T5 | 已执行 `0068` 的库不重复加列 | ✅ | `oms_users_t5`：0067→0068 加列→0101，仍 14 列（未变 18），补索引 |
| T6 | 部分缺 MFA 列能逐列补齐 | ✅ | `oms_users_t6`：11 列 → 14 列，`partial` 行保留 |
| T7 | 连续两次 `upgrade head` 均成功 | ✅ | 第二次 rc=0，列数不变 |
| T8 | `downgrade` 的归属与数据安全策略 | ✅ | 空表 + 无标记 → 拒绝；0101 建的 + 空 → 成功删除 |
| T9 | 有账号数据时 `downgrade` 必须拒绝 | ✅ | 1 行数据 → rc≠0，表与行保留 |
| T10 | `--sql` 生成预期 DDL | ✅ | 含 `CREATE TABLE users`、14 列、`idx_users_mfa_enabled`、归属注释 |
| T11 | `users` 从 Parity KNOWN GAP 消失 | ✅ | `D_model=1`（只剩 `system_settings`），rc=0 |
| T12 | 现有 OMS 回归全部通过 | ✅ | 见 §4 |
| T13 | MFA 索引定义/名称/唯一性与模型一致 | ✅ | 模型侧 `idx_users_mfa_enabled`、非 unique、列 `['mfa_enabled']`；库侧 indexdef 一致 |
| T14 | 中途失败后重跑不破坏数据 | ✅ | 模拟回退 `alembic_version` 到 0100 再 `upgrade head`，行数仍为 1 |

### T2 的完整判定（不只是 rc=0）

```
rows=1
  username=admin email=admin@nuotao.com role=admin
    is_active=True pw_len=60 bcrypt_like=True
    mfa_enabled=False mfa_secret=None
admin_rows=1
duplicate_usernames=0
```

即：管理员实际存在、字段符合模型约束、无重复管理员、密码按既有机制以 bcrypt
保存。**认证/登录语义未改变**——本迁移只建表，未触碰任何认证代码。

---

## 4. 测试与回归

| 套件 | 环境 | 结果 |
|---|---|---|
| `tests/test_oms_users_migration.py` | SQLite（无 `TEST_DATABASE_URL`） | 9 passed, 6 skipped |
| `tests/test_oms_users_migration.py` | PostgreSQL | **15 passed** |
| `tests/test_oms_migration_parity.py` | SQLite | 10 passed |
| OMS 回归 11 个文件 + 本模块 | SQLite | **tests=320 errors=0 failures=0 skipped=10** |

回归覆盖：`test_oms.py`、`test_oms_status_api.py`、`test_oms_export.py`、
`test_oms_batch_api.py`、`test_oms_batch_operation_api.py`、
`test_oms_b3a_remediation.py`、`test_oms_b3b_retry.py`、`test_oms_b3c_export.py`、
`test_oms_batch_remediation.py`、`test_order_status_service.py`、
`test_oms_migration_parity.py`、`test_oms_users_migration.py`。

---

## 5. pre-commit 与安全扫描

### 5.1 环境问题（如实说明）

`.pre-commit-config.yaml` 中三个安全钩子是 `language: system` + `entry: python ...`。
pre-commit 执行时 `python` 解析到了
`C:\Users\...\AppData\Roaming\Accio\pre-install\python\python.exe`，
该运行时损坏：

```
Fatal Python error: init_fs_encoding: failed to get the Python codec of the filesystem encoding
ModuleNotFoundError: No module named 'encodings'
```

这是**机器环境问题，与本次改动无关**。PATH 上正常的 `python` 是
WindowsApps 的 3.12.10，可正常执行。

### 5.2 三个钩子的独立执行证据

用可用解释器逐个直接运行（不是 `--no-verify` 跳过）：

| 钩子 | 命令 | rc | 输出 |
|---|---|---|---|
| gitleaks | `python scripts/security/run_gitleaks_staged.py` | **0** | `scanned ~30934 bytes in 228ms` / `no leaks found` |
| detect-secrets（钩子） | `python scripts/security/run_detect_secrets.py` | **0** | 无 `.secrets.baseline` → 走降级路径并创建 starter baseline |
| detect-secrets（真实扫描） | `detect-secrets scan <5 个改动文件>` | **0** | `"results": {}`（26 个检测器全部启用，未命中） |
| no-env-commits | `python scripts/security/check_no_env_in_commit.py <staged files>` | **0** | 无输出（通过） |

**已知限制**：仓库没有 `.secrets.baseline`，所以钩子本身走的是"创建空 baseline
后放行"的降级路径，而不是真实比对。为补足证据，另用 `detect-secrets` 对本次
改动的 5 个文件做了完整扫描，结果为空。钩子自动生成的 `.secrets.baseline`（内容
`{}`）已删除——是否把 baseline 纳入仓库属独立的策略决定，不在本阶段授权内。

### 5.3 本次提交方式：没有使用 `--no-verify`

环境问题的解决办法很简单：把可用的解释器目录加进 PATH 再提交。

```powershell
$env:PATH = 'C:\temp\dsh\r2a-venv\Scripts;' + $env:PATH
git commit -F <message-file>
```

结果 **五个钩子全部 Passed**：

```
gitleaks (staged diff secret scanning)...................................Passed
detect-secrets (baseline scan)...........................................Passed
refuse .env files in commits.............................................Passed
ruff.....................................................................Passed
ruff-format..............................................................Passed
```

所以本次提交走的是正常钩子路径，安全扫描是自动执行的，不是人工判断。

`detect-secrets` 钩子在仓库没有 `.secrets.baseline` 时会自动创建一个内容为 `{}`
的 baseline。该文件**未纳入本次提交**——是否把 baseline 纳入仓库属独立的策略
决定，不在本阶段授权内。副作用是每次提交后工作区会多出这个未跟踪文件。

---

## 6. 风险处置（R1–R8）

| 风险 | 处置 |
|---|---|
| R1 `id` 无 `server_default` | 保持与模型一致（`uuid4` 由 ORM 生成）；T2 证明写入路径正常 |
| R2 新旧库 `mfa_enabled.server_default` 不同 | 已登记为既有差异：`0068` 给旧库加 `server_default=false`，`0101` 建的新库与 `create_all` 一致，不带 |
| R3 模型缺 MFA 索引 | 已修复：`__table_args__` 显式命名，T13 双向校验 |
| R4 整体跳过漏补列 | 已消除：逐列 + 逐索引协调，不使用 `has_table()` 早退 |
| R5 误删账号表 | 默认拒绝；归属标记 + 非空即拒绝；T8/T9 覆盖 |
| R6 未经生产验证 | 未连生产；仅在隔离库与测试库验证。**生产执行仍需 staging 先行** |
| R7 `system_settings` 缺表 | 保持 KNOWN GAP，未纳入本次范围 |
| R8 过时 docstring | 已修正文字，执行逻辑与 `down_revision` 未动 |

---

## 7. 未完成事项与已知限制

1. **未在生产 / staging 执行任何 migration。** 本报告的全部证据来自隔离库。
2. `system_settings` 仍是 KNOWN GAP（按裁定不纳入）。
3. `0101` 创建的新库中 `mfa_enabled` 不带 `server_default`，与跑过 `0068` 的旧库
   存在该列默认值差异（R2，已登记，未消除）。
4. 离线 `--sql` 路径不幂等（沿用既有约定）。
5. **观察到一处与本次无关的既有缺陷**：`python -m app.scripts.init_db` 的
   Step 3（workspace 检查）在 PostgreSQL 上抛
   `invalid input for query argument $1: UUID(...) (expected str, got UUID)`。
   该错误被 `except` 捕获为警告，不影响管理员创建，但与 `users` 无关，
   本阶段未修复、未扩范围。建议登记为独立技术债。
6. `.secrets.baseline` 未纳入仓库，detect-secrets 钩子仍走降级路径。

---

## 8. 复现命令

```powershell
# T1/T3/T7
python C:\temp\dsh\verify_0101_t1.py oms_users_t1

# T2（需要 INITIAL_ADMIN_PASSWORD）
$env:DATABASE_URL='postgresql+asyncpg://postgres:@127.0.0.1:53078/oms_users_t1'
python -m app.scripts.init_db
python C:\temp\dsh\verify_0101_t2.py oms_users_t1

# T4/T5/T6
python C:\temp\dsh\verify_0101_legacy.py all

# T8/T9
python C:\temp\dsh\verify_0101_downgrade.py

# T10
python -m alembic upgrade 0100:0101 --sql

# T11
python scripts\check_schema_parity.py --database-url 'postgresql+asyncpg://postgres:@127.0.0.1:53078/oms_users_t1'

# T1–T14 自动化
$env:TEST_DATABASE_URL='postgresql+asyncpg://postgres:@127.0.0.1:53078/oms_test'
python -m pytest tests\test_oms_users_migration.py -q
```


---

## 9. 源码级复核应答（SOURCE-REVIEW-R1）

ChatGPT 在实施复核中批准进入 `NUOTAO-OMS-USERS-MIGRATION-SOURCE-REVIEW-R1`，
并列出必须核实的事项。逐项应答如下。

### A. Downgrade 并发表锁 —— **发现真实缺陷，已修复**

复核意见完全成立。原实现是：

```
SELECT count(*) FROM users      -- 只取 ACCESS SHARE
DROP TABLE users                -- 需要 ACCESS EXCLUSIVE
```

两条语句之间，另一事务可以 `INSERT` 一条账号并提交。计数读到的 0 依然成立，
随后的 `DROP TABLE` 会把这条**已提交的账号一并删除**，而迁移全程没有任何察觉。

**修复**：在读取任何安全条件之前先取表锁。

```python
def _lock_table_for_drop(bind) -> None:
    bind.execute(sa.text(f"LOCK TABLE {TABLE} IN ACCESS EXCLUSIVE MODE"))
```

`downgrade()` 现在严格按 `_lock_table_for_drop` → `_row_count` →
`_table_comment` → `op.drop_table` 的顺序执行。ACCESS EXCLUSIVE 会阻塞
该表的所有读写直到本事务结束，因此计数与归属标记在被读取之后不可能再变化。

**行为证据**：`test_concurrent_insert_is_not_dropped_unseen`（PostgreSQL）
构造真实竞态——一个事务持有未提交的 `INSERT` 并保持打开，同时在另一个线程
启动 `alembic downgrade 0100`：

1. 断言 downgrade 在 4 秒内**没有完成**（被表锁挡住）；
2. 提交那个 `INSERT`；
3. 断言 downgrade 以非零退出（拒绝删除）；
4. 断言 `users` 仍存在、`count(*) = 1`、`alembic_version = 0101`。

没有表锁时，第 1 步会失败（downgrade 会先读完计数），第 3/4 步会显示表已被删除。

### B. Downgrade 失败后的事务状态

拒绝路径只抛 `RuntimeError`，**没有执行任何 DDL**，因此：

| 复核要求 | 结论 | 证据 |
|---|---|---|
| 表仍存在 | ✅ | T9 / T8a 断言 `to_regclass('public.users')` 非空 |
| 原始数据仍存在 | ✅ | T9 断言 `count(*) = 1` |
| `alembic_version` 不会错误回退 | ✅ | T9 新增断言 `version_num = '0101'` |
| 不留部分 DDL 状态 | ✅ | 拒绝发生在任何 DDL 之前；`LOCK TABLE` 随事务回滚释放 |

Alembic 在 PostgreSQL 上使用事务性 DDL（日志明写 `Will assume transactional DDL`），
抛异常即整体回滚。

### C. 真实旧库结构 —— 使用独立数据库，不是模拟 metadata

T4 / T5 / T6 **全部**在独立的 PostgreSQL 数据库上用真实 SQL 构造，再用真实的
`alembic upgrade` 推进，不涉及 SQLAlchemy metadata 模拟：

| 测试 | 数据库 | 构造方式 |
|---|---|---|
| T4 | `oms_test_users0101_t4` | 升到 0100 → 显式 `CREATE TABLE` 14 列 + 2 个唯一索引 + `INSERT` 一行 → `upgrade head` |
| T5 | `oms_test_users0101_t5` | 升到 0067 → 显式 `CREATE TABLE` 10 列（无 MFA）+ 索引 + 一行 → `upgrade head`（真实跑 0068 再加 0101） |
| T6 | `oms_test_users0101_partial` | 升到 0100 → 显式 `CREATE TABLE` 11 列（只有 `mfa_enabled`）+ 一行 → `upgrade head` |

T5 尤其关键：它让 **0068 真的执行一次**，因此证明 0101 在"0068 已加过列"的库上
不会重复加列（列数仍是 14，不是 18）。

### D. 测试统计口径

| 运行环境 | 范围 | 结果 |
|---|---|---|
| **PostgreSQL** | `test_oms_users_migration.py` 全量 | **21 passed**，0 skipped |
| **SQLite** | `test_oms_users_migration.py` 全量 | 11 passed，10 skipped |
| SQLite | `test_oms_migration_parity.py` | 10 passed |
| **SQLite** | OMS 回归 11 文件 + 本模块 | **326 tests，0 failed，14 skipped** |

10 个 skipped 全部是 `@pg` 标记的用例（需要真实 PostgreSQL）：T1、T4、T5、T6、
T8a、T8b、T9、T13、并发竞态、部分索引拒绝。SQLite 只跑静态断言与离线 SQL。
**SQLite 上的结果不得表述为 PostgreSQL 结果**——本报告严格区分两者。

### 其余源码核验项

| 复核要求 | 结论 |
|---|---|
| 复合索引 / 部分索引 / 表达式索引能否识别为"不符合预期" | ✅ `_assert_index_ok` 要求 `column_names == ['mfa_enabled']`：复合索引得到多个列名 → 报错；表达式索引列名为 `None` → 字符串化后不匹配 → 报错；**部分索引已单独闭合**——读取 `pg_indexes.indexdef`，含 ` WHERE ` 即报错（`test_a_partial_mfa_index_is_rejected`） |
| 类型规范化是否正确处理 PG 实际类型与 nullable | ✅ 用 `col_type.compile(dialect=live_dialect)` 后 `upper()` + 空白折叠比较；nullable 单独比较 |
| 检查与 DDL 之间是否有异常处理漏洞 | ✅ 已修（A 项表锁）；其余路径在抛错前不执行 DDL |
| 补列中途失败是否留下部分状态 | ✅ 迁移在单事务内；失败整体回滚，重跑按列存在性继续（T14 模拟过） |
| 归属标记只在本迁移真正建表时写入 | ✅ 仅在 `has_table()` 为假（或离线）时调用 `_mark_owner()`；`test_owner_marker_is_written_only_when_this_revision_creates_the_table` 固化 |

### 已知限制（如实登记）

1. 表注释是持久化归属标记，**不是防篡改证明**。任何能执行 DDL 的角色都能改写它。
   本迁移已保证只在自己建表时写入（见上面的静态测试），但这不等于密码学级别的防伪。
2. 表锁只覆盖**本事务内**的检查与删除。若有人绕过 Alembic 直接对表执行 DDL，
   仍可能竞争，但那种操作本来就不受迁移保护。
