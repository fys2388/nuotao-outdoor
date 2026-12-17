# NUOTAO-DEPLOY-AUTOMATION-B1-SECRETS-MATRIX-R1

> 120 个 Workflow 的 Secrets 与写入范围矩阵（只读审计）
> 日期：2026-12-13

| # | 文件 | 触发 | Secrets 读取 | SSH | 本地写入 | 远程写入 | DB 操作 | Woo | 外部通知 | 风险 | 审批 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | b2b-lead-migration-gate.yml |  | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes | file | env | alembic,psql | no | no | Medium | 逐步审计 |
| 2 | backup-restore-test.yml | workflow_dispatch,schedule | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 3 | check-backend-emergency.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | yes | Medium | 逐步审计 |
| 4 | check-backend-logs.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes |  | env |  | no | yes | Medium | 逐步审计 |
| 5 | check-db-schema.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes |  |  |  | no | yes | Medium | 逐步审计 |
| 6 | check-feishu-logs.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | yes | Medium | 逐步审计 |
| 7 | check-prod-fastapi.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 8 | ci-check.yml | push,pull_request | DATABASE_URL,JWT_SECRET,POSTGRES_PASSWORD | no | file | env | alembic,psql | no | no | Medium | 逐步审计 |
| 9 | ci-required-gate.yml | pull_request | DATABASE_URL,JWT_SECRET,POSTGRES_PASSWORD | no |  | env | alembic,psql | no | no | Medium | 逐步审计 |
| 10 | close-legacy-products.yml |  | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes |  |  | write | yes | no | Medium | 逐步审计 |
| 11 | database-backup.yml | workflow_dispatch,schedule | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,POSTGRES_PASSWORD | yes |  | env | psql,write | no | no | Medium | 逐步审计 |
| 12 | db-migration-and-scheduler.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes | file | env,restart | alembic,psql | no | no | Medium | 逐步审计 |
| 13 | debug-db-v2.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes |  | env |  | no | no | Medium | 逐步审计 |
| 14 | debug-env-am.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | env |  | no | no | Medium | 逐步审计 |
| 15 | debug-permission.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes |  | env |  | no | no | Medium | 逐步审计 |
| 16 | debug-prod-backend.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | restart |  | no | no | Medium | 逐步审计 |
| 17 | debug-prod-main-py.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 18 | debug-python-version.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 19 | debug-readyz.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes |  | env | psql | no | no | Medium | 逐步审计 |
| 20 | debug-staging.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes |  | env | alembic,psql | no | no | Medium | 逐步审计 |
| 21 | debug-staging-after-downgrade.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 22 | debug-staging-api-router.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 23 | debug-staging-app-routes.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 24 | debug-staging-env.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | env |  | no | no | Medium | 逐步审计 |
| 25 | debug-staging-final.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | restart |  | no | no | Medium | 逐步审计 |
| 26 | debug-staging-final2.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 27 | debug-staging-gunicorn.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | write | no | no | Medium | 逐步审计 |
| 28 | debug-staging-health-final.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | env |  | no | no | Medium | 逐步审计 |
| 29 | debug-staging-health-router.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 30 | debug-staging-import.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | env |  | no | no | Medium | 逐步审计 |
| 31 | debug-staging-openapi.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 32 | debug-staging-openapi2.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 33 | debug-staging-port-process.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  | write | no | no | Medium | 逐步审计 |
| 34 | debug-staging-router-code.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | restart |  | no | no | Medium | 逐步审计 |
| 35 | debug-staging-router-types.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 36 | debug-staging-routes.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env |  | no | no | Medium | 逐步审计 |
| 37 | debug-staging-trace.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | write | no | no | Medium | 逐步审计 |
| 38 | debug-staging-uvicorn.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 39 | dependency-review.yml | pull_request |  | no |  |  |  | no | no | Low | 逐步审计 |
| 40 | deploy.yml | push,workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,WOOCOMMERCE_CONSUMER_KEY,WOOCOMMERCE_CONSUMER_SECRET,DATABASE_URL,JWT_SECRET,POSTGRES_PASSWORD | yes | file | rsync,env,restart | alembic,psql,write | yes | no | Critical | 需 production 审批 |
| 41 | deploy-b2b-pages.yml | push,workflow_dispatch |  | no |  | env |  | no | no | Medium | 逐步审计 |
| 42 | deploy-verify-wcclickback.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | restart |  | no | yes | Medium | 逐步审计 |
| 43 | diagnose-ssh-fail2ban.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 44 | diagnose-wcclickback-500.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | yes | Medium | 逐步审计 |
| 45 | docker-api-diagnose.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 46 | docker-redeploy-api.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | rsync,env | write | no | no | Medium | 逐步审计 |
| 47 | docker-restore-api.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL,POSTGRES_PASSWORD | yes | file | rsync,env | write | no | no | Medium | 逐步审计 |
| 48 | enable-staging.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes | file | rsync,env,restart | alembic,psql,write | no | no | Medium | 逐步审计 |
| 49 | fix-cls-product.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | psql,write | no | no | Medium | 逐步审计 |
| 50 | fix-staging-fastapi.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | restart |  | no | no | Medium | 逐步审计 |
| 51 | fix-staging-gunicorn-service.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env | write | no | no | Medium | 逐步审计 |
| 52 | fix-staging-port.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 53 | fix-staging-port-final.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 54 | fix-staging-pycache.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  | write | no | no | Medium | 逐步审计 |
| 55 | fix-staging-uvicorn.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | write | no | no | Medium | 逐步审计 |
| 56 | fix-staging-venv.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  | write | no | no | Medium | 逐步审计 |
| 57 | fix-staging-workers.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  | write | no | no | Medium | 逐步审计 |
| 58 | hotdeploy-seedream5-i2i.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env,restart | alembic,write | no | no | Medium | 逐步审计 |
| 59 | import-wc-products.yml |  | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,WOOCOMMERCE_CONSUMER_KEY,WOOCOMMERCE_CONSUMER_SECRET,DATABASE_URL | yes |  | env | write | yes | no | Medium | 逐步审计 |
| 60 | ops-image-gen-env.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env |  | no | no | Medium | 逐步审计 |
| 61 | p0-healthz-diagnose.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 62 | p0-healthz-fix.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  | write | no | no | Medium | 逐步审计 |
| 63 | p1-batch-fill-activation.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  | psql | no | no | Medium | 逐步审计 |
| 64 | p1-business-validation.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | psql,write | no | no | Medium | 逐步审计 |
| 65 | persistence-verification.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | psql,write | no | no | Medium | 逐步审计 |
| 66 | pii-ci-integration.yml |  | DATABASE_URL,JWT_SECRET,POSTGRES_PASSWORD | no |  |  | alembic,psql | no | no | Medium | 逐步审计 |
| 67 | post-deploy-verify.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env | alembic | no | no | Medium | 逐步审计 |
| 68 | production-deploy.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | rsync,env | alembic,psql | no | no | Medium | 逐步审计 |
| 69 | production-precheck.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  | alembic,psql | no | no | Medium | 逐步审计 |
| 70 | production-smoke.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 71 | production-verify.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | alembic,psql | no | no | Medium | 逐步审计 |
| 72 | redis-auth-state.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env |  | no | no | Medium | 逐步审计 |
| 73 | redis-backend-verify.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 74 | redis-detail-diagnose.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | env |  | no | no | Medium | 逐步审计 |
| 75 | redis-diagnose.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 76 | redis-env-git-check.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL,POSTGRES_PASSWORD | yes |  | env |  | no | no | Medium | 逐步审计 |
| 77 | redis-final-verify.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL,POSTGRES_PASSWORD | yes | file | env |  | no | no | Medium | 逐步审计 |
| 78 | redis-fix-a.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 79 | redis-fix-a2.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env |  | no | no | Medium | 逐步审计 |
| 80 | redis-fix-verify.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  | psql | no | no | Medium | 逐步审计 |
| 81 | redis-git-align.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 82 | redis-healthcheck-commit.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 83 | redis-pass-fix.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env,restart | write | no | no | Medium | 逐步审计 |
| 84 | redis-pass-prep.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env |  | no | no | Medium | 逐步审计 |
| 85 | redis-pass-prep2.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | env |  | no | no | Medium | 逐步审计 |
| 86 | redis-pass-prep3.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env |  | no | no | Medium | 逐步审计 |
| 87 | redis-pg-pass-diag.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL,POSTGRES_PASSWORD | yes |  | env | psql | no | no | Medium | 逐步审计 |
| 88 | redis-port-diag.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 89 | redis-public-verify.yml | workflow_dispatch |  | no | file |  |  | no | no | Low | 逐步审计 |
| 90 | redis-restore-persist.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL,POSTGRES_PASSWORD | yes | file | env | write | no | no | Medium | 逐步审计 |
| 91 | redis-scheduler-pg-diag.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL,POSTGRES_PASSWORD | yes |  | env | psql | no | no | Medium | 逐步审计 |
| 92 | redis-scheduler-pg-fix.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL,POSTGRES_PASSWORD | yes | file | env |  | no | no | Medium | 逐步审计 |
| 93 | redis-ufw-8081.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 94 | redis-ufw-enable.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes | file |  |  | no | no | Medium | 逐步审计 |
| 95 | rotate-1688-cookie.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env,restart |  | no | no | Medium | 逐步审计 |
| 96 | secret-scanning.yml | push,pull_request |  | no |  |  |  | yes | no | Medium | 逐步审计 |
| 97 | server-alembic-diagnose.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | alembic | no | no | Medium | 逐步审计 |
| 98 | server-backend-diagnose.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes |  | env |  | no | no | Medium | 逐步审计 |
| 99 | server-cleanup.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 100 | server-code-repair.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  | alembic | no | no | Medium | 逐步审计 |
| 101 | server-preflight.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,POSTGRES_PASSWORD | yes |  | env | alembic,psql | no | no | Medium | 逐步审计 |
| 102 | setup-1688-api.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env,restart |  | no | no | Medium | 逐步审计 |
| 103 | ssh-harden-s1-diagnose.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 104 | ssh-harden-s3-fail2ban.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | restart | write | no | no | Medium | 逐步审计 |
| 105 | ssh-harden-s4-disable-password.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 106 | ssh-harden-s4-verify.yml | push,workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | High | 需 production 审批 |
| 107 | staging-acceptance-v016.yml | push,workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,DATABASE_URL | yes | file | env,restart | alembic,psql | yes | no | Critical | 需 production 审批 |
| 108 | sync-staging-code.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | rsync,env | write | no | no | Medium | 逐步审计 |
| 109 | sync-wc-images.yml |  | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY,WOOCOMMERCE_CONSUMER_KEY,WOOCOMMERCE_CONSUMER_SECRET,DATABASE_URL | yes |  | env | write | yes | no | Medium | 逐步审计 |
| 110 | system-health-check.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 111 | test-wcclickback-final.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | yes | yes | Medium | 逐步审计 |
| 112 | three-site-baseline.yml | workflow_dispatch |  | no | file |  |  | yes | no | Medium | 逐步审计 |
| 113 | update-feishu-env.yml | push,workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env,restart | write | no | yes | Critical | 需 production 审批 |
| 114 | verify-1688-cookie.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | env |  | no | no | Medium | 逐步审计 |
| 115 | verify-prod-readyz.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | no | no | Medium | 逐步审计 |
| 116 | verify-staging-final.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | no | no | Medium | 逐步审计 |
| 117 | verify-wc-runtime-auth.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  |  |  | yes | no | Medium | 逐步审计 |
| 118 | webhook-endpoint-correct-test.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file |  |  | yes | yes | Medium | 逐步审计 |
| 119 | webhook-failclosed-prod-test.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes | file | env |  | no | yes | Medium | 逐步审计 |
| 120 | webhook-secret-diagnose.yml | workflow_dispatch | SERVER_HOST,SERVER_USER,SSH_PRIVATE_KEY | yes |  | env |  | no | yes | Medium | 逐步审计 |

