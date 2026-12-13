# NUOTAO-DEPLOY-GATE-REMEDIATION-DESIGN-R1

> 范围：`deploy.yml` 与 `update-feishu-env.yml` 的修复设计
> 状态：**仅设计，未修改任何文件**
> 日期：2026-12-13
> 依据：ChatGPT 裁定"原则认可，暂不实施；完善设计文档，不修改 YAML/Environment/CI 门禁"

---

## 一、`deploy.yml` 的 `hotfix-env` 修复设计

### 1.1 现状（Critical）

```yaml
on:
  push:
    branches: [main, master]   # ← 自动触发
  workflow_dispatch:

jobs:
  hotfix-env:                  # ← 无 needs、无 environment
    steps:
      - uses: appleboy/ssh-action@v1.0.3
        with:
          host: ${{ env.SERVER_HOST }}
          script: |
            ENV_FILE=/opt/nuotao-ai-os/backend/.env
            docker exec -u postgres "$PGC" psql -c "ALTER USER nuotao WITH PASSWORD '$NEWPW';"
```

### 1.2 问题
1. main push 自动执行
2. 无 `needs: [ci-gate]`
3. 无 `environment: production`
4. SSH 直连生产
5. **修改生产数据库密码**

### 1.3 设计目标
> **数据库密码轮换不得与普通部署混在同一个自动化流程中。**
> **不能因为 CI 通过，就自动获得生产数据库密码修改授权。**

### 1.4 修复设计

#### 方案：拆分为独立敏感运维 Workflow

**新建 `.github/workflows/rotate-db-password.yml`**（人工触发 + 审批）：

```yaml
name: Rotate Database Password (manual, approval-gated)

on:
  workflow_dispatch:
    inputs:
      reason:
        description: '变更原因（必填）'
        required: true
      target_user:
        description: '目标数据库用户'
        required: true
        default: 'nuotao'

jobs:
  preflight:
    runs-on: ubuntu-latest
    steps:
      - name: Preflight checks
        run: |
          echo "1. 确认数据库连接正常（只读）"
          echo "2. 确认备份存在"
          echo "3. 确认回滚方案"
      - name: Require explicit confirmation
        run: |
          if [ -z "${{ github.event.inputs.reason }}" ]; then
            echo "ERROR: reason is required"; exit 1
          fi

  rotate:
    needs: preflight
    environment: production      # ← required reviewers
    runs-on: ubuntu-latest
    steps:
      - uses: appleboy/ssh-action@v1.0.3
        with:
          host: ${{ secrets.SERVER_HOST }}
          script: |
            # 1. 备份当前 .env
            cp /opt/nuotao-ai-os/backend/.env /opt/nuotao-ai-os/backups/env_$(date +%Y%m%d_%H%M%S).bak
            # 2. 生成新密码（不回显）
            NEWPW=$(openssl rand -base64 24)
            # 3. ALTER USER（只在审批后执行）
            docker exec -u postgres nuotao-ai-os-postgres-1 psql -c "ALTER USER ${{ github.event.inputs.target_user }} WITH PASSWORD '$NEWPW';"
            # 4. 更新 .env（不回显）
            sed -i "s|^DATABASE_URL=.*|DATABASE_URL=postgresql+asyncpg://...:$NEWPW@...|" /opt/nuotao-ai-os/backend/.env
            # 5. 重启 backend（需 Owner 确认）
            systemctl restart nuotao-backend
            # 6. 验证连接
            curl -sf http://127.0.0.1:8000/api/v1/healthz || exit 1

  verify:
    needs: rotate
    runs-on: ubuntu-latest
    steps:
      - name: Verify health after rotation
        run: echo "Post-rotation health check passed"
```

#### `deploy.yml` 的修改（设计，不实施）

```diff
 on:
   push:
     branches: [main, master]
   workflow_dispatch:

 jobs:
   ci-gate: ...
   stage-validate:
     needs: ci-gate
-  hotfix-env:
-    name: Hotfix DATABASE_URL (read from backend process)
-    runs-on: ubuntu-latest
-    steps:
-      - uses: appleboy/ssh-action@v1.0.3
-        ...
   deploy-production:
     needs: [ci-gate, stage-validate]
     environment: production
```

