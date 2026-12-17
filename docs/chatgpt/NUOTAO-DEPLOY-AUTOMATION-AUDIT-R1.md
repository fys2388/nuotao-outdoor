# NUOTAO-DEPLOY-AUTOMATION-AUDIT-R1

> 审计范围：`.github/workflows/` 全部 Workflow 的自动部署触发点
> 状态：**只读审计完成，未修改任何文件**
> 日期：2026-12-13
> 触发事件：PR #81 合并后 `Deploy to Production (staging-gated)` 自动触发（已 cancel）

---

## 一、Workflow 文件清单

`ls .github/workflows/*.yml` → **120 个文件**（含 `.yaml` 0 个）。

按触发方式分类（扫描 `on:` 块）：

| 触发方式 | 数量（含组合） |
|---|---|
| `push` | 多数 |
| `pull_request` | 少数（ci-check 等） |
| `workflow_dispatch` | 多数（运维脚本） |
| `schedule` | 少数（backup-restore-test 等） |
| `workflow_run` | 0 |
| `repository_dispatch` | 0 |

> 完整 120 文件名见附录 A。

---

## 二、高风险 Workflow（push 触发 + 生产副作用）

扫描条件：`on.push` 且含 `ssh` / `rsync` / `systemctl` / `docker` / `alembic` / `nginx` 关键词。

| # | Workflow | 触发 | 副作用关键词 | 风险 |
|---|---|---|---|---|
| 1 | **`deploy.yml`** | push `[main, master]` + dispatch | ssh, rsync, systemctl, docker, alembic, nginx | **Critical** |
| 2 | `staging-acceptance-v016.yml` | push `[main]` + dispatch | ssh, systemctl, alembic | High |
| 3 | `ssh-harden-s4-verify.yml` | push `[main]` + dispatch | ssh | High |
| 4 | `update-feishu-env.yml` | **push（无 branches 限制）** + dispatch | ssh, systemctl | **High** |
| 5 | `deploy-b2b-pages.yml` | push `[main]` + dispatch | nginx（注释） | Medium |
| 6 | `ci-check.yml` | push `[main, master]` | alembic（测试用途） | Low |

---

## 三、重点专项：`deploy.yml`

### 3.1 Job 结构

| Job | `needs` | `environment` | 生产副作用 |
|---|---|---|---|
| `ci-gate`（L21） | — | — | 无（CI 检查） |
| `stage-validate`（L67） | `ci-gate` | — | staging 同步 + syntax + migration dry-run |
| **`hotfix-env`（L171）** | **无** | **无** | **SSH 直连生产 + `ALTER USER nuotao WITH PASSWORD`** |
| `deploy-production`（L655） | `[ci-gate, stage-validate]` | **`production`** | rsync + systemctl restart + nginx |

### 3.2 `hotfix-env` 详情（Critical）

```yaml
hotfix-env:
  name: Hotfix DATABASE_URL (read from backend process)
  runs-on: ubuntu-latest
  steps:
    - name: Hotfix .env via SSH
      uses: appleboy/ssh-action@v1.0.3
      with:
        host: ${{ env.SERVER_HOST }}
        script: |
          ENV_FILE=/opt/nuotao-ai-os/backend/.env
          EF=$(systemctl cat nuotao-backend | grep -oP 'EnvironmentFile=\K.*')
          PGCTX=$(docker inspect nuotao-ai-os-postgres-1 --format '{{range .Config.Env}}{{println .}}{{end}}')
          docker exec -u postgres "$PGC" psql -c "ALTER USER nuotao WITH PASSWORD '$NEWPW';"
```

**问题**：
1. **无 `needs`** → 不依赖 `ci-gate` / `stage-validate`
2. **无 `environment`** → 不经过 GitHub Environment 审批
3. **SSH 直连生产服务器**
4. **修改生产数据库密码**（`ALTER USER nuotao WITH PASSWORD`）
5. 读取 `.env`、Docker 容器环境

→ **main push 时自动执行生产数据库密码重置，完全绕过所有门禁。**

### 3.3 `deploy-production` 详情

```yaml
deploy-production:
  needs: [ci-gate, stage-validate]
  environment: production
```

- 有 `environment: production`（理论上可配置 required reviewers）
- **但 `hotfix-env` 不受其约束**
- 本次 run 中 `deploy-production` 被 cancel，未执行

### 3.4 本次 run（49058968946）证据

| Job | 结果 | 说明 |
|---|---|---|
| Hotfix DATABASE_URL | **failure** | SSH 连接超时（`appleboy` 报错），未完成生产修改 |
| Pre-deploy check | cancelled | 未执行 |
| Staging validation | cancelled | 步骤列表为空，**无证据显示 rsync 已执行** |
| **Deploy to Production** | **cancelled** | 未执行 |

**结论**：本次事件未造成生产修改；但 `hotfix-env` 的自动触发路径**仍然存在**。

---

## 四、自动触发路径图

