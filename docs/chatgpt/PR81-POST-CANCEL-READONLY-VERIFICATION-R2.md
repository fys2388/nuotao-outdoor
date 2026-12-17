# PR81-POST-CANCEL-READONLY-VERIFICATION-R2

> 目的：PR #81 合并触发 `Deploy to Production` 后被 cancel 的**事后只读核查命令清单（R2）**
> 状态：**清单待逐条安全审查后由 Owner / 运维执行；DSH 不登录服务器、不执行任何命令**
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

## 二、命令清单（逐条：用途 / 只读性 / 敏感输出）

> **通用规则**
> - 所有命令均为只读
> - 所有输出重定向到文件并**脱敏**（不得含 `.env`、密码、Token、Cookie、Secret）
> - 不得使用 `cat .env`、`env`、`printenv`、`pg_authid.rolpassword`
> - 不得执行 `restart` / `ALTER USER` / `git pull|reset` / `rsync` / `alembic` / `nginx -s reload`

### 1. Backend 服务状态

| # | 命令 | 用途 | 只读 | 敏感输出 |
|---|---|---|---|---|
| 1.1 | `systemctl show nuotao-backend --property=ActiveEnterTimestamp,ActiveExitTimestamp,InvocationID,NRestarts,MainPID` | 判断事件期间是否重启 | ✅ | 无 |
| 1.2 | `ps -o pid,lstart,cmd -p $(systemctl show -p MainPID --value nuotao-backend)` | 进程启动时间 | ✅ | 无 |
| 1.3 | `systemctl is-active nuotao-backend` | 当前状态 | ✅ | 无 |

**交叉验证**：
- `NRestarts` = 0 且 `ActiveEnterTimestamp` 早于 `02:56:57Z` → **确认未重启**
- `NRestarts` > 0 或 `ActiveEnterTimestamp` 晚于 `03:06:09Z` → **发现重启**
- 命令失败/无权限 → **证据不足**

### 2. 服务日志（事件窗口）

| # | 命令 | 用途 | 只读 | 敏感输出 |
|---|---|---|---|---|
| 2.1 | `journalctl -u nuotao-backend --since "2026-12-13 02:50:00" --until "2026-12-13 03:15:00" --no-pager \| head -200` | 时间窗口日志 | ✅ | 可能含请求路径（脱敏） |
| 2.2 | `journalctl -u nuotao-backend --since "2026-12-13 02:50:00" --until "2026-12-13 03:15:00" --no-pager \| grep -iE 'restart\|stopped\|started\|failed\|shutdown'` | restart 关键词 | ✅ | 无 |
| 2.3 | `journalctl -u nuotao-backend --since "2026-12-13 02:50:00" --until "2026-12-13 03:15:00" --no-pager \| grep -iE 'database\|auth\|password\|connection' \| head -50` | 数据库认证错误 | ✅ | **脱敏**（不打印 URL/密码） |

**交叉验证**：
- 2.1+2.2 无 `Stopped`/`Started` → **确认未重启**
- 2.3 有 `authentication failed` → **可能密码被改**

### 3. 生产代码目录（哈希为主，Git 为辅）

| # | 命令 | 用途 | 只读 | 敏感输出 |
|---|---|---|---|---|
| 3.1 | `sha256sum /opt/nuotao-ai-os/backend/app/main.py /opt/nuotao-ai-os/backend/app/api/v1/endpoints/oms.py 2>/dev/null` | **关键文件哈希（主证据）** | ✅ | 无 |
| 3.2 | `ls -l --time-style=full-iso /opt/nuotao-ai-os/backend/app/main.py 2>/dev/null` | 文件时间戳 | ✅ | 无 |
| 3.3 | `cd /opt/nuotao-ai-os && git rev-parse HEAD 2>/dev/null \|\| echo "NOT_A_GIT_REPO"` | Git SHA（**辅助**） | ✅ | 无 |
| 3.4 | `cd /opt/nuotao-ai-os && git status --short 2>/dev/null` | 工作区状态 | ✅ | 无 |

**重要说明（ChatGPT 要求）**：
- `git rev-parse HEAD` **不能单独代表生产代码**：若部署通过 rsync 而非 git checkout，SHA 可能不反映实际运行代码
- **应以 3.1 的 SHA-256 为主证据**，与两个候选版本对比：
  - 合并前 `8740636` 的 `main.py` 哈希
  - 合并后 `1cbe339` 的 `main.py` 哈希
- 若目录不是 Git 仓库 → 明确标注"Git SHA 不适用"

### 4. systemd 配置

| # | 命令 | 用途 | 只读 | 敏感输出 |
|---|---|---|---|---|
| 4.1 | `sha256sum /etc/systemd/system/nuotao-backend.service` | unit 文件哈希 | ✅ | 无 |
| 4.2 | `ls -l --time-style=full-iso /etc/systemd/system/nuotao-backend.service` | 时间戳 | ✅ | 无 |
| 4.3 | `systemctl show nuotao-backend --property=FragmentPath,ExecStart` | 配置路径 | ✅ | 可能含路径（脱敏） |

