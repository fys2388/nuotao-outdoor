# PR81-POST-CANCEL-READONLY-VERIFICATION-R1

> 目的：PR #81 合并触发 `Deploy to Production` 后被 cancel 的**事后只读核查命令清单**
> 状态：**清单待 Owner / 运维确认后执行；DSH 不登录服务器、不执行任何命令**
> 日期：2026-12-13
> 事件：run `49058968946`（push main，head `1cbe3396`，2026-12-13 02:56:58Z 触发，已 cancel）

---

## 一、事件时间窗口

| 时间点（UTC） | 事件 |
|---|---|
| `02:56:57Z` | `ssh-harden-s4-verify.yml` 触发（failure，0s） |
| `02:56:58Z` | 5 个 workflow 同时触发 |
| `02:56:58Z ~ 03:06:09Z` | `Deploy to Production (staging-gated)` 运行（9m11s） |
| `03:06:09Z` 左右 | DSH 执行 `gh run cancel` |

**核查窗口**：`2026-12-13 02:50:00Z` ~ `03:15:00Z`（前后各留 5-10 分钟余量）

---

## 二、只读核查命令清单

> **所有命令均为只读**。不得包含 `restart` / `ALTER` / `rsync` / `pull` / `migrate` / 写操作。
> 不得打印 `.env`、密码、Token、Cookie、Secret。

### 1. Backend 服务状态

```bash
# 1.1 服务是否在事件期间重启（关键证据）
systemctl show nuotao-backend --property=ActiveEnterTimestamp,ActiveExitTimestamp,InvocationID,NRestarts

# 1.2 进程 PID 与启动时间
ps -o pid,lstart,cmd -p $(systemctl show -p MainPID --value nuotao-backend)

# 1.3 当前状态
systemctl is-active nuotao-backend
```

**预期**：
- `ActiveEnterTimestamp` 早于 `02:56:57Z` → 未重启 ✅
- 晚于 `03:06:09Z` → 可能已重启 ⚠️

### 2. 服务日志（事件窗口）

```bash
# 2.1 按时间窗口查询
journalctl -u nuotao-backend --since "2026-12-13 02:50:00" --until "2026-12-13 03:15:00" --no-pager | head -200

# 2.2 只查 restart/start/stop 关键词
journalctl -u nuotao-backend --since "2026-12-13 02:50:00" --until "2026-12-13 03:15:00" --no-pager | grep -iE 'restart|stopped|started|failed'
```

**预期**：无 `Stopped` / `Started` 记录 → 未重启

### 3. 生产代码目录

```bash
# 3.1 Git SHA 与状态
cd /opt/nuotao-ai-os && git rev-parse HEAD && git status --short

# 3.2 关键文件时间戳
ls -l --time-style=full-iso /opt/nuotao-ai-os/backend/app/main.py \
  /opt/nuotao-ai-os/backend/app/api/v1/endpoints/oms.py 2>/dev/null

# 3.3 关键文件哈希（与 GitHub main 对比）
sha256sum /opt/nuotao-ai-os/backend/app/main.py
```

**预期**：
- `git rev-parse HEAD` = `8740636`（PR #80 合并点）→ 未被 PR #81 同步
- 若 = `1cbe339` → 可能已被 rsync 同步 ⚠️

### 4. systemd 配置

```bash
# 4.1 unit 文件哈希
sha256sum /etc/systemd/system/nuotao-backend.service

# 4.2 配置时间戳
ls -l --time-style=full-iso /etc/systemd/system/nuotao-backend.service
```

**预期**：时间戳早于事件 → 未修改

### 5. nginx 配置

```bash
# 5.1 配置哈希
sha256sum /etc/nginx/nginx.conf /etc/nginx/sites-enabled/* 2>/dev/null

# 5.2 只读语法检查（不 reload）
nginx -t
```

**预期**：时间戳早于事件 → 未修改

### 6. Docker 容器

```bash
# 6.1 容器列表与启动时间
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.CreatedAt}}'

# 6.2 特定容器（若存在）
docker inspect nuotao-ai-os-postgres-1 --format '{{.State.StartedAt}}' 2>/dev/null
```

**预期**：`StartedAt` 早于事件 → 未重启

### 7. staging 目录

```bash
# 7.1 目录清单与时间戳
ls -l --time-style=full-iso /opt/nuotao-ai-os/staging/ 2>/dev/null | head -30

# 7.2 Git 状态
cd /opt/nuotao-ai-os/staging && git rev-parse HEAD 2>/dev/null && git status --short 2>/dev/null

# 7.3 关键文件哈希
sha256sum /opt/nuotao-ai-os/staging/backend/app/main.py 2>/dev/null
```

**预期**：staging 目录时间戳早于事件 → 未 rsync

### 8. 数据库（只读）

```bash
# 8.1 连接验证（只读，不修改）
docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc "SELECT 1" 2>/dev/null

# 8.2 角色属性（不含密码）
docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc \
  "SELECT rolname, rolcanlogin, rolvaliduntil FROM pg_roles WHERE rolname='nuotao'"

# 8.3 当前连接（只读）
docker exec -u postgres nuotao-ai-os-postgres-1 psql -tAc \
  "SELECT count(*) FROM pg_stat_activity WHERE usename='nuotao'"
```

**预期**：
- `rolvaliduntil` 未变化 → 密码未被 ALTER
- 连接数正常 → 应用未断开

---

## 三、不得执行的命令

| 禁止 | 原因 |
|---|---|
| `systemctl restart` | 改变服务状态 |
| `ALTER USER` | 改变数据库密码 |
| `git pull` / `git reset` | 改变代码 |
| `rsync` | 改变文件 |
| `alembic upgrade/downgrade` | 改变 schema |
| `nginx -s reload` | 改变运行配置 |
| `docker restart` | 改变容器状态 |
| 任何 `cat .env` | 泄露 Secret |
| `env` / `printenv` | 泄露 Secret |

---

## 四、证据保存

```bash
# 建议：所有输出重定向到文件，压缩后交回
mkdir -p /tmp/pr81-verify
# ... 每条命令 >> /tmp/pr81-verify/<item>.txt
tar czf /tmp/pr81-verify.tgz /tmp/pr81-verify/
```

---

## 五、判定标准

| 核查项 | 未发生生产变更 | 可能已发生变更 |
|---|---|---|
| Backend `ActiveEnterTimestamp` | 早于 `02:56:57Z` | 晚于 |
| journalctl | 无 restart 记录 | 有 restart |
| 生产 Git SHA | `8740636` | `1cbe339` 或其他 |
| systemd unit 哈希 | 未变 | 已变 |
| nginx 配置哈希 | 未变 | 已变 |
| Docker `StartedAt` | 早于事件 | 晚于事件 |
| staging 时间戳 | 早于事件 | 晚于事件 |
| 数据库角色 | `rolvaliduntil` 未变 | 已变 |

---

## 六、DSH 不执行的部分

- DSH **不会** SSH 登录生产或 staging
- DSH **不会**执行上述任何命令
- DSH 仅在 Owner/运维返回证据后，协助解读与撰写报告
