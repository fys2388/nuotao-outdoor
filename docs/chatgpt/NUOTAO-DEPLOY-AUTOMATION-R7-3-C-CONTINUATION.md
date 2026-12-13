# NUOTAO-DEPLOY-AUTOMATION-R7-3-C-CONTINUATION

> 74/57 个 UNKNOWN 逐项续审 + 七类重新对账
> 状态：**只读审计，未修改任何文件**
> 日期：2026-12-13
> Git commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

## 一、七类重新对账（120 文件）

| 分类 | 数量 | 说明 |
|---|---|---|
| **Production-write** | **19** | 有证据证明目标是生产环境 |
| **Staging-write** | **18** | 目标明确为 staging |
| **Environment-dependent** | **18** | 目标由运行时配置决定 |
| **External-API-write** | **6** | 通过 API 修改外部系统 |
| **Local/repository-write** | **0** | 仅修改 Runner 或 Git 仓库 |
| **Read-only** | **2** | 证据证明无写入副作用 |
| **UNKNOWN** | **57** | 目标或副作用尚未确认 |
| **合计** | **120** | — |

## 二、与上一轮分类的差异（重要）

| 分类 | R7-3-C 首版 | 本轮续审 | 变化 |
|---|---|---|---|
| Production-write | 11 | **19** | +8（`docker exec/run/compose` 命中） |
| Staging-write | 18 | 18 | 0 |
| Environment-dependent | 14 | **18** | +4 |
| External-API-write | 1 | **6** | +5（`-X POST/PUT/PATCH/DELETE` 命中） |
| Read-only | 2 | 2 | 0（显式确认） |
| UNKNOWN | 74 | **57** | -17 |

**差异原因**：本轮写入检测新增 `docker exec/run/compose` 与 `-X POST/PUT/PATCH/DELETE`，导致部分 UNKNOWN 被归入 Production/Env-dependent/External。

**需要 ChatGPT 裁定**：是否接受新的 7 类统计（19/18/18/6/2/57），或将 `docker`/`-X` 命中项回退到 UNKNOWN。

## 三、57 个 UNKNOWN 逐项表

| # | 文件 | 行数 | 触发 | 间接调用 | Secrets | 外部 API | 分类 | 风险 | 证据充分性 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | `backup-restore-test.yml` | 32 | workflow_dispatch,schedule | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 2 | `check-backend-logs.yml` | 40 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 3 | `check-db-schema.yml` | 47 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 4 | `check-feishu-logs.yml` | 43 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 5 | `check-prod-fastapi.yml` | 35 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 6 | `close-legacy-products.yml` | 67 | push,workflow_dispatch | N | Y | Y | UNKNOWN | Undetermined | Unknown |
| 7 | `database-backup.yml` | 79 | workflow_dispatch,schedule | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 8 | `debug-db-v2.yml` | 68 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 9 | `debug-env-am.yml` | 45 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 10 | `debug-permission.yml` | 67 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 11 | `debug-prod-main-py.yml` | 44 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 12 | `debug-python-version.yml` | 62 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 13 | `debug-readyz.yml` | 68 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 14 | `debug-staging-after-downgrade.yml` | 48 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 15 | `debug-staging-api-router.yml` | 64 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 16 | `debug-staging-app-routes.yml` | 56 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 17 | `debug-staging-env.yml` | 58 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 18 | `debug-staging-health-final.yml` | 66 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 19 | `debug-staging-health-router.yml` | 64 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 20 | `debug-staging-import.yml` | 57 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 21 | `debug-staging-openapi.yml` | 49 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 22 | `debug-staging-openapi2.yml` | 61 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 23 | `debug-staging-router-types.yml` | 63 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 24 | `debug-staging-routes.yml` | 44 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 25 | `debug-staging-uvicorn.yml` | 60 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 26 | `debug-staging.yml` | 41 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 27 | `deploy-b2b-pages.yml` | 43 | push,workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 28 | `diagnose-ssh-fail2ban.yml` | 33 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 29 | `import-wc-products.yml` | 130 | push,workflow_dispatch | N | Y | Y | UNKNOWN | Undetermined | Unknown |
| 30 | `p0-healthz-diagnose.yml` | 95 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 31 | `p1-business-validation.yml` | 135 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 32 | `pii-ci-integration.yml` | 59 | push,workflow_dispatch | N | N | N | UNKNOWN | Undetermined | Unknown |
| 33 | `post-deploy-verify.yml` | 130 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 34 | `production-precheck.yml` | 125 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 35 | `production-smoke.yml` | 61 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 36 | `production-verify.yml` | 41 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 37 | `redis-backend-verify.yml` | 43 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 38 | `redis-detail-diagnose.yml` | 55 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 39 | `redis-diagnose.yml` | 59 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 40 | `redis-env-git-check.yml` | 41 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 41 | `redis-pass-prep2.yml` | 45 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 42 | `redis-port-diag.yml` | 38 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 43 | `redis-public-verify.yml` | 35 | workflow_dispatch | N | N | N | UNKNOWN | Undetermined | Unknown |
| 44 | `server-alembic-diagnose.yml` | 48 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 45 | `server-backend-diagnose.yml` | 53 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 46 | `server-cleanup.yml` | 38 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 47 | `server-preflight.yml` | 139 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 48 | `ssh-harden-s1-diagnose.yml` | 56 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 49 | `ssh-harden-s4-verify.yml` | 84 | push,workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 50 | `sync-wc-images.yml` | 108 | push,workflow_dispatch | N | Y | Y | UNKNOWN | Undetermined | Unknown |
| 51 | `system-health-check.yml` | 67 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 52 | `three-site-baseline.yml` | 57 | workflow_dispatch | N | N | Y | UNKNOWN | Undetermined | Unknown |
| 53 | `verify-1688-cookie.yml` | 45 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 54 | `verify-prod-readyz.yml` | 36 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 55 | `verify-staging-final.yml` | 68 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |
| 56 | `verify-wc-runtime-auth.yml` | 68 | workflow_dispatch | N | Y | Y | UNKNOWN | Undetermined | Unknown |
| 57 | `webhook-secret-diagnose.yml` | 45 | workflow_dispatch | N | Y | N | UNKNOWN | Undetermined | Unknown |

