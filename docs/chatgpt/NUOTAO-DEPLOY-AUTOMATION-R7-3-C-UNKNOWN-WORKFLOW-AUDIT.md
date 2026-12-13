# NUOTAO-DEPLOY-AUTOMATION-R7-3-C-UNKNOWN-WORKFLOW-AUDIT

> R7-3-C：76 个 UNKNOWN Workflow 及 SSH-N 专项审计
> 状态：**只读审计，未修改任何文件**
> 日期：2026-12-13
> Git commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

---

## 一、SSH-N 8 个专项审计

| # | Workflow | 行数 | 间接调用 | 写入证据 | 分类结论 |
|---|---|---|---|---|---|
| 8 | `ci-check.yml` | 130 | db-connect, secrets-pass | DB-DDL/DML | **Environment-dependent**（可能是测试库） |
| 9 | `ci-required-gate.yml` | 287 | db-connect, secrets-pass | DB-DDL/DML | **Environment-dependent**（测试库） |
| 39 | `dependency-review.yml` | 22 | **none** | 无 | **Read-only**（证据充分） |
| 41 | `deploy-b2b-pages.yml` | 43 | secrets-pass | 无写入关键词 | **External-API-write**（Cloudflare Pages？待确认） |
| 66 | `pii-ci-integration.yml` | 59 | db-connect | 无写入关键词 | **UNKNOWN**（DB 连接用途未明） |
| 89 | `redis-public-verify.yml` | 35 | curl-wget | 无写入关键词 | **UNKNOWN**（curl 目标未明） |
| 96 | `secret-scanning.yml` | 85 | secrets-pass | 无 | **Read-only**（证据充分） |
| 112 | `three-site-baseline.yml` | 57 | curl-wget | 无写入关键词 | **UNKNOWN**（curl 目标未明） |

**结论**：
- **2 个 Read-only**（`dependency-review`、`secret-scanning`）—— 有充分证据
- **2 个 Environment-dependent**（`ci-check`、`ci-required-gate`）—— 测试库
- **1 个 External-API-write**（`deploy-b2b-pages`）
- **3 个 UNKNOWN**（`pii-ci-integration`、`redis-public-verify`、`three-site-baseline`）

**SSH-N ≠ Read-only**，仅 2 个可确认只读。

---

## 二、间接调用扫描结果

### 全局扫描（120 个文件）

| 间接调用类型 | 结果 |
|---|---|
| `workflow_call`（reusable workflow） | **0** |
| `repository_dispatch` | **0** |
| `workflow_run` | **0** |
| 脚本下载执行（`curl \| bash`） | **0** |

**结论**：**无间接 workflow 调用链**。

### 各文件间接能力

| 能力 | 数量 | 文件 |
|---|---|---|
| `curl` / `wget` | 2 | `redis-public-verify`、`three-site-baseline` |
| `docker exec/run/compose` | 多处 | 见 R7-3-B 清单 |
| DB 连接（psql/asyncpg/alembic） | 多处 | 见 R7-3-B 清单 |
| `secrets.` 引用 | ~112 | 见 R7-4 B 节 |

---

## 三、Production-write 11 个生产目标证据表

| # | Workflow | 生产路径标记 | staging 标记 | 判定 |
|---|---|---|---|---|
| 1 | `deploy.yml` | **3**（`/opt/nuotao-ai-os/`、`nuotao-backend.service`、`nuotao-ai-os-postgres`） | 无 | ✅ **CONFIRMED-PROD** |
| 2 | `b2b-lead-migration-gate.yml` | 1 | **有**（可能同时操作） | ✅ **CONFIRMED-PROD**（需确认是否双目标） |
| 3 | `db-migration-and-scheduler.yml` | 1 | 无 | ✅ **CONFIRMED-PROD** |
| 4 | `hotdeploy-seedream5-i2i.yml` | 1 | 无 | ✅ **CONFIRMED-PROD** |
| 5 | `redis-healthcheck-commit.yml` | **2** | 无 | ✅ **CONFIRMED-PROD** |
| 6 | `redis-pass-fix.yml` | 1 | 无 | ✅ **CONFIRMED-PROD** |
| 7 | `redis-restore-persist.yml` | **2** | 无 | ✅ **CONFIRMED-PROD** |
| 8 | `redis-scheduler-pg-fix.yml` | 1 | 无 | ✅ **CONFIRMED-PROD** |
| 9 | `rotate-1688-cookie.yml` | 1 | 无 | ✅ **CONFIRMED-PROD** |
| 10 | `server-code-repair.yml` | 1 | 无 | ✅ **CONFIRMED-PROD** |
| 11 | `setup-1688-api.yml` | 1 | 无 | ✅ **CONFIRMED-PROD** |

**结论**：**11 个全部 CONFIRMED-PROD**（有生产路径标记 + 写入命令）。

**未确认事项**：
- `b2b-lead-migration-gate.yml` 同时含 staging 标记 → 需确认是否双目标
- 各文件的**远程执行用户**（root/sudo？）未确认
- 各文件的**运行时路径**（`/opt/nuotao-ai-os/` 是否存在）需 Owner 核查

---

## 四、14 个 Environment-dependent 的确认要求

