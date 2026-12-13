# NUOTAO-DEPLOY-AUTOMATION-R7-3-FINAL

> 120 个 Workflow 最终基线：七类分类 + 风险等级 + 环境证据等级
> 状态：**只读审计，未修改任何代码/配置**
> 日期：2026-12-13
> Git commit（生成时）：`0eaa26fddc7a22977aeca587e2362c51dd32d89a`
> 父 commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

## 一、环境证据等级定义（ChatGPT）

| 等级 | 定义 | 可证明 | 不可证明 |
|---|---|---|---|
| **E1** | 仅命令或路径字符串证据 | 代码中存在该路径/命令 | 该路径/命令是否作用于生产 |
| **E2** | 源码配置和目标 URL 证据 | 配置项与 URL 存在 | URL 指向生产还是 staging |
| **E3** | 容器、服务、数据库等目标关联证据 | 命令与某容器/服务/库关联 | 该资源属于生产环境 |
| **E4** | 运行时核验 | 运行时事实 | — |
| **E0** | 无证据 | — | — |

**本轮全部审计的最高等级为 E3，无任何 E4。**

## 二、七类统计（120 文件）

| 分类 | 数量 | 风险等级 | 环境证据等级 |
|---|---|---|---|
| **Production-write** | **19** | High（deploy.yml 为 Critical） | E1–E3（逐项见清单；E4 全部待运行时核验） |
| **Staging-write** | **18** | Medium | E3（路径明确指向 staging） |
| **Environment-dependent** | **18** | High | E1（依赖运行时配置） |
| **External-API-write** | **6** | Medium | E2（目标 URL 需运行时确认） |
| **Local/repository-write** | **0** | Low | E1 |
| **Read-only** | **2** | Low | E1 |
| **UNKNOWN** | **57** | Undetermined | E0（无证据） |
| **合计** | **120** | — | — |

## 三、风险等级（互斥，总计 120）

| 等级 | 数量 | 说明 |
|---|---|---|
| **Critical** | **1** | `deploy.yml` |
| **High** | **36** | Production 其余 18 + Environment-dependent 18 |
| **Medium** | **24** | Staging 18 + External 6 |
| **Low** | **2** | Read-only 2 |
| **Undetermined** | **57** | UNKNOWN 57 |
| **合计** | **120** | — |

## 四、19 个 Production-write 环境证据等级

