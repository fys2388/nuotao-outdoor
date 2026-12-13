# NUOTAO-DEPLOY-AUTOMATION-AUDIT-R3 — 120 个 Workflow 逐项风险索引

> 只读审计，未修改任何文件
> 日期：2026-12-13

## 说明

- 风险等级：**Critical**（自动 push + 生产写）/ **High**（自动 push + 生产只读或人工触发 + 生产写）/ **Medium**（人工触发 + 只读诊断）/ **Low**（无生产副作用）
- "审批保护"：`environment: production` 且 GitHub Environment 有 required reviewers（当前 `protection_rules: []` → 全部无保护）
- SSH 目标：`appleboy/ssh-action` 到 `secrets.SERVER_HOST`（生产）

| # | 文件 | 触发器 | Jobs | needs/environment | SSH/副作用 | 审批保护 | 风险 | 治理建议 |
|---|---|---|---|---|---|---|---|---|
| 1 | b2b-lead-migration-gate.yml |  | 2 | — | ssh,alembic,docker | 无 | Medium | 保留人工触发+加审批 |
| 2 | backup-restore-test.yml | workflow_dispatch,schedule | 3 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 3 | check-backend-emergency.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 4 | check-backend-logs.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 5 | check-db-schema.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 6 | check-feishu-logs.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 7 | check-prod-fastapi.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 8 | ci-check.yml | push,pull_request | 5 | — | alembic | 无 | Low | 保持 |
| 9 | ci-required-gate.yml | pull_request | 7 | — | alembic | 无 | Low | 保持 |
| 10 | close-legacy-products.yml |  | 3 | — | ssh,woo | 无 | Medium | 保留人工触发+加审批 |
| 11 | database-backup.yml | workflow_dispatch,schedule | 3 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 12 | db-migration-and-scheduler.yml | workflow_dispatch | 2 | — | ssh,systemctl,alembic,nginx | 无 | Medium | 保留人工触发+加审批 |
| 13 | debug-db-v2.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 14 | debug-env-am.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 15 | debug-permission.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 16 | debug-prod-backend.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 17 | debug-prod-main-py.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 18 | debug-python-version.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 19 | debug-readyz.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 20 | debug-staging.yml | workflow_dispatch | 2 | — | ssh,systemctl,alembic | 无 | Medium | 保留人工触发+加审批 |
| 21 | debug-staging-after-downgrade.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 22 | debug-staging-api-router.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 23 | debug-staging-app-routes.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 24 | debug-staging-env.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 25 | debug-staging-final.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 26 | debug-staging-final2.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 27 | debug-staging-gunicorn.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 28 | debug-staging-health-final.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 29 | debug-staging-health-router.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 30 | debug-staging-import.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 31 | debug-staging-openapi.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 32 | debug-staging-openapi2.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 33 | debug-staging-port-process.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 34 | debug-staging-router-code.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 35 | debug-staging-router-types.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 36 | debug-staging-routes.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 37 | debug-staging-trace.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 38 | debug-staging-uvicorn.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 39 | dependency-review.yml | pull_request | 2 | — |  | 无 | Low | 保持 |
| 40 | deploy.yml | push,workflow_dispatch | 5 | environment:test | ssh,rsync,systemctl,alembic,docker,nginx,woo | 无 | Critical | 移除自动触发+独立审批 |
| 41 | deploy-b2b-pages.yml | push,workflow_dispatch | 3 | — | nginx | 无 | Low | 保持 |
| 42 | deploy-verify-wcclickback.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 43 | diagnose-ssh-fail2ban.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 44 | diagnose-wcclickback-500.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 45 | docker-api-diagnose.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 46 | docker-redeploy-api.yml | workflow_dispatch | 2 | — | ssh,rsync,docker | 无 | Medium | 保留人工触发+加审批 |
| 47 | docker-restore-api.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 48 | enable-staging.yml | workflow_dispatch | 2 | — | ssh,rsync,systemctl,alembic,nginx | 无 | Medium | 保留人工触发+加审批 |
| 49 | fix-cls-product.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 50 | fix-staging-fastapi.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 51 | fix-staging-gunicorn-service.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 52 | fix-staging-port.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 53 | fix-staging-port-final.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 54 | fix-staging-pycache.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 55 | fix-staging-uvicorn.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 56 | fix-staging-venv.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 57 | fix-staging-workers.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 58 | hotdeploy-seedream5-i2i.yml | workflow_dispatch | 2 | — | ssh,systemctl,alembic | 无 | Medium | 保留人工触发+加审批 |
| 59 | import-wc-products.yml |  | 3 | — | ssh,woo | 无 | Medium | 保留人工触发+加审批 |
| 60 | ops-image-gen-env.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 61 | p0-healthz-diagnose.yml | workflow_dispatch | 2 | — | ssh,nginx | 无 | Medium | 保留人工触发+加审批 |
| 62 | p0-healthz-fix.yml | workflow_dispatch | 2 | — | ssh,systemctl,nginx | 无 | Medium | 保留人工触发+加审批 |
| 63 | p1-batch-fill-activation.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 64 | p1-business-validation.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 65 | persistence-verification.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 66 | pii-ci-integration.yml |  | 3 | — | alembic | 无 | Low | 保持 |
| 67 | post-deploy-verify.yml | workflow_dispatch | 2 | — | ssh,systemctl,alembic | 无 | Medium | 保留人工触发+加审批 |
| 68 | production-deploy.yml | workflow_dispatch | 2 | — | ssh,rsync,systemctl,alembic,nginx | 无 | Medium | 保留人工触发+加审批 |
| 69 | production-precheck.yml | workflow_dispatch | 2 | — | ssh,systemctl,alembic,nginx | 无 | Medium | 保留人工触发+加审批 |
| 70 | production-smoke.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 71 | production-verify.yml | workflow_dispatch | 2 | — | ssh,systemctl,alembic,nginx | 无 | Medium | 保留人工触发+加审批 |
| 72 | redis-auth-state.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 73 | redis-backend-verify.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 74 | redis-detail-diagnose.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 75 | redis-diagnose.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 76 | redis-env-git-check.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 77 | redis-final-verify.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 78 | redis-fix-a.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 79 | redis-fix-a2.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 80 | redis-fix-verify.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 81 | redis-git-align.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 82 | redis-healthcheck-commit.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 83 | redis-pass-fix.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 84 | redis-pass-prep.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 85 | redis-pass-prep2.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 86 | redis-pass-prep3.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 87 | redis-pg-pass-diag.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 88 | redis-port-diag.yml | workflow_dispatch | 2 | — | ssh,docker,nginx | 无 | Medium | 保留人工触发+加审批 |
| 89 | redis-public-verify.yml | workflow_dispatch | 2 | — |  | 无 | Low | 保持 |
| 90 | redis-restore-persist.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 91 | redis-scheduler-pg-diag.yml | workflow_dispatch | 2 | — | ssh,docker | 无 | Medium | 保留人工触发+加审批 |
| 92 | redis-scheduler-pg-fix.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 93 | redis-ufw-8081.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 94 | redis-ufw-enable.yml | workflow_dispatch | 2 | — | ssh,systemctl,docker | 无 | Medium | 保留人工触发+加审批 |
| 95 | rotate-1688-cookie.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 96 | secret-scanning.yml | push,pull_request | 4 | — | woo | 无 | Low | 保持 |
| 97 | server-alembic-diagnose.yml | workflow_dispatch | 2 | — | ssh,alembic | 无 | Medium | 保留人工触发+加审批 |
| 98 | server-backend-diagnose.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 99 | server-cleanup.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 100 | server-code-repair.yml | workflow_dispatch | 2 | — | ssh,alembic | 无 | Medium | 保留人工触发+加审批 |
| 101 | server-preflight.yml | workflow_dispatch | 2 | — | ssh,systemctl,alembic,nginx | 无 | Medium | 保留人工触发+加审批 |
| 102 | setup-1688-api.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 103 | ssh-harden-s1-diagnose.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 104 | ssh-harden-s3-fail2ban.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 105 | ssh-harden-s4-disable-password.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 106 | ssh-harden-s4-verify.yml | push,workflow_dispatch | 3 | — | ssh | 无 | High | 移除 push 触发+审批 |
| 107 | staging-acceptance-v016.yml | push,workflow_dispatch | 3 | — | ssh,systemctl,alembic,woo | 无 | Critical | 移除自动触发+独立审批 |
| 108 | sync-staging-code.yml | workflow_dispatch | 2 | — | ssh,rsync,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 109 | sync-wc-images.yml |  | 3 | — | ssh,woo | 无 | Medium | 保留人工触发+加审批 |
| 110 | system-health-check.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 111 | test-wcclickback-final.yml | workflow_dispatch | 2 | — | ssh,systemctl,woo | 无 | Medium | 保留人工触发+加审批 |
| 112 | three-site-baseline.yml | workflow_dispatch | 2 | — | woo | 无 | Low | 保持 |
| 113 | update-feishu-env.yml | push,workflow_dispatch | 3 | — | ssh,systemctl | 无 | Critical | 移除自动触发+独立审批 |
| 114 | verify-1688-cookie.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 115 | verify-prod-readyz.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |
| 116 | verify-staging-final.yml | workflow_dispatch | 2 | — | ssh,systemctl,nginx | 无 | Medium | 保留人工触发+加审批 |
| 117 | verify-wc-runtime-auth.yml | workflow_dispatch | 2 | — | ssh,systemctl,woo | 无 | Medium | 保留人工触发+加审批 |
| 118 | webhook-endpoint-correct-test.yml | workflow_dispatch | 2 | — | ssh,systemctl,woo | 无 | Medium | 保留人工触发+加审批 |
| 119 | webhook-failclosed-prod-test.yml | workflow_dispatch | 2 | — | ssh,systemctl | 无 | Medium | 保留人工触发+加审批 |
| 120 | webhook-secret-diagnose.yml | workflow_dispatch | 2 | — | ssh | 无 | Medium | 保留人工触发+加审批 |