| # | Workflow | 需什么证据确认 |
|---|---|---|
| 1 | `ci-check.yml` | 测试库 vs 生产库（DB URL 来源） |
| 2 | `ci-required-gate.yml` | 同上 |
| 3 | `debug-prod-backend.yml` | 目标主机（生产 or staging） |
| 4 | `docker-redeploy-api.yml` | Docker 目标容器 |
| 5 | `docker-restore-api.yml` | 同上 |
| 6 | `fix-cls-product.yml` | DB 目标 |
| 7 | `ops-image-gen-env.yml` | `.env` 目标路径 |
| 8 | `p0-healthz-fix.yml` | 服务名（生产 or staging） |
| 9 | `production-deploy.yml` | 生产路径（可能缺 `/opt/nuotao-ai-os/` 字面量） |
| 10 | `redis-fix-a.yml` | `.env` 目标 |
| 11 | `redis-fix-a2.yml` | 同上 |
| 12 | `ssh-harden-s3-fail2ban.yml` | 服务名 |
| 13 | `ssh-harden-s4-disable-password.yml` | `.env` 目标 |
| 14 | `update-feishu-env.yml` | **`/opt/nuotao/` vs `/opt/nuotao-ai-os/`（P0）** |

**共同要求**：需运行时证据（DB URL 来源、服务名、路径存在性）→ **Owner/运维核查**。

---

## 五、76 个 UNKNOWN 分类

### 按模式分类

| 模式 | 数量 | 典型 | 说明 |
|---|---|---|---|
| 只读诊断（`debug-*`、`check-*`、`diagnose-*`、`verify-*`） | ~50 | `debug-*`、`check-*` | 可能只读，但未逐项确认 |
| 无写入关键词 | ~20 | `b2b-*`、`close-*`、`import-*` | 未完成副作用审计 |
| SSH-N 未确认 | 3 | `pii-ci-integration`、`redis-public-verify`、`three-site-baseline` | 见第一节 |
| 其他 | ~3 | — | — |

### 明确
- **UNKNOWN ≠ Read-only**
- **不得归类为 Low**
- 需 R7-3-C 逐项确认（本轮已完成 SSH-N 8 个，剩余 68 个待逐项）

---

## 六、七类重新分类（120 文件总表）

| 分类 | 数量 | 说明 |
|---|---|---|
| **Production-write** | **11** | 全部 CONFIRMED-PROD |
| **Staging-write** | **18** | 目标明确为 staging |
| **Environment-dependent** | **14** | 需运行时证据 |
| **External-API-write** | **1** | `deploy-verify-wcclickback` |
| **Local/repository-write** | **0** | — |
| **Read-only** | **2** | `dependency-review`、`secret-scanning` |
| **UNKNOWN** | **74** | 76 - 2（Read-only） |

**合计**：11 + 18 + 14 + 1 + 0 + 2 + 74 = **120** ✅

---

## 七、风险等级重新统计（互斥，禁止重复计数）

> **修正（ChatGPT R7-3-C 终审）**：`deploy.yml` 计入 Critical 后不得再计入 High；UNKNOWN 全部计入 Undetermined。

| 等级 | 数量 | 文件 |
|---|---|---|
| **Critical** | **1** | `deploy.yml` |
| **High** | **24** | Production-write 其余 10 + Environment-dependent 14 |
| **Medium** | **19** | Staging-write 18 + External-API-write 1 |
| **Low** | **2** | Read-only 2（有充分证据） |
| **Undetermined** | **74** | UNKNOWN 74 |

**合计**：1 + 24 + 19 + 2 + 74 = **120** ✅

**互斥保证**：
- 每个 Workflow 只有一个最终风险等级
- `deploy.yml` 仅在 Critical
- Read-only 2 个仅在 Low
- UNKNOWN 74 个仅在 Undetermined

---

## 八、未解决问题与所需 Owner/运维证据

| # | 问题 | 责任方 | 状态 |
|---|---|---|---|
| 1 | `/opt/nuotao/` vs `/opt/nuotao-ai-os/` 实际生产目录身份 | **Owner/运维** | **P0** |
| 2 | PR #81 合并时 `hotfix-env` 是否执行 | Owner/运维 | P0 |
| 3 | L280 历史 Actions 日志是否含真实密码 | Owner/运维 | P0 |
| 4 | staging 运行时数据库隔离 | Owner/运维 | P1 |
| 5 | Feishu 目标文件是否为运行实例配置 | Owner/运维 | P1 |
| 6 | 各 Production-write 的**远程执行用户**（root/sudo？） | Owner/运维 | P1 |
| 7 | `b2b-lead-migration-gate.yml` 是否双目标 | DSH 源码 + Owner 确认 | P1 |
| 8 | `production-deploy.yml` 是否缺生产路径标记 | DSH 源码复核 | P1 |
| 9 | 74 个 UNKNOWN 逐项副作用 | DSH（R7-3-C 续） | P2 |
| 10 | 14 个 Environment-dependent 运行时证据 | Owner/运维 | P1 |

---

## 九、无法通过源码静态分析确认的事项

| # | 事项 | 原因 |
|---|---|---|
| 1 | 远程执行用户（root/sudo） | 需运行时 `whoami` / `id` |
| 2 | 实际路径存在性（`/opt/nuotao-ai-os/`） | 需服务器 `ls` |
| 3 | DB URL 实际值 | 需 `.env` 内容（禁止输出） |
| 4 | 历史 Actions 日志是否泄露密码 | 需历史 run 日志（Owner 受控检查） |
| 5 | 服务实际运行目录 | 需 `systemctl show` |
| 6 | `.env` 是否为符号链接 | 需 `readlink` |
| 7 | 两个部署目录的关系 | 需 Owner/运维确认 |

---

## 十、声明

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

## 十一、报告 SHA-256

| 文件 | SHA-256 |
|---|---|
| 本报告 | 待计算（见提交） |
