# R7-RUNTIME-VERIFICATION-COMMANDS

> 供 Owner / 运维执行的**只读**核验命令清单
> 对应报告：`NUOTAO-DEPLOY-AUTOMATION-R7-3-FINAL.md`
> 状态：**DSH 不执行；由 Owner / 运维在生产主机执行**
> 日期：2026-12-13

---

## 使用规则（必须遵守）

1. **全部命令只读**：不得包含 `restart` / `stop` / `ALTER` / `UPDATE` / `INSERT` / `DELETE` / `rsync` / `git pull|reset` / `alembic` / `sed -i`
2. **不得输出 `.env` 内容、密码、Token、Cookie、连接字符串**
3. 所有输出重定向到文件，**脱敏后**再交回
4. 执行前确认当前主机是生产主机（`hostname` / `ip addr`）
5. 每条命令执行后立即记录时间戳

### 脱敏（交回前必做）

```bash
sed -E 's#(postgresql(\+asyncpg)?://[^:]+:)[^@]+@#\1***@#g' \
  | sed -E 's#(password|token|cookie|secret|key)=[^&[:space:]]+#\1=***#gi' \
  | sed -E 's#(Bearer )[A-Za-z0-9._-]+#\1***#g'
```

---

## P0-1：生产目录身份（最高优先级）

```bash
# 1.1 systemd 服务实际配置（关键）
systemctl show nuotao-backend.service \
  --property=FragmentPath,WorkingDirectory,EnvironmentFiles,ExecStart,User

# 1.2 服务完整配置（脱敏）
systemctl cat nuotao-backend.service \
  | grep -viE 'SECRET|TOKEN|PASSWORD|KEY|CREDENTIAL'

# 1.3 两个目录的存在与元数据
ls -ld /opt/nuotao/ /opt/nuotao-ai-os/ 2>/dev/null
ls -ld /opt/nuotao/backend/ /opt/nuotao-ai-os/backend/ 2>/dev/null

# 1.4 两个 .env 的存在与元数据（不输出内容）
stat -c '%n | type=%F | perm=%a | owner=%U | group=%G | mtime=%y' \
  /opt/nuotao/backend/.env /opt/nuotao-ai-os/backend/.env 2>/dev/null

# 1.5 是否符号链接
readlink -f /opt/nuotao/backend/.env /opt/nuotao-ai-os/backend/.env 2>/dev/null

# 1.6 两个目录的 Git 状态
cd /opt/nuotao && git rev-parse HEAD 2>/dev/null || echo "NOT_GIT"
cd /opt/nuotao-ai-os && git rev-parse HEAD 2>/dev/null || echo "NOT_GIT"

# 1.7 进程实际工作目录（辅助，非充分证据）
ls -l /proc/$(systemctl show -p MainPID --value nuotao-backend)/cwd 2>/dev/null
```

**判定**：
- `EnvironmentFiles` 指向 `/opt/nuotao-ai-os/backend/.env` → Feishu Workflow 写错目录
- 指向 `/opt/nuotao/backend/.env` → 需确认两套目录关系
- 两目录都活跃 → 需确认组件划分

---

## P0-2：PR #81 合并时 hotfix-env 是否执行

**在本地/CI 机器执行**（不需要 SSH 生产）：

```bash
# 2.1 查询 PR #81 合并时的 workflow runs
gh run list --commit 1cbe3396ff5ae01752493b574bb24fd88208cc86 --limit 20

# 2.2 查询 Deploy to Production run 的 job 状态
gh run view 49058968946 --json jobs,conclusion,status

# 2.3 查看 hotfix-env job 日志（如存在）
gh run view 49058968946 --log 2>/dev/null | grep -A 50 'Hotfix DATABASE_URL' | head -100
```

**判定**：
- `hotfix-env` job 状态 `failure` 且日志无 `ALTER USER` 成功输出 → 未修改数据库
- 日志含 `ALTER USER ... ok` → 已修改（需立即轮换）

---

## P0-3：L280 历史日志是否泄露密码

**在本地/CI 机器执行**（只读查询 GitHub Actions 历史）：

```bash
# 3.1 查询所有 Deploy to Production 历史 run
gh run list --workflow "Deploy to Production (staging-gated)" --limit 50

# 3.2 逐个检查是否含密码明文（脱敏 grep）
for run_id in $(gh run list --workflow "Deploy to Production (staging-gated)" --limit 50 --json databaseId --jq '.[].databaseId'); do
  gh run view "$run_id" --log 2>/dev/null | grep -iE 'NEWPW=|attempting to RESET nuotao password' | head -3
done
```

**判定**：
- 无 `NEWPW=` 输出 → 未泄露
- 有 `NEWPW=<明文>` → **立即启动凭据事件处置**（轮换 + 审计）

---

## P1-1：staging 数据库隔离（运行时）

