# NUOTAO-DEPLOY-AUTOMATION-R7-3-A-PRODUCTION-WRITE-ENTRY-AUDIT

> R7-3-A：生产写入入口只读审计
> 状态：**只读审计，未修改任何文件**
> 日期：2026-12-13
> Git commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

---

## 一、生产写入入口总表

### 1.1 已详细审计（2 个）

| # | Workflow | 行数 | SHA-256 | 触发 | 写入 | 审批 | 风险 |
|---|---|---|---|---|---|---|---|
| 1 | `deploy.yml` | 656 | `972E2E4E...` | `push [main,master]`（**无限制**） | rsync/ALTER/restart | **无** | **Critical** |
| 2 | `update-feishu-env.yml` | 52 | `BC58AA7D...` | `push [自身文件]` | sed-i .env + restart | **无** | **High** |

### 1.2 扫描发现（49 个）

| # | Workflow | 行数 | 写入类型 |
|---|---|---|---|
| 3 | `b2b-lead-migration-gate.yml` | 334 | DB-migration, git-write |
| 4 | `check-backend-emergency.yml` | 31 | API-write |
| 5 | `ci-check.yml` | 130 | DB-DDL/DML |
| 6 | `ci-required-gate.yml` | 287 | DB-DDL/DML |
| 7 | `db-migration-and-scheduler.yml` | 220 | DB-migration, service, sed-i |
| 8 | `debug-prod-backend.yml` | 43 | service |
| 9 | `debug-staging-final.yml` | 48 | service |
| 10 | `debug-staging-final2.yml` | 87 | service |
| 11 | `debug-staging-gunicorn.yml` | 82 | service |
| 12 | `debug-staging-port-process.yml` | 84 | service |
| 13 | `debug-staging-router-code.yml` | 60 | service |
| 14 | `debug-staging-trace.yml` | 85 | service |
| 15 | `deploy-verify-wcclickback.yml` | 39 | service, API-write, git-write |
| 16 | `diagnose-wcclickback-500.yml` | 31 | API-write |
| 17 | `docker-redeploy-api.yml` | 123 | rsync-delete, git-write |
| 18 | `docker-restore-api.yml` | 92 | rsync-delete |
| 19 | `enable-staging.yml` | 120 | DB-DDL/DML, DB-migration, service, rsync-delete, sed-i |
| 20 | `fix-cls-product.yml` | 102 | DB-DDL/DML |
| 21 | `fix-staging-fastapi.yml` | 40 | service |
| 22 | `fix-staging-gunicorn-service.yml` | 96 | service |
| 23 | `fix-staging-port-final.yml` | 59 | service |
| 24 | `fix-staging-port.yml` | 59 | service |
| 25 | `fix-staging-pycache.yml` | 68 | service |
| 26 | `fix-staging-uvicorn.yml` | 97 | service |
| 27 | `fix-staging-venv.yml` | 98 | service |
| 28 | `fix-staging-workers.yml` | 66 | service, sed-i |
| 29 | `hotdeploy-seedream5-i2i.yml` | 151 | DB-migration, service, git-write |
| 30 | `ops-image-gen-env.yml` | 81 | sed-i |
| 31 | `p0-healthz-fix.yml` | 104 | service |
| 32 | `p1-batch-fill-activation.yml` | 115 | API-write |
| 33 | `persistence-verification.yml` | 316 | DB-DDL/DML |
| 34 | `production-deploy.yml` | 82 | DB-migration, service, git-write |
| 35 | `production-precheck.yml` | 125 | git-write |
| 36 | `redis-fix-a.yml` | 92 | sed-i |
| 37 | `redis-fix-a2.yml` | 77 | sed-i |
| 38 | `redis-healthcheck-commit.yml` | 52 | sed-i |
| 39 | `redis-pass-fix.yml` | 96 | service, sed-i |
| 40 | `redis-restore-persist.yml` | 93 | sed-i |
| 41 | `redis-scheduler-pg-fix.yml` | 61 | sed-i, file-overwrite |
| 42 | `rotate-1688-cookie.yml` | 80 | service, sed-i |
| 43 | `server-code-repair.yml` | 84 | DB-migration, git-write |
| 44 | `setup-1688-api.yml` | 90 | service, sed-i |
| 45 | `ssh-harden-s3-fail2ban.yml` | 63 | service |
| 46 | `ssh-harden-s4-disable-password.yml` | 108 | service, sed-i |
| 47 | `staging-acceptance-v016.yml` | 496 | DB-migration, service |
| 48 | `sync-staging-code.yml` | 58 | service, rsync-delete |
| 49 | `test-wcclickback-final.yml` | 39 | API-write |
| 50 | `webhook-endpoint-correct-test.yml` | 47 | API-write |
| 51 | `webhook-failclosed-prod-test.yml` | 64 | API-write |