### 5. nginx 配置

| # | 命令 | 用途 | 只读 | 敏感输出 |
|---|---|---|---|---|
| 5.1 | `sha256sum /etc/nginx/nginx.conf /etc/nginx/sites-enabled/* 2>/dev/null` | 配置哈希 | ✅ | 无 |
| 5.2 | `ls -l --time-style=full-iso /etc/nginx/nginx.conf` | 时间戳 | ✅ | 无 |
| 5.3 | `nginx -t` | 只读语法检查 | ✅ | 无 |

### 6. Docker

| # | 命令 | 用途 | 只读 | 敏感输出 |
|---|---|---|---|---|
| 6.1 | `docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.CreatedAt}}'` | 容器列表与启动时间 | ✅ | 无 |
| 6.2 | `docker inspect nuotao-ai-os-postgres-1 --format '{{.State.StartedAt}}' 2>/dev/null` | PG 容器启动时间 | ✅ | 无 |
| 6.3 | `docker inspect nuotao-ai-os-postgres-1 --format '{{.State.RestartCount}}' 2>/dev/null` | 重启次数 | ✅ | 无 |

### 7. staging 目录

| # | 命令 | 用途 | 只读 | 敏感输出 |
|---|---|---|---|---|
| 7.1 | `ls -l --time-style=full-iso /opt/nuotao-ai-os/staging/ 2>/dev/null \| head -30` | 目录时间戳 | ✅ | 无 |
| 7.2 | `cd /opt/nuotao-ai-os/staging && git rev-parse HEAD 2>/dev/null \|\| echo "NOT_A_GIT_REPO"` | Git SHA（辅助） | ✅ | 无 |
| 7.3 | `sha256sum /opt/nuotao-ai-os/staging/backend/app/main.py 2>/dev/null` | 关键文件哈希 | ✅ | 无 |

### 8. 数据库（只读，**不输出密码哈希**）

| # | 命令 | 用途 | 只读 | 敏感输出 |
|---|---|---|---|---|
| 8.1 | `docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc "SELECT 1" 2>/dev/null` | 连接验证 | ✅ | 无 |
| 8.2 | `docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc "SELECT rolname, rolcanlogin, rolvaliduntil FROM pg_roles WHERE rolname='nuotao'"` | 角色属性 | ✅ | 无密码 |
| 8.3 | `docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc "SELECT count(*) FROM pg_stat_activity WHERE usename='nuotao'"` | 连接数 | ✅ | 无 |
| 8.4 | `docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc "SELECT pid, backend_start, state FROM pg_stat_activity WHERE usename='nuotao' LIMIT 20"` | 连接启动时间 | ✅ | 无 |

**重要修正（ChatGPT 要求）**：
- `rolvaliduntil` **不能证明密码未被修改**（它只反映账户有效期）
- **不得读取/输出 `pg_authid.rolpassword`**
- 应采用不暴露凭据的证据组合：
  - 应用现有数据库连接是否正常（如健康探针）
  - 数据库认证错误日志（2.3）
  - 事件前后已有的安全审计记录
  - 相关服务连接状态（8.3/8.4）
- 若没有事件前基线 → **明确记录"无法从现有证据确定密码是否改变"**，不判为未变更

---

## 三、判定矩阵（三态，不把"证据不足"当"未变更"）

| 核查项 | 确认未变更 | 发现变更 | 证据不足 |
|---|---|---|---|
| Backend 重启 | `NRestarts=0` 且时间戳早于事件 | `NRestarts>0` 或时间戳晚于 | 命令失败/无权限 |
| 服务日志 | 无 restart 记录 | 有 restart/Stopped | journal 不可用 |
| 生产代码 | SHA-256 == 合并前哈希 | SHA-256 == 合并后哈希 | 无基线哈希 |
| Git SHA | `8740636`（若为 git 目录） | `1cbe339` | 非 git 目录 |
| systemd unit | 哈希未变 | 哈希已变 | 无基线 |
| nginx | 哈希未变 | 哈希已变 | 无基线 |
| Docker | `StartedAt` 早于事件 | 晚于事件 | inspect 失败 |
| staging | 时间戳早于事件 | 晚于事件 | 无权限 |
| 数据库密码 | **无法直接确认** | 认证失败日志 | **默认证据不足** |

---

## 四、证据保存

```bash
mkdir -p /tmp/pr81-verify
# 每条命令输出 >> /tmp/pr81-verify/<item>.txt
# 全部完成后：
tar czf /tmp/pr81-verify.tgz /tmp/pr81-verify/
```

**脱敏要求**：
- 所有输出中不得出现 `DATABASE_URL`、密码、Token、Cookie、API Key
- 日志中的 URL 参数需截断/掩码

---

## 五、DSH 不执行的部分

- DSH **不会** SSH 登录生产或 staging
- DSH **不会**执行上述任何命令
- DSH 仅在 Owner/运维返回证据后，协助解读与撰写报告
