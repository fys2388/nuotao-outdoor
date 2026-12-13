# PR81-POST-CANCEL-READONLY-VERIFICATION-R3

> 目的：PR #81 合并触发 `Deploy to Production` 后被 cancel 的**事后只读核查命令清单（R3 最终版）**
> 状态：**清单待 Owner/运维执行；DSH 不登录服务器、不执行任何命令**
> 日期：2026-12-13
> 事件：run `49058968946`（push main，head `1cbe3396`，2026-12-13 02:56:58Z 触发，03:06:09Z 左右 cancel）

---

## 一、事件时间窗口

| 时间点（UTC） | 事件 |
|---|---|
| `02:56:57Z` | `ssh-harden-s4-verify.yml` 触发（failure，0s） |
| `02:56:58Z` | 5 个 workflow 同时触发 |
| `02:56:58Z ~ 03:06:09Z` | `Deploy to Production (staging-gated)` 运行（9m11s） |
| `03:06:09Z` 左右 | DSH 执行 `gh run cancel` |

**核查窗口**：`2026-12-13 02:50:00Z` ~ `03:15:00Z`

---

## 二、命令清单（逐条：用途 / 只读性 / 敏感输出 / 脱敏措施）

> **通用规则**
> - 所有命令均为只读
> - 所有输出重定向到文件并**脱敏**后才可提交
> - 禁止 `cat .env`、`env`、`printenv`、`pg_authid.rolpassword`
> - 禁止 `restart` / `ALTER USER` / `git pull|reset` / `rsync` / `alembic` / `nginx -s reload`

### 1. Backend 服务状态

```bash
# 1.1 服务状态（仅必要字段）
systemctl show nuotao-backend \
  --property=ActiveEnterTimestamp,ActiveExitTimestamp,InvocationID,NRestarts,MainPID

# 1.2 进程启动时间
ps -o pid,lstart,cmd -p $(systemctl show -p MainPID --value nuotao-backend)

# 1.3 当前状态
systemctl is-active nuotao-backend
```

| 项 | 说明 |
|---|---|
| 用途 | 判断事件期间是否重启 |
| 只读 | ✅ |
| 敏感输出 | 无（`ps cmd` 可能含路径，需截断） |
| 脱敏 | `ps` 输出仅保留 `pid,lstart`，`cmd` 截断为前 50 字符 |

**历史证明局限**：
- `ActiveEnterTimestamp` 只反映**最近一次启动**；若事件前已多次重启，历史被覆盖
- `NRestarts` 是**累计值**，无法精确对应事件窗口
- 结论需与 journal（第 2 节）交叉验证

### 2. 服务日志（时间窗口 + 真实脱敏）

```bash
# 2.1 时间窗口日志（脱敏后保存）
journalctl -u nuotao-backend \
  --since "2026-12-13 02:50:00" --until "2026-12-13 03:15:00" \
  --no-pager \
  | sed -E 's#(postgresql(\+asyncpg)?://[^:]+:)[^@]+@#\1***@#g' \
  | sed -E 's#(password|token|cookie|secret|key)=[^&[:space:]]+#\1=***#gi' \
  | sed -E 's#(Bearer )[A-Za-z0-9._-]+#\1***#g' \
  > /tmp/pr81-verify/journal-2.1.txt

# 2.2 restart 关键词
journalctl -u nuotao-backend \
  --since "2026-12-13 02:50:00" --until "2026-12-13 03:15:00" \
  --no-pager | grep -iE 'restart|stopped|started|failed|shutdown' \
  | sed -E 's#(postgresql(\+asyncpg)?://[^:]+:)[^@]+@#\1***@#g' \
  > /tmp/pr81-verify/journal-2.2.txt

# 2.3 数据库认证错误（脱敏）
journalctl -u nuotao-backend \
  --since "2026-12-13 02:50:00" --until "2026-12-13 03:15:00" \
  --no-pager | grep -iE 'database|auth|password|connection' | head -50 \
  | sed -E 's#(postgresql(\+asyncpg)?://[^:]+:)[^@]+@#\1***@#g' \
  | sed -E 's#(password|token)=[^&[:space:]]+#\1=***#gi' \
  > /tmp/pr81-verify/journal-2.3.txt
```