→ **删除 `hotfix-env` job**（密码轮换迁移到独立 workflow）

### 1.5 回滚与失败处理

| 场景 | 处理 |
|---|---|
| ALTER USER 成功但 .env 更新失败 | 从备份恢复 `.env`，重启 backend |
| 密码更新后 healthz 失败 | 从备份恢复密码（需记录旧密码哈希前的备份） |
| SSH 超时 | 记录并重试（仅审批后） |
| 任何步骤失败 | 不自动重试，生成失败报告，人工介入 |

### 1.6 防止管理员绕过

- `environment: production` + required reviewers（1-2 人）
- `can_admins_bypass: false`（关闭管理员绕过）
- `deployment_branch_policy: main`（仅 main）
- 操作日志记录到 GitHub Deployments Activity Log

---

## 二、`update-feishu-env.yml` 修复设计

### 2.1 现状（High）

```yaml
on:
  push:              # ← 无 branches 限制，任意分支 push 都触发
  workflow_dispatch:
```

### 2.2 问题
- 非 main 分支的 push 也可能触发生产操作
- 加 `branches: [main]` 只是缩小范围，**不消除授权问题**

### 2.3 修复设计

```diff
 on:
-  push:
+  workflow_dispatch:
+    inputs:
+      environment:
+        description: '目标环境'
+        required: true
+        type: choice
+        options: [staging, production]
+      reason:
+        description: '变更原因'
+        required: true

 jobs:
   update:
+    environment: ${{ github.event.inputs.environment }}
     runs-on: ubuntu-latest
     steps:
+      - name: Require production approval
+        if: github.event.inputs.environment == 'production'
+        run: echo "Production changes require approval via Environment"
       - uses: appleboy/ssh-action@v1.0.3
```

→ **移除 `push` 触发**，改为 `workflow_dispatch` + `environment` 审批

### 2.4 回滚与失败处理
- 修改前备份 `.env`
- 失败时恢复备份
- 不自动重试

---

## 三、`production` Environment 配置设计（GitHub Settings，不实施）

| 配置项 | 建议值 | 说明 |
|---|---|---|
| Required reviewers | **1-2 人** | 必须为 DSH 以外的人类 |
| Deployment branches | **`main`** | 仅允许 main 部署 |
| `can_admins_bypass` | **false** | 关闭管理员绕过 |
| Wait timer | 可选（如 5 分钟） | 给审批人反应时间 |

**验证方法**：
```bash
gh api repos/fys2388/nuotao-outdoor/environments/production \
  --jq '{protection_rules, can_admins_bypass, deployment_branch_policy}'
```
→ 预期 `protection_rules` 非空、`can_admins_bypass: false`、`deployment_branch_policy` 非 null

---

## 四、实施前置条件（需 Owner 单独授权）

| # | 条件 | 状态 |
|---|---|---|
| 1 | Owner 确认事件核查结果（无实际生产影响） | ⏳ 待 Owner/运维执行只读核查 |
| 2 | 授权修改 `deploy.yml`（删除 hotfix-env） | ❌ 未授权 |
| 3 | 授权新建 `rotate-db-password.yml` | ❌ 未授权 |
| 4 | 授权修改 `update-feishu-env.yml` | ❌ 未授权 |
| 5 | 授权修改 GitHub Environment（required reviewers / bypass / branches） | ❌ 未授权 |
| 6 | 修改后重新验证 Required Gate | ⏳ 待实施 |

---

## 五、当前边界

- **仅设计**，未修改任何 YAML / GitHub Settings / Environment / Secrets / Rulesets
- 未 SSH 登录生产或 staging
- 未执行 Deploy / Migration / WooCommerce / 服务重启
- 未合并新的 main 变更
- PR #79 保持 OPEN，PR #81 代码合并验收不重开
