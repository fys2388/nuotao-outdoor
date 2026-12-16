# USERS-MIGRATION — Staging 只读预检执行手册

> 依据：ChatGPT 对 `NUOTAO-OMS-USERS-MIGRATION-PREFLIGHT-SCRIPT-REMEDIATION-R1`
> （commit `e729400`）的最终裁定 —— **ACCEPTED / CLOSED**，
> 并**授权 Owner / CI 使用 `e729400` 执行一次 staging 只读预检**。
>
> 本手册是执行清单，不是授权文件。执行前请对照裁定原文。

---

## 1. 授权范围（不得超出）

| 操作 | 授权 |
|---|---|
| 使用 `e729400` 对应代码 | ✅ |
| 用 `STAGING_DATABASE_URL` 连接 staging | ✅ |
| 执行 `inspect_staging_users.py` | ✅ |
| 生成并回传 `pre_0101.json` | ✅ |
| staging migration / `upgrade` | ❌ |
| staging DDL / DML | ❌ |
| production 连接 / migration | ❌ |
| 修改 `0101_users_table.py` / 部署配置 | ❌ |
| Commit / Push / PR / Merge / 部署 | ❌ |

**本次授权仅允许读取 staging，不代表授权修改 staging。**

---

## 2. 执行前置检查（任一不满足即停止）

| # | 检查 | 命令 / 方法 |
|---|---|---|
| 1 | 代码确实是 `e729400` | `git rev-parse HEAD` |
| 2 | 工作区干净 | `git status --porcelain`（应无输出） |
| 3 | 连接目标确实是 staging | 核对主机名/库名，**不要**使用 `DATABASE_URL` |
| 4 | 连接具备**只读**权限 | 见 §3，需实证，不能只靠承诺 |
| 5 | 凭据不进日志与 JSON | 见 §5 |
| 6 | 脚本无写路径 | 见 §4 |

---

## 3. 只读权限证据（必须实证）

脚本本身只发 `SELECT`，但裁定要求**权限或事务层面的证据**，不接受口头保证。

### 3.1 事务层面

会话强制只读，任何写操作都会被数据库拒绝：

```sql
SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY;
SHOW transaction_read_only;          -- 期望 on
```

### 3.2 权限层面

```sql
-- 当前角色是否超级用户（超级用户绕过只读限制，不适合做只读预检）
SELECT rolname, rolsuper, rolcreaterole, rolcreatedb
FROM pg_roles WHERE rolname = current_user;

-- 对 public.users 不应具备写权限
SELECT
  has_table_privilege('public.users', 'SELECT')  AS can_select,
  has_table_privilege('public.users', 'INSERT')  AS can_insert,
  has_table_privilege('public.users', 'UPDATE')  AS can_update,
  has_table_privilege('public.users', 'DELETE')  AS can_delete,
  has_table_privilege('public.users', 'TRUNCATE') AS can_truncate;
```

期望：`can_select = true`，其余全部 `false`。
若 `public.users` 不存在，改为核对 schema 级权限：

```sql
SELECT has_schema_privilege('public', 'CREATE') AS can_create_in_public;
```

期望 `false`。

### 3.3 必须在**同一条连接**上验证

只读验证不能另开一条测试连接做，再用它的结果代表实际执行的连接。

```bash
psql "$STAGING_DATABASE_URL" -c "SHOW transaction_read_only; SELECT current_user;"
# 然后在这个会话里执行预检脚本，而不是在另一个会话里
```

或者把验证语句放在脚本执行前、同一连接内完成。**用独立测试连接的结论证明
实际执行连接只读，不成立。**

### 3.4 两种保护机制不能互相替代

| 机制 | 限制什么 | 单独是否足够 |
|---|---|---|
| `SET TRANSACTION READ ONLY` | 本事务内的写操作被数据库拒绝 | ❌ 只覆盖当前事务 |
| 角色权限（无 `INSERT/UPDATE/DELETE/TRUNCATE`） | 该角色在任何会话都无法写 | ❌ 权限可能被临时授予 |

两者**同时**成立才算只读证据。`rolsuper = true` 的角色绕过只读限制，
不能用于只读预检。

### 3.5 覆盖所有目标表，不是只抽查一张

脚本会读 `alembic_version` 与 `users` 两张表，验证要覆盖**实际被访问的表**：

```sql
SELECT c.relname,
       has_table_privilege(c.oid, 'SELECT')   AS can_select,
       has_table_privilege(c.oid, 'INSERT')   AS can_insert,
       has_table_privilege(c.oid, 'UPDATE')   AS can_update,
       has_table_privilege(c.oid, 'DELETE')   AS can_delete,
       has_table_privilege(c.oid, 'TRUNCATE') AS can_truncate
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('alembic_version', 'users')
ORDER BY c.relname;
```