---

## 二、分类统计

| 写入类型 | 数量 | 代表 |
|---|---|---|
| DB-migration（alembic） | 7 | `production-deploy`、`staging-acceptance-v016`、`db-migration-and-scheduler` |
| DB-DDL/DML（psql ALTER/UPDATE/INSERT） | 5 | `ci-check`、`ci-required-gate`、`persistence-verification` |
| service（systemctl restart/stop） | ~20 | `fix-staging-*`、`debug-staging-*`、`p0-healthz-fix` |
| sed-i（文件原地修改） | ~12 | `redis-*`、`ops-image-gen-env`、`rotate-1688-cookie` |
| API-write（POST/PUT/DELETE） | 7 | `webhook-*`、`test-wcclickback-final`、`p1-batch-fill-activation` |
| rsync-delete（删除式同步） | 4 | `docker-redeploy-api`、`docker-restore-api`、`sync-staging-code` |
| git-write（push/reset/checkout） | 7 | `b2b-lead-migration-gate`、`production-deploy`、`server-code-repair` |
| file-overwrite（`>/opt/` 或 `cp ... /opt/`） | 1 | `redis-scheduler-pg-fix` |

**总计**：51 个生产写入入口（2 个已详细审计 + 49 个新发现）

---

## 三、deploy.yml 复核（P0）

### 3.1 hotfix-env 是否能够无审批执行

**是**：
- `hotfix-env`（L171）无 `needs`、无 `environment`
- `push [main, master]` 无任何限制
- `workflow_dispatch` 也可触发

### 3.2 ALTER USER / 密码生成 / 明文日志 / 历史备份读取

| 项 | 行号 | 状态 |
|---|---|---|
| 历史备份提取 DATABASE_URL | L191、L231-240 | Critical |
| 弱密码生成（`date +%s` 回退） | L279 | Critical |
| **密码明文日志** | **L280** | **Critical** |
| ALTER USER ×3 | L288、L291、L303 | Critical |
| systemctl restart ×3 | L549、L570、L625 | Critical |

**未执行任何上述命令**。

### 3.3 systemctl restart 执行路径

- L549：`deploy-production`（`environment: production`，但 `protection_rules: []`）
- L570、L625：`deploy-production` 的后续步骤

**结论**：**无有效审批门禁**。

---

## 四、update-feishu-env.yml 复核（P0）

### 4.1 ENV_FILE 完整源码路径

```yaml
ENV_FILE=/opt/nuotao/backend/.env
```

### 4.2 是否修改生产运行实例实际读取的配置文件

**UNKNOWN**：
- 已知生产 backend 部署路径为 `/opt/nuotao-ai-os/backend/`（来自此前基础设施核查记录）
- Feishu Workflow 指向 `/opt/nuotao/backend/.env`（**不同**）

### 4.3 路径差异标记

| Workflow | ENV_FILE 路径 |
|---|---|
| `deploy.yml` | `/opt/nuotao-ai-os/backend/.env` |
| `update-feishu-env.yml` | `/opt/nuotao/backend/.env` |

**三种可能**：
1. `/opt/nuotao/` 是已废弃旧目录
2. 两个目录服务不同实例
3. **写入不被生产服务读取的文件**（修改看似成功但未生效）

**P0 要求**：未确认前，**禁止运行 `update-feishu-env.yml`，禁止修改任一目录的生产 `.env`**。

**未执行该 Workflow 或修改任一 `.env`**。

---

## 五、其他生产写入入口（49 个）

### 5.1 高风险（DB/服务/文件）

| # | Workflow | 写入 | 触发 | 审批 |
|---|---|---|---|---|
| 7 | `db-migration-and-scheduler` | DB-migration + service + sed-i | dispatch | 无 |
| 19 | `enable-staging` | DB + service + rsync-delete + sed-i | dispatch | 无 |
| 29 | `hotdeploy-seedream5-i2i` | DB-migration + service + git | dispatch | 无 |
| 34 | `production-deploy` | DB-migration + service + git | dispatch | 无 |
| 43 | `server-code-repair` | DB-migration + git | dispatch | 无 |
| 47 | `staging-acceptance-v016` | DB-migration + service | push（message 标记） | 无（staging 隔离） |

### 5.2 中风险（service/sed-i）

约 30 个 `fix-staging-*`、`debug-staging-*`、`redis-*`、`p0-healthz-fix` 等。

### 5.3 API 写入（7 个）

`check-backend-emergency`、`deploy-verify-wcclickback`、`diagnose-wcclickback-500`、`p1-batch-fill-activation`、`test-wcclickback-final`、`webhook-endpoint-correct-test`、`webhook-failclosed-prod-test`

---

## 六、审批门禁状态