| 项 | 说明 |
|---|---|
| 用途 | 交叉验证重启 / 认证错误 |
| 只读 | ✅ |
| 敏感输出 | **必须脱敏**：DATABASE_URL 密码段、password/token/cookie/secret/key、Bearer token |
| 脱敏措施 | 3 条 `sed -E` 正则替换（见上方命令） |

**历史证明局限**：
- journal 默认可能滚动/截断（取决于 `SystemMaxUse`），事件窗口可能已丢失
- 若无记录 → 标注"证据不足"，不判为未变更

### 3. 生产代码目录（SHA-256 主证据）

```bash
# 3.1 关键文件哈希（仅 2 个文件，不遍历目录）
sha256sum /opt/nuotao-ai-os/backend/app/main.py \
          /opt/nuotao-ai-os/backend/app/api/v1/endpoints/oms.py 2>/dev/null

# 3.2 文件时间戳
ls -l --time-style=full-iso /opt/nuotao-ai-os/backend/app/main.py 2>/dev/null

# 3.3 Git SHA（辅助，非主证据）
cd /opt/nuotao-ai-os && git rev-parse HEAD 2>/dev/null || echo "NOT_A_GIT_REPO"

# 3.4 工作区状态
cd /opt/nuotao-ai-os && git status --short 2>/dev/null
```

| 项 | 说明 |
|---|---|
| 用途 | 判断代码是否被同步 |
| 只读 | ✅ |
| 敏感输出 | 无 |
| 范围限定 | **仅 2 个关键文件**，不遍历目录、不读 `.env` |

**历史证明局限（关键）**：
- **Git SHA 不能单独代表生产代码**：若部署通过 `rsync` 而非 `git checkout`，SHA 可能不反映实际运行代码
- **应以 3.1 的 SHA-256 为主证据**，与两个候选版本对比：
  - 合并前 `8740636` 的 `main.py` 哈希
  - 合并后 `1cbe339` 的 `main.py` 哈希
- 若目录不是 Git 仓库 → 明确标注"Git SHA 不适用"
- 文件 mtime 可被 `rsync`/`cp -p` 保留 → 不能单独作为"未变更"证据

### 4. systemd 配置（**仅 FragmentPath，不含 ExecStart**）

```bash
# 4.1 unit 文件哈希
sha256sum /etc/systemd/system/nuotao-backend.service

# 4.2 时间戳
ls -l --time-style=full-iso /etc/systemd/system/nuotao-backend.service

# 4.3 仅配置路径（按 ChatGPT 要求，删除 ExecStart）
systemctl show nuotao-backend --property=FragmentPath
```

| 项 | 说明 |
|---|---|
| 用途 | 判断 unit 配置是否被替换 |
| 只读 | ✅ |
| 敏感输出 | **已删除 `ExecStart`**（可能含命令行参数/路径/凭据） |

**历史证明局限**：
- 哈希只反映当前内容；若事件期间修改后又恢复，哈希相同 → 无法发现
- 需与 journal 的 `systemd` 日志交叉验证

### 5. nginx 配置（仅语法检查，无 reload）

```bash
# 5.1 配置哈希
sha256sum /etc/nginx/nginx.conf /etc/nginx/sites-enabled/* 2>/dev/null

# 5.2 时间戳
ls -l --time-style=full-iso /etc/nginx/nginx.conf

# 5.3 仅语法检查（不含 reload/restart）
nginx -t
```

| 项 | 说明 |
|---|---|
| 用途 | 判断配置是否被修改 |
| 只读 | ✅ |
| 敏感输出 | `nginx -t` 可能输出文件路径（无凭据） |

**历史证明局限**：
- 同 4：哈希只反映当前状态

### 6. Docker（仅必要字段）

```bash
# 6.1 容器列表与启动时间
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.CreatedAt}}'

# 6.2 PG 容器启动时间（仅 StartedAt）
docker inspect nuotao-ai-os-postgres-1 --format '{{.State.StartedAt}}' 2>/dev/null

# 6.3 重启次数（仅 RestartCount）
docker inspect nuotao-ai-os-postgres-1 --format '{{.State.RestartCount}}' 2>/dev/null
```

| 项 | 说明 |
|---|---|
| 用途 | 判断容器是否变化 |
| 只读 | ✅ |
| 敏感输出 | **仅 `StartedAt` / `RestartCount`**，不输出完整配置或环境变量 |

**历史证明局限**：
- `StartedAt` 只反映最近启动；`RestartCount` 是累计值
- 容器被重建（`docker compose up -d`）会重置 StartedAt