```bash
# 4.1 staging 服务的 EnvironmentFiles
systemctl show nuotao-backend-staging.service \
  --property=FragmentPath,WorkingDirectory,EnvironmentFiles,User 2>/dev/null

# 4.2 staging .env 元数据（不输出内容）
stat -c '%n | mtime=%y | owner=%U' /opt/nuotao/staging/backend/.env 2>/dev/null

# 4.3 两个数据库的存在（只读）
sudo -u postgres psql -tAc "SELECT datname FROM pg_database WHERE datname IN ('nuotao','nuotao_staging')"
```

**判定**：
- `nuotao_staging` 独立存在 → 隔离成立
- 不存在 → staging 可能连生产库（**Critical**）

---

## P1-2：Feishu 目标配置是否属运行实例

```bash
# 5.1 生产服务实际读取的 .env 路径（同 P0-1）
systemctl show nuotao-backend.service --property=EnvironmentFiles

# 5.2 Feishu Workflow 写入的路径
# 源码已确认：/opt/nuotao/backend/.env

# 5.3 两路径是否一致
```

**判定**：
- 一致 → Feishu Workflow 有效
- 不一致 → **修改不生效**（P0）

---

## P1-3：19 个 Production-write 的远程执行用户

```bash
# 6.1 服务运行用户
systemctl show nuotao-backend.service --property=User,Group

# 6.2 SSH 登录用户（由 secrets.SERVER_USER 决定）
# 源码已确认：appleboy/ssh-action 使用 secrets.SERVER_USER

# 6.3 该用户是否 sudo
sudo -l -U <SERVER_USER> 2>/dev/null | head -20

# 6.4 各 Workflow 的 SSH 脚本是否使用 sudo
grep -rn 'sudo' .github/workflows/*.yml | grep -v '#' | head -20
```

**判定**：
- `User=root` 或 `sudo -l` 有 NOPASSWD → **高风险**
- 普通用户且无 sudo → 中风险

---

## P2-1：8 个 Docker 项目的容器生产归属

```bash
# 7.1 容器列表与 compose project
docker ps --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Label "com.docker.compose.project"}}'

# 7.2 特定容器的 compose 标签
docker inspect nuotao-ai-os-postgres-1 \
  --format '{{index .Config.Labels "com.docker.compose.project"}}' 2>/dev/null

# 7.3 容器网络
docker inspect nuotao-ai-os-postgres-1 \
  --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' 2>/dev/null

# 7.4 容器卷挂载（路径）
docker inspect nuotao-ai-os-postgres-1 \
  --format '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{"\n"}}{{end}}' 2>/dev/null
```

**判定**：
- compose project = `nuotao-ai-os` 且容器名含生产标识 → 生产容器
- 否则 → staging 或未知

---

## P2-2：5 个 WooCommerce 项目的目标 URL

```bash
# 8.1 生产 .env 中的 WOOCOMMERCE_BASE_URL（只输出 host，不输出 key）
grep -E '^WOOCOMMERCE_BASE_URL=' /opt/nuotao-ai-os/backend/.env 2>/dev/null \
  | sed -E 's#=https?://([^/]+).*#=https://\1#'

# 8.2 与 GitHub Secrets 对比（本地）
gh secret list 2>/dev/null | grep -i woo
```

**判定**：
- host 含 `admin.nuotaooutdoor.com` 或 `nuotaooutdoor.com` → 生产
- host 含 `staging` / `test` → staging

---

## 证据保存

```bash
mkdir -p /tmp/r7-runtime-verify
# 每条命令输出 >> /tmp/r7-runtime-verify/<item>.txt（已脱敏）
# 提交前最终检查：
grep -rniE 'postgresql(\+asyncpg)?://[^:]+:[^@]+@|password=[^&[:space:]]+|token=[^&[:space:]]+|cookie=[^&[:space:]]+|secret=[^&[:space:]]+|key=[^&[:space:]]+|Bearer [A-Za-z0-9._-]+' /tmp/r7-runtime-verify/ \
  && echo "❌ SENSITIVE FOUND - DO NOT SUBMIT" \
  || echo "✅ NO SENSITIVE MATCH"
tar czf /tmp/r7-runtime-verify.tgz /tmp/r7-runtime-verify/
```

---

## 交回给 DSH 的格式

1. 每项命令的**原始输出文件**（已脱敏）
2. 每项命令的**执行时间戳**
3. 执行主机名（`hostname`）
4. 若有命令失败，保留**错误信息**

DSH 收到后将：
- 逐项判定 E4（运行时核验）
- 更新 R7-3-Final 的环境证据矩阵
- 报告 Owner

---

## 边界（DSH 承诺）

- DSH **不执行**本清单中任何命令
- DSH **不 SSH** 登录生产或 staging
- DSH 仅在 Owner/运维返回证据后，协助解读与撰写报告
