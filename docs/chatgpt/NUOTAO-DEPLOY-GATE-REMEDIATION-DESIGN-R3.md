# NUOTAO-DEPLOY-GATE-REMEDIATION-DESIGN-R3

> 范围：`deploy.yml` 与 `update-feishu-env.yml` 的修复设计（R3 最终版）
> 状态：**仅设计，未修改任何文件**
> 日期：2026-12-13
> 依据：ChatGPT R3 复核裁定（A/B 阶段通过，C 需修订）

---

## 一、C1：`hotfix-env` → 独立人工运维 Runbook（不进入自动部署 Workflow）

### 1.1 现状（Critical）

```yaml
on:
  push:
    branches: [main, master]   # ← 自动触发
jobs:
  hotfix-env:                  # ← 无 needs、无 environment
    steps:
      - uses: appleboy/ssh-action@v1.0.3
        script: |
          docker exec -u postgres "$PGC" psql -c "ALTER USER nuotao WITH PASSWORD '$NEWPW';"
```

### 1.2 设计决策

> **不实现为 GitHub Workflow。** 改为独立人工运维 Runbook。

理由（ChatGPT）：
- 备份密码存在 Artifact/日志/普通文件 → 新的凭据泄露面
- ALTER 成功而 .env 失败 → 应用连接失败
- .env 成功而重启失败 → 运行状态不一致
- 回滚不能简单恢复文件；数据库密码与应用配置必须一致
- healthz 成功 ≠ 数据库连接、核心业务查询、后台任务正常

### 1.3 Runbook（人工执行）

#### 前置条件（全部满足）

| # | 条件 | 责任方 |
|---|---|---|
| 1 | Owner 书面审批（原因、目标用户、时间窗口） | Owner |
| 2 | 数据库连接正常（只读） | 运维 |
| 3 | 备份存在且可恢复 | 运维 |
| 4 | 回滚方案确认（含旧密码保留方式） | 运维 |
| 5 | 维护窗口（应用可短暂中断） | Owner |

#### 执行步骤

```
步骤 1：记录当前状态
  systemctl show nuotao-backend --property=ActiveEnterTimestamp,NRestarts
  记录 DATABASE_URL 的 SHA-256（不记录明文）
  记录 healthz / readyz 状态

步骤 2：生成新密码（仅运维终端）
  NEWPW=$(openssl rand -base64 32)
  立即写入密码管理器（1Password / Vault）
  ⚠️ 不写入任何文件、不写入日志、不写入 GitHub

步骤 3：ALTER USER（单条命令）
  docker exec -u postgres nuotao-ai-os-postgres-1 \
    psql -c "ALTER USER nuotao WITH PASSWORD '<NEWPW>';"

步骤 4：原子替换 .env
  cp .env .env.bak.$(date +%Y%m%d_%H%M%S)   # 备份到加密位置
  sed -i 's|^DATABASE_URL=.*|DATABASE_URL=<new_url>|' .env
  # 校验新 URL 可解析（不打印明文）
  python -c "from urllib.parse import urlparse; urlparse(open('.env').read().split('DATABASE_URL=')[1].split('\n')[0])"

步骤 5：重启 backend（Owner 确认后）
  systemctl restart nuotao-backend
  sleep 10

步骤 6：多层次验证
  curl -sf http://127.0.0.1:8000/api/v1/healthz
  curl -sf http://127.0.0.1:8000/api/v1/readyz
  curl -sf http://127.0.0.1:8000/api/v1/oms/orders?limit=1   # 核心业务只读
  # 检查 outbox consumer 日志

步骤 7：失败处理（不自动重试）
  3 成功 / 4 失败 → 从密码管理器取旧密码，ALTER USER 回退
  4 成功 / 5 失败 → 恢复 .env 备份，重启
  6 失败 → 立即回滚 + Owner 通知

步骤 8：审计记录
  时间、操作人、原因、结果（脱敏）
  最终核对：healthz / readyz / 核心查询 / 后台任务
```

#### 密码一致性保证

- 密码只存在于：数据库 + 密码管理器 + 服务器 `.env`（加密备份）
- 三步切换（ALTER → .env → restart）必须**原子化**：任一步失败立即回滚
- 回滚以**数据库当前密码**为准，不是以文件备份为准

#### 备份安全

- `.env` 备份加密（如 `gpg` / Vault）
- 备份文件权限 `600`，存放于非 Web 可访问目录
- 备份保留期限：7 天（轮换后旧密码失效）
- **不备份到 GitHub Artifact / 日志 / 普通文件**

#### 回滚与审计

- 回滚脚本预先编写并测试
- 每次操作记录到运维日志（脱敏）
- Owner 收到操作完成通知（含结果摘要）

### 1.4 `deploy.yml` 的修改（设计，不实施）

```diff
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

→ **删除 `hotfix-env` job**；密码轮换走独立 Runbook

### 1.5 何时再考虑自动化

> "待实际运维流程经过验证，再决定是否需要自动化。"

- Runbook 人工执行 ≥ 3 次，无副作用
- 再评估是否自动化（且必须有 production Environment 审批）

---

## 二、C2：`update-feishu-env.yml` → 固定 production

### 2.1 现状（High）

```yaml
on:
  push:              # ← 无 branches 限制
  workflow_dispatch:
