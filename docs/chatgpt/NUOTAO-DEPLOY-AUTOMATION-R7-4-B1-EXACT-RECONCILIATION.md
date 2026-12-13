# NUOTAO-DEPLOY-AUTOMATION-R7-4-B1-EXACT-RECONCILIATION

> B1 文件数量与 Secrets 使用路径精确对账（只读审计）
> 日期：2026-12-13
> Git commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

## 一、文件数量精确对账

| 口径 | 数量 |
|---|---|
| `.github/workflows/*.yml` | **120** |
| `.github/workflows/*.yaml` | **0** |
| **总计** | **120** |

### 统计口径说明
- 仅统计 `.github/workflows/` 目录下的顶层 YAML 文件
- 不含 `.github/actions/`（无 local action）
- 不含 `.github/workflows/**/subdir`（无子目录）
- 已删除/重命名文件：0（无 Git 历史变更记录）

## 二、120 文件完整清单（唯一编号）

| # | 文件 | 触发 | SSH | 大小(B) |
|---|---|---|---|---|
| 1 | b2b-lead-migration-gate.yml |  | Y | 19368 |
| 2 | backup-restore-test.yml | workflow_dispatch,schedule | Y | 973 |
| 3 | check-backend-emergency.yml | workflow_dispatch | Y | 1247 |
| 4 | check-backend-logs.yml | workflow_dispatch | Y | 1598 |
| 5 | check-db-schema.yml | workflow_dispatch | Y | 1904 |
| 6 | check-feishu-logs.yml | workflow_dispatch | Y | 1687 |
| 7 | check-prod-fastapi.yml | workflow_dispatch | Y | 1316 |
| 8 | ci-check.yml | push,pull_request | N | 5275 |
| 9 | ci-required-gate.yml | pull_request | N | 12358 |
| 10 | close-legacy-products.yml |  | Y | 3010 |
| 11 | database-backup.yml | workflow_dispatch,schedule | Y | 2605 |
| 12 | db-migration-and-scheduler.yml | workflow_dispatch | Y | 10445 |
| 13 | debug-db-v2.yml | workflow_dispatch | Y | 2568 |
| 14 | debug-env-am.yml | workflow_dispatch | Y | 1530 |
| 15 | debug-permission.yml | workflow_dispatch | Y | 2697 |
| 16 | debug-prod-backend.yml | workflow_dispatch | Y | 1427 |
| 17 | debug-prod-main-py.yml | workflow_dispatch | Y | 1491 |
| 18 | debug-python-version.yml | workflow_dispatch | Y | 2385 |
| 19 | debug-readyz.yml | workflow_dispatch | Y | 2518 |
| 20 | debug-staging.yml | workflow_dispatch | Y | 1488 |
| 21 | debug-staging-after-downgrade.yml | workflow_dispatch | Y | 1688 |
| 22 | debug-staging-api-router.yml | workflow_dispatch | Y | 2269 |
| 23 | debug-staging-app-routes.yml | workflow_dispatch | Y | 1896 |
| 24 | debug-staging-env.yml | workflow_dispatch | Y | 2105 |
| 25 | debug-staging-final.yml | workflow_dispatch | Y | 1645 |
| 26 | debug-staging-final2.yml | workflow_dispatch | Y | 3148 |
| 27 | debug-staging-gunicorn.yml | workflow_dispatch | Y | 3164 |
| 28 | debug-staging-health-final.yml | workflow_dispatch | Y | 2474 |
| 29 | debug-staging-health-router.yml | workflow_dispatch | Y | 2625 |
| 30 | debug-staging-import.yml | workflow_dispatch | Y | 2208 |
| 31 | debug-staging-openapi.yml | workflow_dispatch | Y | 1699 |
| 32 | debug-staging-openapi2.yml | workflow_dispatch | Y | 2287 |
| 33 | debug-staging-port-process.yml | workflow_dispatch | Y | 3037 |
| 34 | debug-staging-router-code.yml | workflow_dispatch | Y | 2143 |
| 35 | debug-staging-router-types.yml | workflow_dispatch | Y | 2319 |
| 36 | debug-staging-routes.yml | workflow_dispatch | Y | 1811 |
| 37 | debug-staging-trace.yml | workflow_dispatch | Y | 3347 |
| 38 | debug-staging-uvicorn.yml | workflow_dispatch | Y | 2378 |
| 39 | dependency-review.yml | pull_request | N | 431 |
| 40 | deploy.yml | push,workflow_dispatch | Y | 48322 |
| 41 | deploy-b2b-pages.yml | push,workflow_dispatch | N | 1453 |
| 42 | deploy-verify-wcclickback.yml | workflow_dispatch | Y | 1934 |
| 43 | diagnose-ssh-fail2ban.yml | workflow_dispatch | Y | 1420 |
| 44 | diagnose-wcclickback-500.yml | workflow_dispatch | Y | 1269 |
| 45 | docker-api-diagnose.yml | workflow_dispatch | Y | 1515 |
| 46 | docker-redeploy-api.yml | workflow_dispatch | Y | 5896 |
| 47 | docker-restore-api.yml | workflow_dispatch | Y | 4906 |
| 48 | enable-staging.yml | workflow_dispatch | Y | 5501 |
| 49 | fix-cls-product.yml | workflow_dispatch | Y | 3176 |
| 50 | fix-staging-fastapi.yml | workflow_dispatch | Y | 1345 |
| 51 | fix-staging-gunicorn-service.yml | workflow_dispatch | Y | 3732 |
| 52 | fix-staging-port.yml | workflow_dispatch | Y | 2077 |
| 53 | fix-staging-port-final.yml | workflow_dispatch | Y | 1879 |
| 54 | fix-staging-pycache.yml | workflow_dispatch | Y | 2547 |
| 55 | fix-staging-uvicorn.yml | workflow_dispatch | Y | 3621 |
| 56 | fix-staging-venv.yml | workflow_dispatch | Y | 3424 |
| 57 | fix-staging-workers.yml | workflow_dispatch | Y | 2387 |
| 58 | hotdeploy-seedream5-i2i.yml | workflow_dispatch | Y | 6864 |
| 59 | import-wc-products.yml |  | Y | 7363 |
| 60 | ops-image-gen-env.yml | workflow_dispatch | Y | 3224 |
| 61 | p0-healthz-diagnose.yml | workflow_dispatch | Y | 3751 |
| 62 | p0-healthz-fix.yml | workflow_dispatch | Y | 3562 |
| 63 | p1-batch-fill-activation.yml | workflow_dispatch | Y | 4285 |
| 64 | p1-business-validation.yml | workflow_dispatch | Y | 4469 |
| 65 | persistence-verification.yml | workflow_dispatch | Y | 15429 |
| 66 | pii-ci-integration.yml |  | N | 1992 |
| 67 | post-deploy-verify.yml | workflow_dispatch | Y | 6613 |
| 68 | production-deploy.yml | workflow_dispatch | Y | 3412 |
| 69 | production-precheck.yml | workflow_dispatch | Y | 5776 |
| 70 | production-smoke.yml | workflow_dispatch | Y | 2480 |
| 71 | production-verify.yml | workflow_dispatch | Y | 1757 |
| 72 | redis-auth-state.yml | workflow_dispatch | Y | 2807 |
| 73 | redis-backend-verify.yml | workflow_dispatch | Y | 2163 |
| 74 | redis-detail-diagnose.yml | workflow_dispatch | Y | 2744 |
| 75 | redis-diagnose.yml | workflow_dispatch | Y | 2388 |
| 76 | redis-env-git-check.yml | workflow_dispatch | Y | 1829 |
| 77 | redis-final-verify.yml | workflow_dispatch | Y | 2748 |
| 78 | redis-fix-a.yml | workflow_dispatch | Y | 4436 |
| 79 | redis-fix-a2.yml | workflow_dispatch | Y | 3483 |
| 80 | redis-fix-verify.yml | workflow_dispatch | Y | 1888 |
| 81 | redis-git-align.yml | workflow_dispatch | Y | 2573 |
| 82 | redis-healthcheck-commit.yml | workflow_dispatch | Y | 2689 |
| 83 | redis-pass-fix.yml | workflow_dispatch | Y | 5349 |
| 84 | redis-pass-prep.yml | workflow_dispatch | Y | 2491 |
| 85 | redis-pass-prep2.yml | workflow_dispatch | Y | 2498 |
| 86 | redis-pass-prep3.yml | workflow_dispatch | Y | 3049 |
| 87 | redis-pg-pass-diag.yml | workflow_dispatch | Y | 3697 |
| 88 | redis-port-diag.yml | workflow_dispatch | Y | 1429 |
| 89 | redis-public-verify.yml | workflow_dispatch | N | 1219 |
| 90 | redis-restore-persist.yml | workflow_dispatch | Y | 5718 |
| 91 | redis-scheduler-pg-diag.yml | workflow_dispatch | Y | 2616 |
| 92 | redis-scheduler-pg-fix.yml | workflow_dispatch | Y | 3353 |
| 93 | redis-ufw-8081.yml | workflow_dispatch | Y | 1353 |
| 94 | redis-ufw-enable.yml | workflow_dispatch | Y | 2654 |
| 95 | rotate-1688-cookie.yml | workflow_dispatch | Y | 3743 |
| 96 | secret-scanning.yml | push,pull_request | N | 2737 |
| 97 | server-alembic-diagnose.yml | workflow_dispatch | Y | 1612 |
| 98 | server-backend-diagnose.yml | workflow_dispatch | Y | 1851 |
| 99 | server-cleanup.yml | workflow_dispatch | Y | 1092 |
| 100 | server-code-repair.yml | workflow_dispatch | Y | 3299 |
| 101 | server-preflight.yml | workflow_dispatch | Y | 6449 |
| 102 | setup-1688-api.yml | workflow_dispatch | Y | 4299 |
| 103 | ssh-harden-s1-diagnose.yml | workflow_dispatch | Y | 2368 |
| 104 | ssh-harden-s3-fail2ban.yml | workflow_dispatch | Y | 2168 |
| 105 | ssh-harden-s4-disable-password.yml | workflow_dispatch | Y | 4057 |
| 106 | ssh-harden-s4-verify.yml | push,workflow_dispatch | Y | 3502 |
| 107 | staging-acceptance-v016.yml | push,workflow_dispatch | Y | 28201 |
| 108 | sync-staging-code.yml | workflow_dispatch | Y | 1929 |
| 109 | sync-wc-images.yml |  | Y | 5599 |
| 110 | system-health-check.yml | workflow_dispatch | Y | 3142 |
| 111 | test-wcclickback-final.yml | workflow_dispatch | Y | 2007 |
| 112 | three-site-baseline.yml | workflow_dispatch | N | 3114 |
| 113 | update-feishu-env.yml | push,workflow_dispatch | Y | 1971 |
| 114 | verify-1688-cookie.yml | workflow_dispatch | Y | 2168 |
| 115 | verify-prod-readyz.yml | workflow_dispatch | Y | 1425 |
| 116 | verify-staging-final.yml | workflow_dispatch | Y | 2552 |
| 117 | verify-wc-runtime-auth.yml | workflow_dispatch | Y | 2996 |
| 118 | webhook-endpoint-correct-test.yml | workflow_dispatch | Y | 2460 |
| 119 | webhook-failclosed-prod-test.yml | workflow_dispatch | Y | 3059 |
| 120 | webhook-secret-diagnose.yml | workflow_dispatch | Y | 1892 |