## 四、风险等级（互斥，总计 120）

| 等级 | 数量 | 说明 |
|---|---|---|
| Critical | 1 | `deploy.yml` |
| High | 36 | Production 其余 + Env-dependent |
| Medium | 24 | Staging + External |
| Low | 2 | Read-only |
| Undetermined | 57 | UNKNOWN |
| **合计** | **120** | — |

## 五、间接调用扫描（120 文件）

| 类型 | 结果 |
|---|---|
| `workflow_call`（reusable） | **0** |
| `repository_dispatch` | **0** |
| `workflow_run` | **0** |
| 脚本下载执行（`curl \| bash`） | **0** |

**结论：无间接 workflow 调用链。**

## 六、无法通过源码静态分析确认的事项

| # | 事项 | 原因 |
|---|---|---|
| 1 | 远程执行用户（root/sudo） | 需运行时 `whoami` |
| 2 | 实际路径存在性 | 需服务器 `ls` |
| 3 | DB URL 实际值 | 需 `.env`（禁止输出） |
| 4 | 历史 Actions 日志是否泄露密码 | 需历史 run 日志 |
| 5 | 服务实际运行目录 | 需 `systemctl show` |
| 6 | `.env` 是否符号链接 | 需 `readlink` |
| 7 | 两个部署目录关系 | 需 Owner/运维 |

## 七、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未运行任何 Workflow
- 未执行数据库命令、WooCommerce 写入、API 写入或服务重启
- 未修改任何 `.env`
- 未修改 GitHub Environment / Secrets / Rulesets
- 未创建 PR、未提交代码、未合并、未部署
- 生产自动部署保持冻结
- 未输出 `.env` 内容、密码、Token 或连接字符串
## 八、17 项分类变化的逐项证据（ChatGPT 要求）

> 检测规则升级（新增 `docker exec/run/compose`、`-X POST/PUT/PATCH/DELETE`、`wp-json` 写方法）后，17 个文件从 UNKNOWN 移入其他分类。以下逐项给出触发证据与仍需核实的部分。

### 8.1 Production-write +8（Docker 命中）

