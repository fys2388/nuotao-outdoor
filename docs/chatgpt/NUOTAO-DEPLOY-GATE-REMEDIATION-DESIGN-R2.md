# NUOTAO-DEPLOY-GATE-REMEDIATION-DESIGN-R2

> 范围：`deploy.yml` 与 `update-feishu-env.yml` 的修复设计（R2 修订版）
> 状态：**仅设计，未修改任何文件**
> 日期：2026-12-13
> 依据：ChatGPT 裁定"原则认可，设计修改后再审"（R3 复核）

---

## 一、`deploy.yml` 的 `hotfix-env` 修复设计（R2 修订）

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
            docker exec -u postgres "$PGC" psql -c "ALTER USER nuotao WITH PASSWORD '$NEWPW';"
```

### 1.2 问题
1. main push 自动执行
2. 无 `needs: [ci-gate]`
3. 无 `environment: production`
4. SSH 直连生产
5. **修改生产数据库密码**

### 1.3 ChatGPT 裁定：自动化 Workflow 不批准

> "把敏感数据库凭据轮换变成了一个自动化部署任务，存在明显的安全和可用性风险。"

具体问题：
- "备份"新旧密码存在哪里？若放入 Artifact/日志/普通文件 → **新的凭据泄露面**
- `ALTER USER` 成功而 `.env` 更新失败 → 应用后续连接失败
- `.env` 更新成功而服务重启失败 → 运行状态不一致
- 回滚不能简单恢复备份文件；**数据库密码和应用配置必须保持一致**
- `healthz` 成功 ≠ 数据库连接、核心业务查询、后台任务都正常

### 1.4 修订后设计：独立人工运维 Runbook（**不实现为 Workflow**）

#### 1.4.1 前置条件（全部满足才可执行）

| # | 条件 | 责任方 |
|---|---|---|
| 1 | Owner 书面审批（含原因、目标用户、时间窗口） | Owner |
| 2 | 确认数据库连接正常（只读） | 运维 |
| 3 | 确认备份存在且可恢复 | 运维 |
| 4 | 确认回滚方案（含旧密码保留方式） | 运维 |
| 5 | 确认维护窗口（应用可短暂中断） | Owner |

#### 1.4.2 执行步骤（人工，非自动化）

```
步骤 1：记录当前状态
  - systemctl show nuotao-backend --property=ActiveEnterTimestamp,NRestarts
  - 记录当前 DATABASE_URL 的**哈希**（不记录明文）
  - 记录应用 healthz 状态

步骤 2：生成新密码（仅运维终端，不落盘）
  - NEWPW=$(openssl rand -base64 32)
  - 立即写入密码管理器（1Password / Vault），不写入任何文件

步骤 3：ALTER USER（单条命令）
  - docker exec -u postgres nuotao-ai-os-postgres-1 \
      psql -c "ALTER USER nuotao WITH PASSWORD '<NEWPW>';"

步骤 4：更新 .env（原子替换）
  - 备份当前 .env 到加密位置（非普通文件）
  - sed 替换 DATABASE_URL 中的密码部分
  - 校验新 DATABASE_URL 可解析（不打印明文）

步骤 5：重启 backend（Owner 确认后）
  - systemctl restart nuotao-backend
  - 等待 10s

步骤 6：验证（多层次）
  - curl -sf http://127.0.0.1:8000/api/v1/healthz
  - curl -sf http://127.0.0.1:8000/api/v1/readyz
  - 核心业务查询（如 OMS 列表只读）
  - 后台任务（outbox consumer）是否正常

步骤 7：失败处理
  - 若步骤 3 成功、4 失败 → 从密码管理器取旧密码，ALTER USER 回退
  - 若步骤 4 成功、5 失败 → 恢复 .env 备份，重启
  - 若步骤 6 失败 → 立即回滚 + Owner 通知
  - **任何失败不自动重试**

步骤 8：记录
  - 操作日志（脱敏）：时间、操作人、结果
  - 最终核对：healthz / readyz / 核心查询 / 后台任务
```

#### 1.4.3 `deploy.yml` 的修改（设计，不实施）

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

→ **删除 `hotfix-env` job**；密码轮换走独立 Runbook，**不实现为 Workflow**

#### 1.4.4 何时再考虑自动化

> "待实际运维流程经过验证，再决定是否需要自动化。"

- Runbook 至少人工执行 2-3 次
- 验证无副作用
- 再评估是否需要自动化（且必须有 production Environment 审批）

---

## 二、`update-feishu-env.yml` 修复设计（R2 修订）

### 2.1 现状（High）

```yaml
on:
  push:              # ← 无 branches 限制
  workflow_dispatch:
```

### 2.2 ChatGPT 裁定：动态 Environment 不批准

> "执行者可以通过输入选择不同 Environment，而不同 Environment 的保护规则可能不同。这样不能保证每次操作都经过 production 审批。"

### 2.3 修订后设计

```diff
 on:
-  push:
+  workflow_dispatch:
+    inputs:
+      reason:
+        description: '变更原因（必填）'
+        required: true

 jobs:
   update:
-    environment: ${{ inputs.environment }}
+    environment: production      # ← 固定，不可通过输入切换
     runs-on: ubuntu-latest
     steps:
       - name: Require reason
         run: |
           if [ -z "${{ github.event.inputs.reason }}" ]; then
             echo "ERROR: reason is required"; exit 1
           fi
       - uses: appleboy/ssh-action@v1.0.3
```

**修订要点**：
1. **移除 `push` 触发** → 仅 `workflow_dispatch`
2. **`environment: production` 固定**（不接受输入）
3. `reason` 必填
4. 生产操作范围明确限定
5. **不允许通过用户输入切换到未受保护的 Environment**

---

## 三、`production` Environment 配置设计（GitHub Settings，不实施）

| 配置项 | 建议值 | ChatGPT 裁定 |
|---|---|---|
| Required reviewers | 1-2 名人类审批者 | ✅ 认可 |
| Deployment branches | 仅 `main` | ✅ 认可 |
| `can_admins_bypass` | **false** | ✅ 建议 |
| 审批规则实际生效验证 | **必须** | ✅ 必须 |

**验证方法**：
```bash
gh api repos/fys2388/nuotao-outdoor/environments/production \
  --jq '{protection_rules, can_admins_bypass, deployment_branch_policy}'
```

---

## 四、实施前置条件（7 项，全部待授权）

| # | 条件 | 状态 |
|---|---|---|
| 1 | Owner 确认事件核查结果（无实际生产影响） | ⏳ 待 Owner/运维只读核查 |
| 2 | 授权修改 `deploy.yml`（删除 hotfix-env） | ❌ 未授权 |
| 3 | 授权修改 `update-feishu-env.yml`（移除 push + 固定 production） | ❌ 未授权 |
| 4 | 授权修改 GitHub Environment（required reviewers / bypass / branches） | ❌ 未授权 |
| 5 | 授权人工执行 DB 密码轮换 Runbook（如需要） | ❌ 未授权 |
| 6 | 修改后重新验证 Required Gate | ⏳ 待实施 |
| 7 | **ChatGPT 对最终修订设计和具体实施变更范围完成复核** | ⏳ 本次提交 |

---

## 五、当前边界

- **仅设计**，未修改任何 YAML / GitHub Settings / Environment / Secrets / Rulesets
- 未 SSH 登录生产或 staging
- 未执行 Deploy / Migration / WooCommerce / 服务重启
- 未合并新的 main 变更
- PR #79 保持 OPEN，PR #81 代码合并验收不重开