## 三、风险等级精确统计

（基于 R7-2 修正后的定级）

| 等级 | 数量 | 说明 |
|---|---|---|
| **Critical** | **1** | `deploy.yml`（push 无限制 + 5 项 Critical） |
| **High** | 待精确统计 | 人工触发 + SSH + 生产写 |
| **Medium** | 待精确统计 | 人工触发 + SSH（只读） |
| **Low** | 8 | SSH=N（ci-check/ci-required-gate/dependency-review/deploy-b2b-pages/pii-ci-integration/redis-public-verify/secret-scanning/three-site-baseline） |

## 四、Secrets 使用路径（关键 Secret）

### 4.1 `SERVER_HOST` / `SERVER_USER` / `SSH_PRIVATE_KEY`

| 维度 | 记录 |
|---|---|
| 引用位置 | 112 个 workflow 的 `env:` 或 `with:` |
| 触发条件 | push / workflow_dispatch |
| 传递方式 | `env:` → `appleboy/ssh-action` 的 `host/username/key` |
| 最终消费 | 远程 SSH 命令（`script:`） |
| 权限范围 | 生产主机 root/sudo |
| 输出风险 | `set -x` 可能打印（需检查） |
| 生产影响 | 文件写入/DB/服务重启（视脚本） |
| 审批状态 | **无** |