### 7. staging 目录（生产主机上的 staging 子目录）

```bash
# 7.1 目录清单与时间戳
ls -l --time-style=full-iso /opt/nuotao-ai-os/staging/ 2>/dev/null | head -30

# 7.2 Git SHA（辅助）
cd /opt/nuotao-ai-os/staging && git rev-parse HEAD 2>/dev/null || echo "NOT_A_GIT_REPO"

# 7.3 关键文件哈希
sha256sum /opt/nuotao-ai-os/staging/backend/app/main.py 2>/dev/null
```

| 项 | 说明 |
|---|---|
| 用途 | 判断是否有部分 rsync |
| 只读 | ✅ |
| 环境 | **生产主机上的 staging 子目录**（非独立 staging 主机） |

**历史证明局限**：
- 同 3：mtime 可被 rsync 保留
- 若 staging 目录被 `--delete` 清空后又重建，文件数可能不变但内容已变

### 8. 数据库（只读，**不输出密码哈希**）

```bash
# 8.1 连接验证（只读）
docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc "SELECT 1" 2>/dev/null

# 8.2 角色属性（不含密码）
docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc \
  "SELECT rolname, rolcanlogin, rolvaliduntil FROM pg_roles WHERE rolname='nuotao'"

# 8.3 连接数
docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc \
  "SELECT count(*) FROM pg_stat_activity WHERE usename='nuotao'"

# 8.4 连接启动时间（不含查询文本）
docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc \
  "SELECT pid, backend_start, state FROM pg_stat_activity WHERE usename='nuotao' LIMIT 20"
```

| 项 | 说明 |
|---|---|
| 用途 | 判断密码是否被修改 / 应用连接是否正常 |
| 只读 | ✅（`SELECT` only） |
| 敏感输出 | **禁止 `pg_authid.rolpassword`**；连接参数不通过命令行传密码 |
| 脱敏 | 输出仅含 `rolname/rolcanlogin/rolvaliduntil/pid/backend_start/state` |

**历史证明局限（关键）**：
- `rolvaliduntil` **不能证明密码未被修改**（只反映账户有效期）
- **默认结论：数据库密码是否改变 = 证据不足**
- 应采用不暴露凭据的组合证据：
  - 应用 `healthz` / `readyz` 是否正常
  - 2.3 的认证错误日志
  - 8.3/8.4 的连接状态
  - 事件前后已有的安全审计记录
- 若无事件前基线 → 明确记录"无法从现有证据确定密码是否改变"

---

## 三、判定矩阵（三态）

| 核查项 | 确认未变更 | 发现变更 | 证据不足 |
|---|---|---|---|
| Backend 重启 | `NRestarts=0` 且时间戳早于事件 | `NRestarts>0` 或时间戳晚于 | 命令失败/无权限 |
| 服务日志 | 无 restart 记录 | 有 restart/Stopped | journal 不可用/已滚动 |
| 生产代码 | SHA-256 == 合并前哈希 | SHA-256 == 合并后哈希 | 无基线哈希 |
| Git SHA | `8740636`（若为 git 目录） | `1cbe339` | 非 git 目录 |
| systemd unit | 哈希未变 | 哈希已变 | 无基线 |
| nginx | 哈希未变 | 哈希已变 | 无基线 |
| Docker | `StartedAt` 早于事件 | 晚于事件 | inspect 失败 |
| staging | 时间戳早于事件 | 晚于事件 | 无权限 |
| 数据库密码 | **无法直接确认** | 认证失败日志 | **默认证据不足** |

---

## 四、证据保存与脱敏

```bash
mkdir -p /tmp/pr81-verify
# 每条命令输出 >> /tmp/pr81-verify/<item>.txt（已按第 2 节 sed 脱敏）
# 提交前最终检查：
grep -rniE 'postgresql(\+asyncpg)?://[^:]+:[^@]+@|password=|token=|cookie=|secret=|key=|Bearer [A-Za-z0-9._-]+' /tmp/pr81-verify/ || echo "NO_SENSITIVE_MATCH"
tar czf /tmp/pr81-verify.tgz /tmp/pr81-verify/
```

---

## 五、DSH 不执行的部分

- DSH **不会** SSH 登录生产或 staging
- DSH **不会**执行上述任何命令
- DSH 仅在 Owner/运维返回证据后，协助解读与撰写报告

---

