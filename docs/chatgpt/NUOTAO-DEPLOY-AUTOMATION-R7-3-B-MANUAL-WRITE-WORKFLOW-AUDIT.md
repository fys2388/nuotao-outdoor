# NUOTAO-DEPLOY-AUTOMATION-R7-3-B-MANUAL-WRITE-WORKFLOW-AUDIT

> R7-3-B：人工触发及远程写入 Workflow 审计
> 状态：**只读审计，未修改任何文件**
> 日期：2026-12-13
> Git commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

---

## 一、7 类写入目标分类（120 文件全量）

| 分类 | 数量 | 说明 |
|---|---|---|
| **Production-write** | **11** | 有证据证明目标是生产环境 |
| **Staging-write** | **18** | 目标明确为 staging |
| **Environment-dependent** | **14** | 目标由运行时配置决定，尚未确认 |
| **External-API-write** | **1** | 通过 API 修改外部系统 |
| **Local/repository-write** | **0** | 仅修改 Runner 或 Git 仓库 |
| **Read-only** | **0** | 证据证明无写入副作用 |
| **UNKNOWN** | **76** | 目标或副作用尚未确认 |

**合计**：11 + 18 + 14 + 1 + 0 + 0 + 76 = **120** ✅

---

## 二、Production-write（11 个，需优先审计）

| # | Workflow | 行数 | 写入类型 | 审批 |
|---|---|---|---|---|
| 1 | `deploy.yml` | 656 | rsync/ALTER/restart | **无** |
| 2 | `b2b-lead-migration-gate.yml` | 334 | DB-migration + git | 无 |
| 3 | `db-migration-and-scheduler.yml` | 220 | DB + service + sed-i | 无 |
| 4 | `hotdeploy-seedream5-i2i.yml` | 151 | DB + service + git | 无 |
| 5 | `redis-healthcheck-commit.yml` | 52 | sed-i | 无 |
| 6 | `redis-pass-fix.yml` | 96 | service + sed-i | 无 |
| 7 | `redis-restore-persist.yml` | 93 | sed-i | 无 |
| 8 | `redis-scheduler-pg-fix.yml` | 61 | sed-i + file-overwrite | 无 |
| 9 | `rotate-1688-cookie.yml` | 80 | service + sed-i | 无 |
| 10 | `server-code-repair.yml` | 84 | DB-migration + git | 无 |
| 11 | `setup-1688-api.yml` | 90 | service + sed-i | 无 |

**关键**：11 个 Production-write 全部**无有效审批门禁**。

**与 R7-3-A 的差异**：
- R7-3-A 只确认了 2 个（`deploy.yml`、`update-feishu-env.yml`）
- R7-3-B 通过路径匹配（`/opt/nuotao-ai-os/`、`nuotao-backend.service`、`nuotao-ai-os-postgres`）发现 **11 个**
- **`update-feishu-env.yml` 因路径 `/opt/nuotao/`（非 `/opt/nuotao-ai-os/`）被归为 Environment-dependent**（待 Owner 确认目录身份）

---

## 三、Staging-write（18 个）

| # | Workflow | 写入类型 |
|---|---|---|
| 1 | `staging-acceptance-v016.yml` | DB-migration + service |
| 2 | `debug-staging-final.yml` | service |
| 3 | `debug-staging-final2.yml` | service |
| 4 | `debug-staging-gunicorn.yml` | service |
| 5 | `debug-staging-port-process.yml` | service |
| 6 | `debug-staging-router-code.yml` | service |
| 7 | `debug-staging-trace.yml` | service |
| 8 | `enable-staging.yml` | DB + service + rsync + sed-i |
| 9 | `fix-staging-fastapi.yml` | service |
| 10 | `fix-staging-gunicorn-service.yml` | service |
| 11 | `fix-staging-port-final.yml` | service |
| 12 | `fix-staging-port.yml` | service |
| 13 | `fix-staging-pycache.yml` | service |
| 14 | `fix-staging-uvicorn.yml` | service |
| 15 | `fix-staging-venv.yml` | service |
| 16 | `fix-staging-workers.yml` | service + sed-i |
| 17 | `persistence-verification.yml` | DB-DDL/DML |
| 18 | `sync-staging-code.yml` | service + rsync-delete |

**目标隔离**：均含 `/opt/nuotao/staging` 或 `nuotao_staging` 或 `nuotao-backend-staging`。

**风险**：Medium（staging 隔离成立，但需确认运行时）

---

## 四、Environment-dependent（14 个）

| # | Workflow | 说明 |
|---|---|---|
| 1 | `ci-check.yml` | DB-DDL/DML（可能是测试库） |
| 2 | `ci-required-gate.yml` | DB-DDL/DML（测试库） |
| 3 | `debug-prod-backend.yml` | service（目标未知） |
| 4 | `docker-redeploy-api.yml` | rsync-delete + git |
| 5 | `docker-restore-api.yml` | rsync-delete |
| 6 | `fix-cls-product.yml` | DB-DDL/DML |
| 7 | `ops-image-gen-env.yml` | sed-i |
| 8 | `p0-healthz-fix.yml` | service |
| 9 | `production-deploy.yml` | DB + service + git |
| 10 | `redis-fix-a.yml` | sed-i |
| 11 | `redis-fix-a2.yml` | sed-i |
| 12 | `ssh-harden-s3-fail2ban.yml` | service |
| 13 | `ssh-harden-s4-disable-password.yml` | service + sed-i |
| 14 | `update-feishu-env.yml` | sed-i + restart（**路径待确认**） |