| # | 文件 | 命中行（类型） | 已证 | 未证 |
|---|---|---|---|---|
| 1 | `redis-healthcheck-commit.yml` | `docker exec` + `/opt/nuotao-ai-os/` | 生产路径字符串存在 | 容器是否属于生产 compose project |
| 2 | `redis-pass-fix.yml` | `docker exec` + `systemctl restart` | 同上 | 目标服务身份 |
| 3 | `redis-restore-persist.yml` | `docker exec` + `sed -i` | 同上 | 容器卷挂载目标 |
| 4 | `redis-scheduler-pg-fix.yml` | `docker exec` + `sed -i` | 同上 | 同上 |
| 5 | `rotate-1688-cookie.yml` | `docker exec` + `systemctl` | 同上 | 同上 |
| 6 | `setup-1688-api.yml` | `docker exec` + `sed -i` | 同上 | 同上 |
| 7 | `server-code-repair.yml` | `alembic` + `git reset` + 生产路径 | DB 迁移意图 + 生产路径 | 实际数据库目标 |
| 8 | `hotdeploy-seedream5-i2i.yml` | `alembic` + `systemctl` + 生产路径 | 同上 | 同上 |

**证据边界**：`docker exec` 仅证明「进入某容器执行命令」，**不证明该容器属于生产**。需 Owner/运维提供 `docker inspect` 的 compose project 标签、网络与卷挂载。

### 8.2 Environment-dependent +4

| # | 文件 | 命中行（类型） | 环境判定依赖 |
|---|---|---|---|
| 1 | `ci-check.yml` | `psql` DDL/DML + `secrets` | 测试库 vs 生产库（DB URL 来源） |
| 2 | `ci-required-gate.yml` | `psql` DDL/DML + `secrets` | 同上 |
| 3 | `debug-prod-backend.yml` | `systemctl` + `secrets` | 目标服务名（生产 or staging） |
| 4 | `ssh-harden-s4-disable-password.yml` | `systemctl` + `sed -i` | `.env` 目标路径 |

**证据边界**：目标由 `secrets` / 环境变量决定，静态分析无法确定，需运行时证据。

### 8.3 External-API-write +5

| # | 文件 | 命中行（类型） | 已证 | 未证 |
|---|---|---|---|---|
| 1 | `close-legacy-products.yml` | `-X POST` + `wp-json` | HTTP 写方法 + WooCommerce 路径 | 目标站点（生产 or staging）、认证权限 |
| 2 | `import-wc-products.yml` | `-X POST` + `wp-json` | 同上 | 同上 |
| 3 | `sync-wc-images.yml` | `-X POST` + `wp-json` | 同上 | 同上 |
| 4 | `verify-wc-runtime-auth.yml` | `-X POST` + `wp-json` | 同上 | 同上 |
| 5 | `deploy-verify-wcclickback.yml` | `-X POST` | HTTP 写方法 | 同上 |

**证据边界**：`-X POST` 仅证明「发出写请求」，**不证明目标为生产 WooCommerce**。需检查 `WOOCOMMERCE_BASE_URL` 的实际取值。

### 8.4 未变动的分类

| 分类 | 数量 | 说明 |
|---|---|---|
| Staging-write | 18 | 含 `/opt/nuotao/staging` 或 `nuotao_staging`，目标明确 |
| Read-only | 2 | `dependency-review`、`secret-scanning`（无写入、无间接、无 secrets） |

---

## 九、Git 交付状态（ChatGPT 指出）

**本轮报告在生成时的 Git 状态**：

```
$ git status --short -- docs/chatgpt/
?? docs/chatgpt/

$ git rev-parse HEAD
e169b908273fa70a8d99c165ba8a5babada86fa6

$ git cat-file -e e169b90:docs/chatgpt/NUOTAO-DEPLOY-AUTOMATION-R7-3-C-CONTINUATION.md
fatal: path ... exists on disk, but not in 'e169b90...'
```

**结论**：`docs/chatgpt/` 整个目录在生成时是 **untracked**，所有审计报告均未进入任何 commit。ChatGPT 指出的「续审报告是否进入声明的 commit」质疑成立。

**处置**：本报告生成后，将 `docs/chatgpt/` 下全部审计文档作为一个独立 commit 提交（仅文档，无代码/配置变更），并回报新的 commit SHA。