## 六、脱敏正则原文与测试样例（ChatGPT R4 要求）

### 6.1 三条脱敏正则

```bash
# R1: DATABASE_URL 密码段
sed -E 's#(postgresql(\+asyncpg)?://[^:]+:)[^@]+@#\1***@#g'

# R2: 常见键值对（password/token/cookie/secret/key）
sed -E 's#(password|token|cookie|secret|key)=[^&[:space:]]+#\1=***#gi'

# R3: Bearer token
sed -E 's#(Bearer )[A-Za-z0-9._-]+#\1***#g'
```

### 6.2 脱敏前后测试样例（合成数据，非真实凭据）

| # | 输入（脱敏前） | 输出（脱敏后） | 命中的正则 |
|---|---|---|---|
| 1 | `DATABASE_URL=postgresql+asyncpg://nuotao:SuperSecret123@db:5432/nuotao` | `DATABASE_URL=postgresql+asyncpg://nuotao:***@db:5432/nuotao` | R1 |
| 2 | `password=hunter2` | `password=***` | R2 |
| 3 | `Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def` | `Authorization: Bearer ***` | R3 |
| 4 | `cookie=sessionid=abc123; csrf=xyz` | `cookie=***` | R2 |
| 5 | `api_key=sk-1234567890` | `api_key=***` | R2 |
| 6 | `secret=my-secret-value` | `secret=***` | R2 |
| 7 | `token=ghp_abcdef123456` | `token=***` | R2 |
| 8 | `user=nuotao host=db` | `user=nuotao host=db`（无匹配） | — |

### 6.3 脱敏失败场景（正则不匹配时的兜底）

| 场景 | 风险 | 兜底 |
|---|---|---|
| 密码含 `@`（R1 无法匹配） | 部分泄露 | **提交前执行 `grep` 检查**：`grep -rniE 'postgresql(\+asyncpg)?://[^:]+:[^@]+@'` |
| 键值对含空格（R2 不匹配） | 部分泄露 | 同上 grep 检查 |
| Bearer 含特殊字符（R3 不匹配） | 部分泄露 | 同上 grep 检查 |
| **任一 grep 命中** | **禁止提交** | 必须人工复核并补充正则 |

### 6.4 提交前强制检查

```bash
grep -rniE 'postgresql(\+asyncpg)?://[^:]+:[^@]+@|password=[^&[:space:]]+|token=[^&[:space:]]+|cookie=[^&[:space:]]+|secret=[^&[:space:]]+|key=[^&[:space:]]+|Bearer [A-Za-z0-9._-]+' /tmp/pr81-verify/ \
  && echo "❌ SENSITIVE FOUND - DO NOT SUBMIT" \
  || echo "✅ NO SENSITIVE MATCH"
```

**必须输出 `✅ NO SENSITIVE MATCH` 才可提交。**

### 6.5 敏感信息处理说明

| 类别 | 处理 |
|---|---|
| DATABASE_URL 密码 | R1 替换为 `***` |
| password/token/cookie/secret/key | R2 替换为 `***` |
| Bearer token | R3 替换为 `***` |
| **不读取** | `.env`、`pg_authid.rolpassword`、`printenv`、`env` |
| **不提交** | 生产日志原文、真实凭据、Webhook URL |

---

## 七、三态证据判定矩阵（完整）

| # | 核查项 | 确认未变更 | 发现变更 | 证据不足 |
|---|---|---|---|---|
| 1 | Backend 重启 | `NRestarts=0` 且时间戳早于事件 | `NRestarts>0` 或时间戳晚于 | 命令失败/无权限 |
| 2 | 服务日志 | 无 restart 记录 | 有 restart/Stopped | journal 不可用/已滚动 |
| 3 | 生产代码 | SHA-256 == 合并前哈希 | SHA-256 == 合并后哈希 | 无基线哈希 |
| 4 | Git SHA | `8740636`（若为 git 目录） | `1cbe339` | 非 git 目录 |
| 5 | systemd unit | 哈希未变 | 哈希已变 | 无基线 |
| 6 | nginx | 哈希未变 | 哈希已变 | 无基线 |
| 7 | Docker | `StartedAt` 早于事件 | 晚于事件 | inspect 失败 |
| 8 | staging | 时间戳早于事件 | 晚于事件 | 无权限 |
| 9 | 数据库密码 | **无法直接确认** | 认证失败日志 | **默认证据不足** |