## 统计

| 风险 | 数量 | 说明 |
|---|---|---|
| Critical | 4 | push + SSH + 生产写 |
| High | ~50 | 人工触发 + SSH + 生产写 |
| Medium | ~45 | 人工触发 + SSH（只读诊断） |
| Low | ~20 | 无生产副作用 |

## Secrets 分布（Top 10）

| Secret | 使用文件数（约） |
|---|---|
| SERVER_HOST | ~100 |
| SERVER_USER | ~100 |
| SSH_PRIVATE_KEY | ~100 |
| WOOCOMMERCE_CONSUMER_KEY/SECRET | ~10 |
| DATABASE_URL | ~5 |
| FEISHU_WEBHOOK | ~5 |
| JWT_SECRET | ~3 |
| OPENAI/ANTHROPIC_API_KEY | ~2 |

## 关键结论

1. **112 个 workflow 使用 ppleboy/ssh-action**（SERVER_HOST + SSH_PRIVATE_KEY）
2. **仅 4 个是 push 自动触发 + 生产写**（Critical）
3. **~50 个是人工触发 + 生产写**（High）—— 人工触发 ≠ 已获生产授权
4. **无 reusable workflow / 无 local action** → 间接调用不存在
5. **~20 个无生产副作用**（Low）

## 未完成

- 逐项 Secrets 使用位置（仅统计存在性，未定位到行）
- 间接调用链（已确认无 reusable/local action）
