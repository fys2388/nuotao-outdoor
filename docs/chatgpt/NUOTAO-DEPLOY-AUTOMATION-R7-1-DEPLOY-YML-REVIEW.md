# NUOTAO-DEPLOY-AUTOMATION-R7-1-DEPLOY-YML-REVIEW

> deploy.yml 五项 Critical/High 发现的精确复核
> 状态：**只读审计，未修改任何文件**
> 日期：2026-12-13

---

## 一、基础信息（解决 538 行与 L549 矛盾）

| 项 | 值 |
|---|---|
| 文件 | `.github/workflows/deploy.yml` |
| **文件总行数** | **656 行** |
| 文件大小 | 48322 bytes |
| **文件 SHA-256** | **`972E2E4EB4EC7B37FAE4E75FC2233B2AFC4B772378CAA36E9E6F4C19208253B9`** |
| Git commit SHA | `e169b908273fa70a8d99c165ba8a5babada86fa6` |

### 矛盾原因

| 数字 | 含义 |
|---|---|
| **538 行** | **脚本内容行数**（从 `script: \|` 开始的 YAML 块内，不含 YAML 结构） |
| **656 行** | **文件总行数** |
| **L549 / L570 / L625** | **文件行号**（`systemctl restart`） |

→ 之前报告混用了"脚本内行号"与"文件行号"，**已在本报告统一为文件行号**。

---

## 二、五项发现的精确行号与上下文

### 发现 1：`rsync -a --delete`（L96）

```yaml
# L91-100
            cd /opt/nuotao-ai-os
            if command -v rsync >/dev/null 2>&1; then
              rsync -a --delete \
                --exclude .git --exclude backend/.env --exclude backend/.venv \
                --exclude frontend/node_modules --exclude backend/alembic/versions/*.pyc \
                --exclude '/staging' \
                ./ "$STAGE/"
```

**精确行号**：L96

**分析**：
- `--delete`：删除目标端多余文件
- **但已排除** `backend/.env`、`backend/.venv`、`node_modules`、`/staging`
- 目标为 `$STAGE`（`/opt/nuotao-ai-os/staging`）

**风险修正**：**Medium**（原报告 High）
- `--exclude backend/.env` 已保护关键凭据
- 仍需路径校验（`$STAGE` 若为空 → `--delete` 可能误删）

**建议**：增加 `$STAGE` 非空校验 + `--dry-run` 预检

---

### 发现 2：从历史备份提取 DATABASE_URL（L191、L231-240）

```yaml
# L191（诊断）
            ls -la /opt/nuotao-ai-os/backups/pre_deploy_*/backend.env 2>/dev/null

# L231-240（提取 + 测试）
            for BAK in $(ls -tr /opt/nuotao-ai-os/backups/pre_deploy_*/backend.env 2>/dev/null); do
              V=$(grep '^DATABASE_URL=' "$BAK" 2>/dev/null | head -1 | cut -d'=' -f2-)
              [ -z "$V" ] && continue
              DB_USER=$(echo "$V" | sed -E 's#^[^:]+://([^:]+):.*#\1#')
              DB_PW=$(echo "$V" | sed -E 's#^[^:]+://[^:]+:([^@]+)@.*#\1#')
              [ -z "$DB_PW" ] && continue
              if /opt/nuotao-ai-os/backend/.venv/bin/python -c "import asyncio,asyncpg; asyncio.run(asyncpg.connect(...,password='$DB_PW',...))" ...; then
                DB_VAL="$V"
```

**精确行号**：L191、L231-240

**Critical 分析**：
1. 遍历所有 `backups/pre_deploy_*/backend.env`
2. **提取明文密码**（`DB_PW=$(echo "$V" | sed ...)`）
3. **尝试连接数据库**（验证密码有效性）
4. 若成功 → 用该旧密码作为 `DB_VAL`

**凭据暴露面**：
- 密码在**内存变量**中（`DB_PW`）
- 可能出现在**进程列表**（`python -c "...password='$DB_PW'..."`）→ `ps aux` 可见
- 若连接失败，错误信息可能包含密码
- **历史备份中可能包含已轮换的旧密码**

**风险**：**Critical**

**建议**：删除该逻辑（密码轮换走 Runbook，不从备份恢复）

---

### 发现 3：`find / -name psql`（L282、L300）

```yaml
# L282
              echo "[hotfix] diag psql: $(find / -name psql -type f 2>/dev/null | head -3 | tr '\n' ' ')"

# L300
                PSQL=$(find / -name psql -type f 2>/dev/null | head -1)
```

**精确行号**：L282、L300

**分析**：
- 全盘搜索 `psql` 二进制
- 性能影响（`/` 遍历）
- 可能暴露系统结构

**风险**：**Medium**

**建议**：限定路径（`/usr/bin/psql`、`/usr/lib/postgresql/*/bin/psql`）

---

### 发现 4：`ALTER USER`（L288、L291、L303）

```yaml
# L288
                if docker exec -u postgres "$PGC" psql -c "ALTER USER nuotao WITH PASSWORD '$NEWPW';" 2>/dev/null; then

# L291
                elif docker exec "$PGC" psql -U postgres -c "ALTER USER nuotao WITH PASSWORD '$NEWPW';" 2>/dev/null; then

# L303
                  if su - postgres -c "$PSQL -c \"ALTER USER nuotao WITH PASSWORD '$NEWPW';\"" 2>/dev/null; then
```