只抽查 `users` 而漏掉 `alembic_version`，不构成完整证据。

### 3.6 留存

把以上输出原文存入执行日志，作为「只读证据」。

---

## 4. 确认脚本无写路径

```bash
grep -nE 'insert into|update |delete from|drop table|alter table|create table|create index' \
  backend/scripts/inspect_staging_users.py
```

期望**无匹配**。仓库内测试 `test_inspection_script_reads_no_account_fields`
已断言同一件事，可作为交叉验证：

```bash
python -m pytest tests/test_oms_users_migration.py -k reads_no_account_fields -q
```

---

## 5. 执行

```bash
export STAGING_DATABASE_URL='postgresql://<只读用户>@<staging-host>:5432/<db>'

# 5.1 预检
python backend/scripts/inspect_staging_users.py --json > pre_0101.json
RC=$?
echo "exit_code=$RC"

# 5.2 验证 JSON 可解析（不是只检查文件存在）
python -c "import json,sys; json.load(open(sys.argv[1]))" pre_0101.json \
  && echo "JSON_PARSER=PASS" || echo "JSON_PARSER=FAIL"

# 5.3 核对退出码与 blocked 一致
python -c "
import json,sys
r=json.load(open('pre_0101.json'))
print('blocked=',r['blocked'])
print('situation=',r['situation'])
print('codes=',[i['code'] for i in r['blocking']])
"
```

### 退出码含义

| 码 | 含义 | 处置 |
|---|---|---|
| `0` | 无阻断 | 且 `blocked=false` 才算通过 |
| `2` | 无法运行（无 URL / 连接失败） | 停止流程 |
| `3` | 存在阻断 | 停止流程，**不得绕过** |

**退出码与 `blocked` 不一致时，一律视为预检异常并停止。**
不要只依据 `situation` 判断——它是主分类，不是安全结论。

---

## 6. 结果解读

| situation | 含义 | 可否进入迁移 |
|---|---|---|
| `S-A` | 无 `users` 表，0101 将建表 | 阻断项为空时可 |
| `S-B` | `users` 完整，0101 只补 MFA 索引 | 可 |
| `S-C` | 缺 MFA 列（`mfa_enabled` 在或表空） | 可 |
| `S-D` | MFA 列类型/长度/可空性不符 | **否** |
| `S-E` | MFA 索引定义不符 | **否** |
| `S-F` | 有数据且缺 `mfa_enabled` | **否**（`ADD COLUMN NOT NULL` 会失败） |
| `S-X` | `users` 不是普通表 | **否** |

---

## 7. 回传材料（8 项，缺一不可）

| # | 材料 | 要求 |
|---|---|---|
| 1 | Git commit | `e729400` |
| 2 | 数据库环境 | 明确标记 staging（主机/库名，**不含密码**） |
| 3 | 执行命令 | 完整命令，凭据部分打码 |
| 4 | 进程退出码 | 原始数值 |
| 5 | `pre_0101.json` | 完整结构化结果，脱敏 |
| 6 | JSON parser | `PASS` / `FAIL` |
| 7 | 只读权限证据 | §3 的输出原文 |
| 8 | 执行日志 | 不含任何凭据 |

---

## 7.1 R1–R3：三项正式执行要求

复核裁定把这三项列为**正式执行要求**（不需要扩大脚本功能）：

| 编号 | 检查 | 要求 |
|---|---|---|
| **R1** | 数据库身份 | 回传**数据库名、用户、主机标识、环境标识**，用于证明连的是 staging 而不是别的库 |
| **R2** | 连接安全 | 实际执行连接的 `transaction_read_only = on`，且 `pg_roles.rolsuper = false` |
| **R3** | 证据完整性 | 保存原始 JSON、命令退出码、执行时间、脚本版本/哈希 |

### R1 采集

```bash
psql "$STAGING_DATABASE_URL" -tAc "
SELECT current_database(), current_user, inet_server_addr(), inet_server_port(),
       current_setting('cluster_name', true);
"
echo "environment=staging"          # 环境标识，人工确认
```

把「数据库名 / 用户 / 主机 / 环境标识」四项写进回传材料，**不含密码**。

### R3 采集

```bash
sha256sum backend/scripts/inspect_staging_users.py > script_sha256.txt
git rev-parse HEAD > code_commit.txt
date -u +%Y-%m-%dT%H:%M:%SZ > executed_at.txt
```

脚本哈希用于证明执行的是 `e729400` 对应的版本，而不是工作区里被改动过的副本。

---

## 8. 发现阻断时

- **不得**尝试绕过、修改基线、人工消除阻断；
- 把 `pre_0101.json` 的 `blocking` 列表原样回传；
- 由 ChatGPT 判定是否需要新增 remediation 阶段。

**预检通过 ≠ 迁移获批。** `0100 → 0101` 的 migration 仍需单独的迁移执行授权。