```
push to main
  ├─ ci-gate ────────────────→ PASS
  ├─ stage-validate (needs: ci-gate) ──→ staging 同步 + migration dry-run
  ├─ hotfix-env (no needs, no env) ───→ SSH 生产 + ALTER USER ⚠️ Critical
  └─ deploy-production (needs: [ci-gate, stage-validate], env: production)
        └─ rsync + systemctl restart + nginx
```

**关键缺陷**：`hotfix-env` 与 `deploy-production` 是**并行的独立 Job**，前者无门禁。

---

## 五、风险分级

| 等级 | 项目 | 说明 |
|---|---|---|
| **Critical** | `deploy.yml` / `hotfix-env` | main push 自动 SSH 生产 + 改数据库密码，无门禁 |
| **High** | `update-feishu-env.yml` | push 无 branches 限制（任意分支）+ SSH + systemctl |
| **High** | `staging-acceptance-v016.yml` | push main + SSH + systemctl + alembic |
| **High** | `ssh-harden-s4-verify.yml` | push main + SSH（当前 failure，0s） |
| **Medium** | `deploy-b2b-pages.yml` | push main + nginx（可能是 Cloudflare Pages 静态部署） |
| **Low** | `ci-check.yml` | push + alembic（仅测试） |

---

## 六、建议修复方案（**需 Owner 单独批准，本轮未修改**）

| # | 建议 | 涉及 |
|---|---|---|
| 1 | 为 `hotfix-env` 增加 `needs: [ci-gate]` + `environment: production` | `deploy.yml` |
| 2 | 或将 `hotfix-env` 改为仅 `workflow_dispatch`（去掉 `push` 触发） | `deploy.yml` |
| 3 | 为 `update-feishu-env.yml` 增加 `branches: [main]` 限制 | 该文件 |
| 4 | 确认 `deploy-production` 的 `environment: production` 已配置 required reviewers | GitHub 设置 |
| 5 | 审计其余 114 个 workflow 的 `workflow_dispatch` 生产操作（人工触发风险） | 全部 |

---

## 七、权限边界

- 本次**仅只读审计**：未修改/删除/禁用任何 Workflow
- 未修改 YAML、CI Gate、Branch Protection、Rulesets、Environment、Secrets、Variables、Permissions
- 未取消、重跑或触发其他 Workflow（仅此前的保护性 cancel）
- 未 SSH 登录生产或 staging 主机
- 未执行 Deploy / Migration / WooCommerce 写入 / 服务重启

---

## 八、补充审计（R2 补齐）

### 8.1 GitHub Environment 实际设置（关键）

```bash
gh api repos/fys2388/nuotao-outdoor/environments
```

```json
{
  "total_count": 1,
  "environments": [{
    "name": "production",
    "created_at": "2026-09-08T06:48:48Z",
    "updated_at": "2026-09-08T06:48:48Z",
    "can_admins_bypass": true,
    "protection_rules": [],
    "deployment_branch_policy": null
  }]
}
```

**Critical 结论**：
- `protection_rules: []` → **没有 required reviewers，没有任何审批保护**
- `can_admins_bypass: true` → 管理员可绕过
- `deployment_branch_policy: null` → 无分支限制

→ 即使 `deploy-production` 声明了 `environment: production`，**实际上没有任何审批门禁**。

### 8.2 误报排除

| 报告项 | 结论 |
|---|---|
| `deploy-b2b-pages.yml` 的 `nginx` | **误报**：L6 为注释 `# ... which nginx proxies to`，不是可执行步骤 |
| `ci-check.yml` 的 `alembic` | 测试用途，非生产迁移 |
| `deploy.yml:L30` 的 `ENVIRONMENT: test` | 是 env 变量，不是 `environment:` 声明 |

### 8.3 全量索引（120 文件）

- 全部 120 个 `.yml` 已枚举
- **无** reusable workflow（`uses: ./.github/workflows/...`）
- **无** local composite action（`uses: ./...`）
- `environment:` 仅出现在 `deploy.yml:L658`（`deploy-production`）
- 间接执行路径：**不存在**（无 reusable/local action）

### 8.4 `workflow_dispatch` + 生产副作用汇总

扫描结果：约 **100 个** workflow 含 `workflow_dispatch` + SSH/生产副作用。这些均为**人工触发**，风险低于自动触发，但仍是生产操作入口。

典型类别：
- 诊断类（`debug-*`、`check-*`、`diagnose-*`）：~40 个
- 修复类（`fix-*`、`redis-*`）：~30 个
- 部署类（`deploy-*`、`production-*`、`sync-*`）：~15 个
- 运维类（`server-*`、`ssh-harden-*`、`system-*`）：~15 个

> 完整清单见审计脚本输出（120 文件 × 触发器/Jobs/副作用）。

---

## 附录 A：Workflow 文件清单（120）

见 `ls .github/workflows/*.yml` 输出，按字母序：
`b2b-lead-migration-gate.yml` … `webhook-secret-diagnose.yml`（完整列表见仓库）