**精确行号**：L288、L291、L303（**3 处**）

**分析**：
- 3 种方法尝试修改密码（docker exec -u postgres / docker exec / su postgres）
- 无审批门禁（`hotfix-env` 无 `needs`/`environment`）
- 无备份确认
- 无回滚方案

**风险**：**Critical**

---

### 发现 5：`systemctl restart`（L549、L570、L625）

**精确行号**：L549、L570、L625（**3 处**）

**分析**：
- 3 处重启 backend
- 其中 L549 在 `deploy-production`（有 `environment: production`，但**无 required reviewers**）

**风险**：**Critical**

---

## 三、新发现的 Critical（原报告遗漏）

### 发现 6：密码明文写入日志（L279-280）

```yaml
# L278-280
            if [ -z "$DB_VAL" ]; then
              NEWPW="Nuotao_$(openssl rand -hex 12 2>/dev/null || date +%s)"
              echo "[hotfix] attempting to RESET nuotao password (NEWPW=$NEWPW)..."
```

**精确行号**：L279-280

**Critical 分析**：
1. **L279**：`NEWPW="Nuotao_$(openssl rand -hex 12)"` → **弱密码生成**
   - 固定前缀 `Nuotao_`
   - 12 hex = 48 bits 熵（低）
   - 若 `openssl` 不可用 → `date +%s`（**极弱**）
2. **L280**：`echo "... (NEWPW=$NEWPW)..."` → **密码明文写入日志**
   - GitHub Actions 日志（公开仓库可见）
   - 服务器日志
   - 任何能读日志的人可见

**风险**：**Critical**（比原报告的 ALTER USER 更严重）

**建议**：立即删除 L280 的密码输出；L279 改为强密码生成

---

### 发现 7：`git reset --hard origin/...`（L91）

```yaml
# L91
            git reset --hard origin/${{ github.ref_name }}
```

**分析**：
- 在 staging 目录执行 `git reset --hard`
- 会**丢弃本地修改**

**风险**：**Medium**（仅 staging）

---

## 四、凭据暴露面汇总

| 位置 | 凭据 | 暴露方式 | 风险 |
|---|---|---|---|
| L231-240 | 历史备份 DATABASE_URL 密码 | 内存变量 + 进程列表 + 错误信息 | **Critical** |
| L280 | 新生成的密码 | **GitHub Actions 日志（公开）** | **Critical** |
| L288/291/303 | 新密码 | 命令行参数（`ps` 可见） | **Critical** |
| L191 | 备份文件列表 | 日志 | Low |
| L396 | `.env.env.production.bak` | 文件读取 | Medium |

---

## 五、路径安全分析

| 路径 | 用途 | 校验 | 风险 |
|---|---|---|---|
| `$STAGE`（`/opt/nuotao-ai-os/staging`） | rsync 目标 | **无** | Medium |
| `/opt/nuotao-ai-os/backups/pre_deploy_*/backend.env` | 凭据读取 | 无 | **Critical** |
| `/opt/nuotao-ai-os/backend/.env` | 环境配置 | 有 `--exclude` | Medium |
| `/opt/nuotao-ai-os/.env` | 根配置 | 无 | Medium |

---

## 六、实际执行路径

```
push to main
  ├─ ci-gate（无副作用）
  ├─ stage-validate (needs: ci-gate)
  │    └─ L91-96: git reset + rsync -a --delete → staging
  ├─ hotfix-env（无 needs / 无 environment）
  │    ├─ L191: ls 备份
  │    ├─ L231-240: 遍历备份提取密码 + 尝试连接
  │    ├─ L279-280: 生成弱密码 + **明文输出日志**
  │    ├─ L282/300: find / -name psql
  │    └─ L288/291/303: ALTER USER
  └─ deploy-production (needs: [ci-gate, stage-validate], environment: production)
       ├─ L549/570/625: systemctl restart
       └─ rsync + nginx
```

---

## 七、风险等级修正

| # | 发现 | 原等级 | 修正 | 理由 |
|---|---|---|---|---|
| 1 | rsync -a --delete | High | **Medium** | 已排除 .env/.venv |
| 2 | 历史备份提取密码 | Critical | **Critical** | 确认 |
| 3 | find / -name psql | Medium | **Medium** | 确认 |
| 4 | ALTER USER ×3 | Critical | **Critical** | 确认 |
| 5 | systemctl restart ×3 | Critical | **Critical** | 确认 |
| 6 | **密码明文日志（L280）** | 未发现 | **Critical** | **新增** |
| 7 | **弱密码生成（L279）** | 未发现 | **Critical** | **新增** |
| 8 | git reset --hard | 未发现 | **Medium** | **新增** |

**Critical 总数：5 项**（原报告 3 项 + 新增 2 项）

---

## 八、未完成

- 四个 Critical Workflow 的逐行审计（R7-2）
- ~50 个 High Workflow 的分批审计（R7-3）
- B1 精确数量对账（R7-4）

## 九、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未执行任何生产操作