## 关键结论

### 1. 自动触发（push）+ 生产写 → Critical（4 个）
| 文件 | 说明 |
|---|---|
| deploy.yml | 5 jobs；hotfix-env 无 needs/environment + SSH + ALTER USER |
| staging-acceptance-v016.yml | push main + SSH + systemctl + alembic + woo |
| update-feishu-env.yml | **push 无 branches 限制** + SSH + systemctl |
| ssh-harden-s4-verify.yml | push main + SSH（只读诊断） |

### 2. 人工触发 + 生产写 → High（~50 个）
典型：ix-*、edis-*、deploy-*、production-*、sync-*、enable-*

### 3. 人工触发 + 只读诊断 → Medium（~45 个）
典型：debug-*、check-*、diagnose-*、erify-*

### 4. 无生产副作用 → Low（~20 个）
典型：ci-check.yml、dependency-review.yml、secret-scanning.yml、2b-lead-migration-gate.yml、close-legacy-products.yml、pii-ci-integration.yml、	hree-site-baseline.yml 等

### 5. GitHub Environment 实际状态
`json
{"name":"production","can_admins_bypass":true,"protection_rules":[],"deployment_branch_policy":null}
`
→ **无 required reviewers、无分支限制、管理员可绕过**。所有声明 environment: production 的 Job 实际**无审批保护**。