| Workflow 类别 | 数量 | required reviewers |
|---|---|---|
| 已详细审计 | 2 | **无** |
| 新发现 | 49 | **无** |
| **总计** | **51** | **0 个有效门禁** |

**`production` Environment 实际设置**：
```json
{"protection_rules":[],"can_admins_bypass":true,"deployment_branch_policy":null}
```
→ **无 required reviewers、无分支限制、管理员可绕过**。

---

## 七、部署目录不一致影响分析

| 影响 | 说明 |
|---|---|
| **生产配置不生效** | Feishu 写入 `/opt/nuotao/backend/.env`，但生产服务读取 `/opt/nuotao-ai-os/backend/.env` |
| **误判为成功** | Workflow 显示成功，但实际配置未更新 |
| **双重维护** | 两套目录可能分别维护 |
| **潜在混乱** | 其他 Workflow 可能也指向不同目录 |

**P0 待 Owner/运维核查**。

---

## 八、风险矩阵

| 风险等级 | 数量 | 说明 |
|---|---|---|
| **Critical** | 1 | `deploy.yml`（5 项 Critical） |
| **High** | 6 | DB-migration + 生产写入（`db-migration-and-scheduler`、`enable-staging`、`hotdeploy-seedream5-i2i`、`production-deploy`、`server-code-repair`、`update-feishu-env`） |
| **Medium** | ~40 | service/sed-i/API-write（人工触发） |
| **SSH-N（待确认）** | 8 | 不预先赋予 Low |
| **未审计** | 69 | 120 - 51 |

---

## 九、UNKNOWN 及责任人

| # | UNKNOWN | 责任方 | 状态 |
|---|---|---|---|
| 1 | PR #81 合并时 hotfix-env 是否执行 | Owner/运维 | 待核查 |
| 2 | L280 历史日志是否暴露密码 | Owner/运维 | 待核查 |
| 3 | **生产目录身份**（`/opt/nuotao/` vs `/opt/nuotao-ai-os/`） | **Owner/运维** | **P0 待核查** |
| 4 | staging 运行时隔离 | Owner/运维 | 待核查 |
| 5 | Feishu 实际生产运行目录 | Owner/运维 | 待核查 |

---

## 十、Owner/运维只读命令清单（生产目录身份）

> **所有命令只读，不得输出 `.env` 内容、密码、Token、连接字符串**

```bash
# 1. systemd 服务配置
systemctl show nuotao-backend.service --property=FragmentPath,WorkingDirectory,EnvironmentFiles,ExecStart,User

# 2. 服务完整配置（脱敏后）
systemctl cat nuotao-backend.service

# 3. 两个目录的存在状态
ls -ld /opt/nuotao/ /opt/nuotao-ai-os/ 2>/dev/null
ls -ld /opt/nuotao/backend/ /opt/nuotao-ai-os/backend/ 2>/dev/null

# 4. 两个 .env 的存在与元数据（不输出内容）
ls -l /opt/nuotao/backend/.env /opt/nuotao-ai-os/backend/.env 2>/dev/null
stat -c '%n %F %a %U %G %y' /opt/nuotao/backend/.env /opt/nuotao-ai-os/backend/.env 2>/dev/null

# 5. 是否符号链接
readlink -f /opt/nuotao/backend/.env /opt/nuotao-ai-os/backend/.env 2>/dev/null

# 6. 两个目录的 Git 状态（不输出 .env）
cd /opt/nuotao && git rev-parse HEAD 2>/dev/null || echo "NOT_GIT"
cd /opt/nuotao-ai-os && git rev-parse HEAD 2>/dev/null || echo "NOT_GIT"

# 7. 进程实际工作目录
ls -l /proc/$(systemctl show -p MainPID --value nuotao-backend)/cwd 2>/dev/null
```

**判定**：
- 若 `EnvironmentFiles` 指向 `/opt/nuotao-ai-os/backend/.env` → Feishu Workflow 写错目录
- 若指向 `/opt/nuotao/backend/.env` → 需确认两套目录关系
- 若两目录都活跃 → 需确认组件划分

---

## 十一、已审计/未审计数量

| 项 | 数量 |
|---|---|
| 120 文件总数 | 120 |
| 已详细审计 | 2（`deploy.yml`、`update-feishu-env.yml`） |
| 新发现生产写入入口 | 49 |
| **已审计生产写入入口** | **51** |
| 未审计（无写入关键词） | 69 |
| **合计** | **120** |

---

## 十二、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未运行任何 Workflow
- 未执行数据库命令、服务重启、密码轮换或文件同步
- 未修改 GitHub Environment / Secrets / Rulesets
- 未创建 PR、未提交代码、未合并
- 生产自动部署保持冻结
- 未输出 `.env` 内容、密码、Token 或连接字符串

---

## 十三、报告 SHA-256

| 文件 | SHA-256 |
|---|---|
| 本报告 | 待计算（见提交） |