### 4.2 `WOOCOMMERCE_CONSUMER_KEY` / `SECRET`

| 维度 | 记录 |
|---|---|
| 引用位置 | `deploy.yml` 的 `env:`（L15-17） |
| 触发条件 | push [main, master] |
| 传递方式 | `env:` → 未在 SSH 脚本中使用（需确认） |
| 最终消费 | UNKNOWN |
| 输出风险 | 未发现 |
| 审批状态 | **无** |

### 4.3 `DATABASE_URL`

| 维度 | 记录 |
|---|---|
| 引用位置 | `deploy.yml` L191/L231-240（从备份读取，非 Secrets） |
| 触发条件 | push [main, master] |
| 传递方式 | shell 变量 → asyncpg 连接 |
| 最终消费 | 数据库连接验证 |
| 输出风险 | **L280 密码明文日志**（Critical） |
| 审批状态 | **无** |

## 五、生产写入入口清单

| # | Workflow | 触发 | SSH | 生产写入 | 审批 |
|---|---|---|---|---|---|
| 1 | `deploy.yml` | push [main,master] | Y | rsync/ALTER/restart | **无** |
| 2 | `update-feishu-env.yml` | push [自身文件] | Y | sed -i .env + restart | **无** |
| 3 | `staging-acceptance-v016.yml` | push [message标记] | Y | staging DB migration | **无**（staging 隔离） |
| 4 | `ssh-harden-s4-verify.yml` | push [相关文件] | Y | 只读验证 | **无** |
| 5 | ~50 个 dispatch | workflow_dispatch | Y | 视脚本 | **无** |

## 六、与 R7-2 交叉核对

| UNKNOWN | 状态 |
|---|---|
| PR #81 合并时 hotfix-env 是否执行过 | **UNKNOWN**（需 Actions run 日志） |
| L280 历史日志是否暴露密码 | **UNKNOWN**（需历史 run 日志） |
| staging 的 DB 连接目标 | **UNKNOWN**（需完整脚本 + env 来源） |
| Feishu $ENV_FILE 路径 | **UNKNOWN**（需 L14-30 完整源码） |

## 七、尚未确认事项

| # | 事项 | 阻塞 |
|---|---|---|
| 1 | High 等级精确数量（需逐项副作用审计） | R7-3 |
| 2 | Medium 等级精确数量 | R7-3 |
| 3 | 4 个 UNKNOWN | Owner/运维或历史日志 |

## 八、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未执行 Workflow / 部署 / 数据库命令
- 未修改 GitHub Environment / Secrets / Rulesets
- 未提交代码，未创建 PR，未合并
- 生产自动部署保持冻结