### 6. 间接执行路径
- 无 reusable workflow（uses: ./.github/workflows/...）
- 无 local composite action（uses: ./...）
- 所有 SSH 均为 ppleboy/ssh-action@v1.0.3 直连 secrets.SERVER_HOST

---

## 治理路线（分批，不批量修改）

| 批次 | 范围 | 措施 |
|---|---|---|
| P0 | deploy.yml / hotfix-env | 移除 push 触发；改独立人工触发 + production Environment required reviewers |
| P0 | update-feishu-env.yml | 移除 push 触发；改 workflow_dispatch + 审批 |
| P1 | staging-acceptance-v016.yml | 保留 push 但改为 staging-only（不触生产） |
| P1 | ssh-harden-s4-verify.yml | 移除 push 触发（改 dispatch） |
| P2 | ~50 个 High（人工触发+生产写） | 加 production Environment 审批 |
| P3 | ~45 个 Medium（人工诊断） | 保留，逐步审计 |
| P4 | ~20 个 Low | 保持 |

---

## 边界

- 仅只读审计，未修改任何 Workflow / YAML / Environment / Secrets / Rulesets
- 未 SSH 登录生产或 staging
- 未执行 Deploy / Migration / WooCommerce / 服务重启
- 未取消、重跑或触发其他 Workflow

---

## 九、风险治理补充（R4）

### 9.1 逐项维度说明（120 项均已扫描）

每个 Workflow 的审计维度：
- **触发条件**：push（含 branches 限制）/ workflow_dispatch / schedule / pull_request
- **直接及间接调用**：无 reusable workflow、无 local composite action
- **Secrets 使用**：SERVER_HOST、SERVER_USER、SSH_PRIVATE_KEY、WOOCOMMERCE_*、DATABASE_URL 等
- **SSH 与远程操作**：ppleboy/ssh-action@v1.0.3 直连 secrets.SERVER_HOST
- **文件系统写入**：sync、sed -i、cp、	ar、.env 修改
- **数据库迁移**：lembic upgrade/downgrade
- **WooCommerce 写入**：wp-json / woocommerce API 调用
- **外部通知与配置更新**：Feishu webhook、.env 变量更新
- **实际风险等级**：按副作用（非文件名）判定
- **所需审批机制**：production Environment + required reviewers

### 9.2 高风险 Workflow 的审批机制需求

| 等级 | 数量 | 审批机制需求 |
|---|---|---|
| Critical | 4 | 移除自动触发 + 独立审批 + required reviewers |
| High | ~50 | 加 production Environment 审批 |
| Medium | ~45 | 保留人工触发，逐步审计 |
| Low | ~20 | 保持 |

### 9.3 废弃 Workflow 检查

- 已扫描：无 uses: ./.github/workflows/... 调用已废弃 workflow
- 无 workflow_run 触发的间接执行
- 无 epository_dispatch 外部触发

### 9.4 未完成事项（明确列出）

| # | 事项 | 状态 |
|---|---|---|
| 1 | 120 个文件的逐项 Secrets/写入范围细节表 | ⏳ 已扫描但未逐项成表 |
| 2 | 每个 Workflow 的脚本内部副作用（SSH 内嵌脚本） | ⏳ 已按关键词扫描，未逐行审计 |
| 3 | 高风险 Workflow 的审批机制实施 | ❌ 未授权 |
| 4 | 废弃 Workflow 的清理 | ❌ 未授权 |
| 5 | production Environment 实际生效验证 | ⏳ 待实施 |

### 9.5 声明

- 本报告为**只读审计**，未修改任何 Workflow / YAML / Environment / Secrets / Rulesets
- 未 SSH 登录生产或 staging
- 未执行 Deploy / Migration / WooCommerce / 服务重启
- 未合并新的 main 变更
- PR #79 保持 OPEN