| # | 文件 | 环境证据等级 | 证据 | 待验证 |
|---|---|---|---|---|
| 1 | `b2b-lead-migration-gate.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 2 | `db-migration-and-scheduler.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 3 | `deploy.yml` | **E3** | 生产路径 ×3 + 服务名 + 容器名 | 容器/服务生产归属、执行用户 |
| 4 | `hotdeploy-seedream5-i2i.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 5 | `redis-final-verify.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 6 | `redis-fix-verify.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 7 | `redis-git-align.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 8 | `redis-healthcheck-commit.yml` | **E1–E3** | 生产路径 + docker exec / systemctl | 容器/服务生产归属、执行用户 |
| 9 | `redis-pass-fix.yml` | **E1–E3** | 生产路径 + docker exec / systemctl | 容器/服务生产归属、执行用户 |
| 10 | `redis-pass-prep3.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 11 | `redis-pg-pass-diag.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 12 | `redis-restore-persist.yml` | **E1–E3** | 生产路径 + docker exec / systemctl | 容器/服务生产归属、执行用户 |
| 13 | `redis-scheduler-pg-diag.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 14 | `redis-scheduler-pg-fix.yml` | **E1–E3** | 生产路径 + docker exec / systemctl | 容器/服务生产归属、执行用户 |
| 15 | `redis-ufw-8081.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 16 | `rotate-1688-cookie.yml` | **E1–E3** | 生产路径 + docker exec / systemctl | 容器/服务生产归属、执行用户 |
| 17 | `server-code-repair.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |
| 18 | `setup-1688-api.yml` | **E1–E3** | 生产路径 + docker exec / systemctl | 容器/服务生产归属、执行用户 |
| 19 | `webhook-failclosed-prod-test.yml` | **E1–E2** | 生产路径 + alembic/git | 容器/服务生产归属、执行用户 |

**明确**：以上全部为源码证据，**无任何 E4 运行时核验**。

## 五、8 个 Docker 项目：容器生产归属待验证

| # | 文件 | 待验证项 |
|---|---|---|
| 1 | `redis-healthcheck-commit.yml` | 容器是否属生产 compose project |
| 2 | `redis-pass-fix.yml` | 目标服务身份 |
| 3 | `redis-restore-persist.yml` | 容器卷挂载目标 |
| 4 | `redis-scheduler-pg-fix.yml` | 同上 |
| 5 | `rotate-1688-cookie.yml` | 同上 |
| 6 | `setup-1688-api.yml` | 同上 |
| 7 | `server-code-repair.yml` | 实际数据库目标 |
| 8 | `hotdeploy-seedream5-i2i.yml` | 同上 |

## 六、5 个 WooCommerce/API 项目：目标环境待验证

| # | 文件 | 待验证项 |
|---|---|---|
| 1 | `close-legacy-products.yml` | `WOOCOMMERCE_BASE_URL` 实际取值 |
| 2 | `import-wc-products.yml` | 同上 |
| 3 | `sync-wc-images.yml` | 同上 |
| 4 | `verify-wc-runtime-auth.yml` | 同上 |
| 5 | `deploy-verify-wcclickback.yml` | 同上 |

## 七、18 个 Environment-dependent：运行时配置依赖

| # | 文件 | 依赖项 |
|---|---|---|
| 1 | `ci-check.yml` | DB URL / 服务名 / `.env` 路径 |
| 2 | `ci-required-gate.yml` | DB URL / 服务名 / `.env` 路径 |
| 3 | `debug-prod-backend.yml` | DB URL / 服务名 / `.env` 路径 |
| 4 | `docker-api-diagnose.yml` | DB URL / 服务名 / `.env` 路径 |
| 5 | `docker-redeploy-api.yml` | DB URL / 服务名 / `.env` 路径 |
| 6 | `docker-restore-api.yml` | DB URL / 服务名 / `.env` 路径 |
| 7 | `fix-cls-product.yml` | DB URL / 服务名 / `.env` 路径 |
| 8 | `ops-image-gen-env.yml` | DB URL / 服务名 / `.env` 路径 |
| 9 | `p0-healthz-fix.yml` | DB URL / 服务名 / `.env` 路径 |
| 10 | `production-deploy.yml` | DB URL / 服务名 / `.env` 路径 |
| 11 | `redis-auth-state.yml` | DB URL / 服务名 / `.env` 路径 |
| 12 | `redis-fix-a.yml` | DB URL / 服务名 / `.env` 路径 |
| 13 | `redis-fix-a2.yml` | DB URL / 服务名 / `.env` 路径 |
| 14 | `redis-pass-prep.yml` | DB URL / 服务名 / `.env` 路径 |
| 15 | `redis-ufw-enable.yml` | DB URL / 服务名 / `.env` 路径 |
| 16 | `ssh-harden-s3-fail2ban.yml` | DB URL / 服务名 / `.env` 路径 |
| 17 | `ssh-harden-s4-disable-password.yml` | DB URL / 服务名 / `.env` 路径 |
| 18 | `update-feishu-env.yml` | DB URL / 服务名 / `.env` 路径 |

## 八、120 Workflow 主清单

| # | 文件 | 行数 | 触发 | 分类 | 风险 | 环境证据 |
|---|---|---|---|---|---|---|
| 1 | `b2b-lead-migration-gate.yml` | 334 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 2 | `backup-restore-test.yml` | 32 | workflow_dispatch,schedule | UNKNOWN | Undetermined | E0 |
| 3 | `check-backend-emergency.yml` | 31 | workflow_dispatch | External-API-write | Medium | E2 |
| 4 | `check-backend-logs.yml` | 40 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 5 | `check-db-schema.yml` | 47 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 6 | `check-feishu-logs.yml` | 43 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 7 | `check-prod-fastapi.yml` | 35 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 8 | `ci-check.yml` | 130 | push,pull_request | Environment-dependent | High | E1 |
| 9 | `ci-required-gate.yml` | 287 | pull_request | Environment-dependent | High | E1 |
| 10 | `close-legacy-products.yml` | 67 | push,workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 11 | `database-backup.yml` | 79 | workflow_dispatch,schedule | UNKNOWN | Undetermined | E0 |
| 12 | `db-migration-and-scheduler.yml` | 220 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 13 | `debug-db-v2.yml` | 68 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 14 | `debug-env-am.yml` | 45 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 15 | `debug-permission.yml` | 67 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 16 | `debug-prod-backend.yml` | 43 | workflow_dispatch | Environment-dependent | High | E1 |
| 17 | `debug-prod-main-py.yml` | 44 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 18 | `debug-python-version.yml` | 62 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 19 | `debug-readyz.yml` | 68 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 20 | `debug-staging-after-downgrade.yml` | 48 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 21 | `debug-staging-api-router.yml` | 64 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 22 | `debug-staging-app-routes.yml` | 56 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 23 | `debug-staging-env.yml` | 58 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 24 | `debug-staging-final.yml` | 48 | workflow_dispatch | Staging-write | Medium | E3 |
| 25 | `debug-staging-final2.yml` | 87 | workflow_dispatch | Staging-write | Medium | E3 |
| 26 | `debug-staging-gunicorn.yml` | 82 | workflow_dispatch | Staging-write | Medium | E3 |
| 27 | `debug-staging-health-final.yml` | 66 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 28 | `debug-staging-health-router.yml` | 64 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 29 | `debug-staging-import.yml` | 57 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 30 | `debug-staging-openapi.yml` | 49 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 31 | `debug-staging-openapi2.yml` | 61 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 32 | `debug-staging-port-process.yml` | 84 | workflow_dispatch | Staging-write | Medium | E3 |
| 33 | `debug-staging-router-code.yml` | 60 | workflow_dispatch | Staging-write | Medium | E3 |
| 34 | `debug-staging-router-types.yml` | 63 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 35 | `debug-staging-routes.yml` | 44 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 36 | `debug-staging-trace.yml` | 85 | workflow_dispatch | Staging-write | Medium | E3 |
| 37 | `debug-staging-uvicorn.yml` | 60 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 38 | `debug-staging.yml` | 41 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 39 | `dependency-review.yml` | 22 | pull_request | Read-only | Low | E1 |
| 40 | `deploy-b2b-pages.yml` | 43 | push,workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 41 | `deploy-verify-wcclickback.yml` | 39 | workflow_dispatch | External-API-write | Medium | E2 |
| 42 | `deploy.yml` | 687 | push,workflow_dispatch | Production-write | Critical | E1–E3 |
| 43 | `diagnose-ssh-fail2ban.yml` | 33 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 44 | `diagnose-wcclickback-500.yml` | 31 | workflow_dispatch | External-API-write | Medium | E2 |
| 45 | `docker-api-diagnose.yml` | 38 | workflow_dispatch | Environment-dependent | High | E1 |
| 46 | `docker-redeploy-api.yml` | 123 | workflow_dispatch | Environment-dependent | High | E1 |
| 47 | `docker-restore-api.yml` | 92 | workflow_dispatch | Environment-dependent | High | E1 |
| 48 | `enable-staging.yml` | 120 | workflow_dispatch | Staging-write | Medium | E3 |
| 49 | `fix-cls-product.yml` | 102 | workflow_dispatch | Environment-dependent | High | E1 |
| 50 | `fix-staging-fastapi.yml` | 40 | workflow_dispatch | Staging-write | Medium | E3 |
| 51 | `fix-staging-gunicorn-service.yml` | 96 | workflow_dispatch | Staging-write | Medium | E3 |
| 52 | `fix-staging-port-final.yml` | 59 | workflow_dispatch | Staging-write | Medium | E3 |
| 53 | `fix-staging-port.yml` | 59 | workflow_dispatch | Staging-write | Medium | E3 |
| 54 | `fix-staging-pycache.yml` | 68 | workflow_dispatch | Staging-write | Medium | E3 |
| 55 | `fix-staging-uvicorn.yml` | 97 | workflow_dispatch | Staging-write | Medium | E3 |
| 56 | `fix-staging-venv.yml` | 98 | workflow_dispatch | Staging-write | Medium | E3 |
| 57 | `fix-staging-workers.yml` | 66 | workflow_dispatch | Staging-write | Medium | E3 |
| 58 | `hotdeploy-seedream5-i2i.yml` | 151 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 59 | `import-wc-products.yml` | 130 | push,workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 60 | `ops-image-gen-env.yml` | 81 | workflow_dispatch | Environment-dependent | High | E1 |
| 61 | `p0-healthz-diagnose.yml` | 95 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 62 | `p0-healthz-fix.yml` | 104 | workflow_dispatch | Environment-dependent | High | E1 |
| 63 | `p1-batch-fill-activation.yml` | 115 | workflow_dispatch | External-API-write | Medium | E2 |
| 64 | `p1-business-validation.yml` | 135 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 65 | `persistence-verification.yml` | 316 | workflow_dispatch | Staging-write | Medium | E3 |
| 66 | `pii-ci-integration.yml` | 59 | push,workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 67 | `post-deploy-verify.yml` | 130 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 68 | `production-deploy.yml` | 82 | workflow_dispatch | Environment-dependent | High | E1 |
| 69 | `production-precheck.yml` | 125 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 70 | `production-smoke.yml` | 61 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 71 | `production-verify.yml` | 41 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 72 | `redis-auth-state.yml` | 50 | workflow_dispatch | Environment-dependent | High | E1 |
| 73 | `redis-backend-verify.yml` | 43 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 74 | `redis-detail-diagnose.yml` | 55 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 75 | `redis-diagnose.yml` | 59 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 76 | `redis-env-git-check.yml` | 41 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 77 | `redis-final-verify.yml` | 52 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 78 | `redis-fix-a.yml` | 92 | workflow_dispatch | Environment-dependent | High | E1 |
| 79 | `redis-fix-a2.yml` | 77 | workflow_dispatch | Environment-dependent | High | E1 |
| 80 | `redis-fix-verify.yml` | 41 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 81 | `redis-git-align.yml` | 47 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 82 | `redis-healthcheck-commit.yml` | 52 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 83 | `redis-pass-fix.yml` | 96 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 84 | `redis-pass-prep.yml` | 50 | workflow_dispatch | Environment-dependent | High | E1 |
| 85 | `redis-pass-prep2.yml` | 45 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 86 | `redis-pass-prep3.yml` | 54 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 87 | `redis-pg-pass-diag.yml` | 66 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 88 | `redis-port-diag.yml` | 38 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 89 | `redis-public-verify.yml` | 35 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 90 | `redis-restore-persist.yml` | 93 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 91 | `redis-scheduler-pg-diag.yml` | 41 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 92 | `redis-scheduler-pg-fix.yml` | 61 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 93 | `redis-ufw-8081.yml` | 35 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 94 | `redis-ufw-enable.yml` | 56 | workflow_dispatch | Environment-dependent | High | E1 |
| 95 | `rotate-1688-cookie.yml` | 80 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 96 | `secret-scanning.yml` | 85 | push,pull_request | Read-only | Low | E1 |
| 97 | `server-alembic-diagnose.yml` | 48 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 98 | `server-backend-diagnose.yml` | 53 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 99 | `server-cleanup.yml` | 38 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 100 | `server-code-repair.yml` | 84 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 101 | `server-preflight.yml` | 139 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 102 | `setup-1688-api.yml` | 90 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 103 | `ssh-harden-s1-diagnose.yml` | 56 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 104 | `ssh-harden-s3-fail2ban.yml` | 63 | workflow_dispatch | Environment-dependent | High | E1 |
| 105 | `ssh-harden-s4-disable-password.yml` | 108 | workflow_dispatch | Environment-dependent | High | E1 |
| 106 | `ssh-harden-s4-verify.yml` | 84 | push,workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 107 | `staging-acceptance-v016.yml` | 496 | push,workflow_dispatch | Staging-write | Medium | E3 |
| 108 | `sync-staging-code.yml` | 58 | workflow_dispatch | Staging-write | Medium | E3 |
| 109 | `sync-wc-images.yml` | 108 | push,workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 110 | `system-health-check.yml` | 67 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 111 | `test-wcclickback-final.yml` | 39 | workflow_dispatch | External-API-write | Medium | E2 |
| 112 | `three-site-baseline.yml` | 57 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 113 | `update-feishu-env.yml` | 52 | push,workflow_dispatch | Environment-dependent | High | E1 |
| 114 | `verify-1688-cookie.yml` | 45 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 115 | `verify-prod-readyz.yml` | 36 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 116 | `verify-staging-final.yml` | 68 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 117 | `verify-wc-runtime-auth.yml` | 68 | workflow_dispatch | UNKNOWN | Undetermined | E0 |
| 118 | `webhook-endpoint-correct-test.yml` | 47 | workflow_dispatch | External-API-write | Medium | E2 |
| 119 | `webhook-failclosed-prod-test.yml` | 64 | workflow_dispatch | Production-write | High（deploy.yml 为 Critical） | E1–E3 |
| 120 | `webhook-secret-diagnose.yml` | 45 | workflow_dispatch | UNKNOWN | Undetermined | E0 |

## 九、未解决问题及 Owner/运维待办

| 优先级 | 事项 | 责任方 |
|---|---|---|
| **P0** | `/opt/nuotao/` vs `/opt/nuotao-ai-os/` 生产目录身份 | Owner/运维 |
| **P0** | PR #81 合并时 `hotfix-env` 是否执行 | Owner/运维 |
| **P0** | L280 历史 Actions 日志是否含真实密码 | Owner/运维 |
| P1 | staging 数据库隔离（运行时） | Owner/运维 |
| P1 | Feishu 目标配置是否属运行实例 | Owner/运维 |
| P1 | 19 个 Production-write 的远程执行用户 | Owner/运维 |
| P1 | `b2b-lead-migration-gate` 是否双目标 | DSH 源码 + Owner |
| P2 | 8 个 Docker 项目容器生产归属 | Owner/运维 |
| P2 | 5 个 WooCommerce 项目目标 URL | Owner/运维 |
| P2 | 57 个 UNKNOWN 逐项副作用 | DSH（已完成逐项扫描） |

## 十、间接调用扫描（120 文件）

| 类型 | 结果 |
|---|---|
| `workflow_call`（reusable） | **0** |
| `repository_dispatch` | **0** |
| `workflow_run` | **0** |
| 脚本下载执行（`curl \| bash`） | **0** |

## 十一、不得将源码证据包装为运行时事实

本报告全部结论均来自**源码静态分析**。以下事项**未核验**：

1. 生产路径 `/opt/nuotao-ai-os/` 是否真实存在
2. Docker 容器是否属于生产 compose project
3. `WOOCOMMERCE_BASE_URL` 是否指向生产站点
4. `.env` 实际内容（禁止输出）
5. 服务实际运行目录与用户
6. 历史 Actions 日志是否泄露密码

## 十二、声明

- 只读审计，未修改任何代码/Workflow/Environment/Secrets/Rulesets
- 未 SSH 登录生产或 staging
- 未运行任何 Workflow
- 未执行数据库命令、WooCommerce 写入、API 写入或服务重启
- 未修改任何 `.env`
- 未创建 PR、未合并、未部署
- 生产自动部署保持冻结
- 未输出 `.env` 内容、密码、Token 或连接字符串
## 十三、环境证据矩阵完整统计口径（ChatGPT 要求补充）

### 13.1 问题

第 4 节的环境证据等级矩阵仅统计了 E1/E2/E3/E0，未将 19 个 Production-write 纳入总体对账：

```
E1 20 + E2 6 + E3 18 + E0 57 = 101  ≠ 120
```

缺失的 **19** 个正是 Production-write（其证据等级为 E1–E3 逐项混合，未分配单一等级）。

### 13.2 完整对账（分类 × 环境证据）

| 分类 | 数量 | 环境证据 | 说明 |
|---|---|---|---|
| **Production-write** | **19** | **E1–E3（逐项）** | `deploy.yml`=E3；6 个 Docker 项=E1–E3；其余=E1–E2。**不强行分配单一等级** |
| **Staging-write** | **18** | **E3** | 路径明确指向 staging |
| **Environment-dependent** | **18** | **E1** | 依赖运行时配置 |
| **External-API-write** | **6** | **E2** | 目标 URL 需运行时确认 |
| **Local/repository-write** | **0** | — | — |
| **Read-only** | **2** | **E1** | 无写入副作用 |
| **UNKNOWN** | **57** | **E0** | 无证据 |
| **合计** | **120** | — | ✅ |

### 13.3 按环境证据等级汇总

| 等级 | 数量 | 组成 |
|---|---|---|
| **E4**（运行时核验） | **0** | 无 |
| **E3**（资源关联） | **18** | Staging-write 18 |
| **E2**（配置 + URL） | **6** | External-API-write 6 |
| **E1**（仅路径/命令） | **20** | Environment-dependent 18 + Read-only 2 |
| **E0**（无证据） | **57** | UNKNOWN 57 |
| **E1–E3（逐项混合）** | **19** | Production-write 19 |
| **合计** | **120** | ✅ |

### 13.4 关键区别（ChatGPT 强调）

- **E3 证明资源关联**，不自动证明资源属于生产
- **E4 才是运行时事实核验**
- 19 个 Production-write 是**源码级生产目标写入入口分类**，不等于 19 个入口均已通过生产运行时验证

---

## 十四、验收状态（ChatGPT 最终裁定）

| 阶段 | 状态 |
|---|---|
| **A. 源码审计** | ✅ **CLOSED**（120 纳入 / 七类完成 / 风险完成 / 57 UNKNOWN 保留 / 间接扫描完成 / 生产写入入口识别） |
| **B. 生产运行时核验** | ⏳ **PENDING OWNER**（目录身份 / 容器归属 / DB 目标 / Woo URL / 执行用户 / 历史日志） |
| **C. 生产自动部署恢复** | ⛔ **FROZEN**（需 Owner 单独决策） |

**正式标记**：
```
SOURCE AUDIT: CLOSED
RUNTIME VERIFICATION: PENDING OWNER
PRODUCTION AUTO-DEPLOY: FROZEN
```