**风险**：High（可能生产写入，目标未确认）

---

## 五、External-API-write（1 个）

| # | Workflow | 说明 |
|---|---|---|
| 1 | `deploy-verify-wcclickback.yml` | WooCommerce API 写入 |

**风险**：High（外部系统写入）

---

## 六、UNKNOWN（76 个）

**包括**：
- 只读诊断类（`debug-*`、`check-*`、`diagnose-*`）
- 未命中写入关键词的文件
- 8 个 SSH-N（`ci-check`、`ci-required-gate`、`dependency-review`、`deploy-b2b-pages`、`pii-ci-integration`、`redis-public-verify`、`secret-scanning`、`three-site-baseline`）

**明确**：UNKNOWN ≠ Read-only，**不得归类为 Low**。

---

## 七、审批门禁状态（全量）

| 类别 | 数量 | 有效门禁 |
|---|---|---|
| Production-write | 11 | **0** |
| Staging-write | 18 | 0 |
| Environment-dependent | 14 | 0 |
| External-API-write | 1 | 0 |
| UNKNOWN | 76 | 0 |
| **总计** | **120** | **0 个有效门禁** |

**Environment 实际设置**：
```json
{"protection_rules":[],"can_admins_bypass":true,"deployment_branch_policy":null}
```

**门禁风险矩阵**：
| 风险 | 等级 | 优先级 |
|---|---|---|
| 无 required reviewers | Critical | P0 |
| **管理员可绕过** | **Critical** | **P0** |
| 无分支限制 | High | P1 |

---

## 八、已审计/未审计数量

| 项 | 数量 |
|---|---|
| 120 文件总数 | 120 |
| **已完成 7 类分类** | **120** |
| Production-write 详细审计 | 11 |
| Staging-write 分类确认 | 18 |
| Environment-dependent 分类确认 | 14 |
| External-API-write 分类确认 | 1 |
| UNKNOWN（待逐项审计） | 76 |

**明确**：分类 ≠ 详细审计。76 个 UNKNOWN 需 R7-3-C 逐项审计。

---

## 九、风险等级（provisional）

| 等级 | 数量 | 说明 |
|---|---|---|
| Critical | 1 | `deploy.yml` |
| High | 25 | Production-write 11 + Environment-dependent 14 |
| Medium | 19 | Staging-write 18 + External-API-write 1 |
| **未定级** | **76** | UNKNOWN，**不得标 Low** |

**合计**：1 + 25 + 19 + 76 = 121（含重叠）→ 需 R7-3-Final 精确对账

---

## 十、新发现的生产写入入口

**相比 R7-3-A 新增 9 个 Production-write**：
1. `b2b-lead-migration-gate.yml`
2. `db-migration-and-scheduler.yml`
3. `hotdeploy-seedream5-i2i.yml`
4. `redis-healthcheck-commit.yml`
5. `redis-pass-fix.yml`
6. `redis-restore-persist.yml`
7. `redis-scheduler-pg-fix.yml`
8. `rotate-1688-cookie.yml`
9. `server-code-repair.yml`
10. `setup-1688-api.yml`

（`deploy.yml` 已在 R7-3-A 确认）

---

## 十一、无审批的生产写入入口

**11 个 Production-write 全部无审批**：
- 触发方式：多为 `workflow_dispatch`（人工），但**人工触发 ≠ 已获授权**
- 无 `environment: production`
- 无 `required reviewers`
- `can_admins_bypass: true`

---

## 十二、Owner/运维并行任务（P0/P1）

| 优先级 | 事项 | 责任方 |
|---|---|---|
| **P0** | `/opt/nuotao/` 与 `/opt/nuotao-ai-os/` 实际生产目录身份 | Owner/运维 |
| **P0** | PR #81 合并时 hotfix-env 是否执行 | Owner/运维 |
| **P0** | L280 历史 Actions 日志是否包含真实密码 | Owner/运维 |
| P1 | staging 运行时数据库隔离 | Owner/运维 |
| P1 | Feishu Workflow 目标文件是否为运行实例配置 | Owner/运维 |

---

## 十三、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未运行任何 Workflow
- 未执行数据库命令、WooCommerce 写入、API 写入或服务重启
- 未修改任何 `.env`
- 未修改 GitHub Environment / Secrets / Rulesets
- 未创建 PR、未提交代码、未合并、未部署
- 生产自动部署保持冻结
- 未输出 `.env` 内容、密码、Token 或连接字符串

---

## 十四、报告 SHA-256

| 文件 | SHA-256 |
|---|---|
| 本报告 | 待计算（见提交） |