```

### 2.2 ChatGPT 裁定

> "执行者可以通过输入选择不同 Environment，而不同 Environment 的保护规则可能不同。"

### 2.3 设计

```yaml
name: Update Feishu ENV (manual, production-gated)

on:
  workflow_dispatch:
    inputs:
      reason:
        description: '变更原因（必填，≥10 字符）'
        required: true
        type: string
      target:
        description: '目标环境'
        required: true
        type: choice
        options: [production]        # ← 只允许 production
        default: production

concurrency:
  group: feishu-env-update
  cancel-in-progress: false          # ← 不允许并发

jobs:
  update:
    environment: production          # ← 固定，不接受输入切换
    runs-on: ubuntu-latest
    permissions:
      contents: read                 # ← 最小权限
    steps:
      - name: Validate reason
        run: |
          if [ ${#INPUT_REASON} -lt 10 ]; then
            echo "ERROR: reason must be >= 10 chars"; exit 1
          fi
        env:
          INPUT_REASON: ${{ github.event.inputs.reason }}

      - name: Update env via SSH
        uses: appleboy/ssh-action@v1.0.3
        with:
          host: ${{ secrets.SERVER_HOST }}
          username: ${{ secrets.SERVER_USER }}
          key: ${{ secrets.SSH_PRIVATE_KEY }}
          script: |
            # 仅允许修改 Feishu 相关变量
            # 不触碰 DATABASE_URL / 其他 Secret
            ...
```

### 2.4 要点

| 项 | 设计 |
|---|---|
| 触发 | 仅 `workflow_dispatch`（删除 `push`） |
| Environment | **固定 `production`**（不接受输入切换） |
| reason 校验 | ≥ 10 字符 |
| 最小权限 | `permissions: contents: read` |
| 并发控制 | `concurrency` + `cancel-in-progress: false` |
| Secrets 使用 | 仅审批后通过 Environment 注入 |
| 操作范围 | 仅 Feishu 变量，不触碰 DATABASE_URL |

---

## 三、C3：`production` Environment 配置

### 3.1 配置项

| 配置项 | 建议值 |
|---|---|
| Required reviewers | 1-2 名人类审批者 |
| Deployment branches | 仅 `main` |
| `can_admins_bypass` | **false** |
| Wait timer | 可选（如 5 分钟） |

### 3.2 实际生效测试方案（不执行真实生产写入）

```bash
# 测试 1：验证 protection_rules 非空
gh api repos/fys2388/nuotao-outdoor/environments/production \
  --jq '{protection_rules, can_admins_bypass, deployment_branch_policy}'
# 预期：protection_rules 含 required_reviewers；can_admins_bypass=false；deployment_branch_policy 含 main

# 测试 2：验证非 main 分支被拒
# 创建测试分支 → 尝试触发 production Environment 的 workflow
# 预期：workflow 被 Environment 分支策略拒绝

# 测试 3：验证管理员无法绕过
# 以管理员身份尝试触发（不批准）
# 预期：workflow 暂停在 "Waiting for approval"
```

> **测试不得以真实生产部署、数据库迁移或 WooCommerce 写入作为验证手段。**

---

## 四、C4：授权边界（设计批准 vs 实施授权）

### 4.1 已批准（ChatGPT R3 复核）

- A-R3 文档修订
- B 风险治理报告补充
- C-R3 最终设计文档

### 4.2 尚未批准

| # | 操作 | 状态 |
|---|---|---|
| 1 | 修改 `deploy.yml` | ❌ |
| 2 | 修改 `update-feishu-env.yml` | ❌ |
| 3 | 修改 GitHub `production` Environment | ❌ |
| 4 | 修改 GitHub Secrets | ❌ |
| 5 | SSH 生产主机 | ❌ |
| 6 | 执行数据库密码轮换 Runbook | ❌ |
| 7 | 执行生产部署或数据库迁移 | ❌ |
| 8 | WooCommerce 生产写入 | ❌ |

### 4.3 实施前置条件（7 项）

| # | 条件 | 状态 |
|---|---|---|
| 1 | Owner 确认事件核查结果 | ⏳ |
| 2 | 授权修改 `deploy.yml` | ❌ |
| 3 | 授权修改 `update-feishu-env.yml` | ❌ |
| 4 | 授权修改 GitHub Environment | ❌ |
| 5 | 授权执行 Runbook（如需） | ❌ |
| 6 | 修改后重新验证 Required Gate | ⏳ |
| 7 | ChatGPT 对最终修订设计复核 | ✅ **本轮通过** |

> **注意：第 7 项通过，不代表前六项自动通过。**

---

## 五、当前边界

- **仅设计**，未修改任何 YAML / GitHub Settings / Environment / Secrets / Rulesets
- 未 SSH 登录生产或 staging
- 未执行 Deploy / Migration / WooCommerce / 服务重启
- 未合并新的 main 变更
- PR #79 保持 OPEN，PR #81 代码合并验收不重开
