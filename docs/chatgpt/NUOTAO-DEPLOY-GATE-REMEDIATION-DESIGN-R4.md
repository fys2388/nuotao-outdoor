# NUOTAO-DEPLOY-GATE-REMEDIATION-DESIGN-R4

> 范围：`deploy.yml` 与 `update-feishu-env.yml` 的修复设计（R4，按 R4 终审修订）
> 状态：**仅设计，未修改任何文件**
> 日期：2026-12-13
> 依据：ChatGPT R4 终审裁定（C1 原子性不准确、C2 删除 target）

---

## 一、C1：`hotfix-env` → 独立人工运维 Runbook（R4 修订）

### 1.1 修订要点（ChatGPT R4 终审）

> **"密码一致性：三步切换原子化，任一步失败立即回滚"这句话在技术上不准确。**
> 数据库 ALTER USER、文件系统 .env 原子替换、应用服务重启，属于三个不同的操作系统与服务边界，无法通过一个普通事务实现真正的跨系统原子提交。

→ 改为：**分阶段切换 + 状态检查点 + 可执行补偿回滚**

> **删除"回滚以数据库当前密码为准"表述**，改为：回滚以数据库凭据与应用配置恢复一致为目标。恢复旧凭据必须依赖事先建立的受控恢复材料及经过验证的补偿步骤，不能假定能够读取数据库当前密码。

### 1.2 分阶段切换设计

| 阶段 | 操作 | 失败处理 |
|---|---|---|
| **1. 保存旧凭据的受控恢复材料** | 从密码管理器取旧密码（不打印）；确认备份可恢复 | 不满足条件则**停止**，不进入阶段 2 |
| **2. 更新数据库凭据** | `ALTER USER nuotao WITH PASSWORD '<NEWPW>'` | 验证失败（连接测试）→ **恢复旧凭据**（ALTER USER 回退） |
| **3. 原子替换 .env** | `sed` 替换 `DATABASE_URL`；先 `cp` 到临时文件再 `mv`（原子） | 替换失败 → **恢复数据库旧凭据**（回到阶段 2 前状态） |
| **4. 重启应用服务** | `systemctl restart nuotao-backend` | 启动失败 → 执行预案（回滚 .env + 回退 DB 凭据） |
| **5. 多层次验证** | healthz / readyz / 核心查询 / 后台任务 | 不通过 → **停止业务放行**，执行恢复 |

### 1.3 状态检查点

每个阶段完成后记录状态（写入运维日志）：

```
STATE=stage1_done | stage2_done | stage3_done | stage4_done | stage5_done | failed
```

**失败后必须明确当前状态**，不能盲目重复执行 `ALTER USER`。

### 1.4 受控恢复材料

| 项 | 要求 |
|---|---|
| 旧凭据存储 | 密码管理器（1Password / Vault），**非普通文件** |
| 读取权限 | 仅运维负责人 + Owner |
| 备份加密 | 如 `gpg` |
| 备份文件权限 | `600` |
| 备份位置 | 非 Web 可访问目录 |
| 保留期限 | 轮换后 7 天（旧密码失效） |
| **禁止** | GitHub Artifact / 日志 / 普通文件 |

### 1.5 双向一致性验证

| 检查 | 方法 |
|---|---|
| 数据库 → .env | 用新 .env 的 DATABASE_URL 连接数据库（只读 `SELECT 1`） |
| .env → 应用 | 重启后 healthz / readyz |
| 应用 → 数据库 | 核心业务查询（如 OMS 列表只读） |
| 后台任务 | outbox consumer 日志 |

### 1.6 每个阶段的失败处理

| 阶段 | 失败场景 | 处理 |
|---|---|---|
| 1 | 备份不可恢复 | 停止，通知 Owner |
| 2 | ALTER USER 失败 | 保持原状态，报告 |
| 2 | 连接测试失败 | 回退到旧密码，报告 |
| 3 | .env 替换失败 | 恢复 DB 旧密码 |
| 4 | 服务启动失败 | 回滚 .env + 回退 DB 凭据 |
| 5 | 验证不通过 | 停止业务放行 + 恢复 |

### 1.7 回滚目标（修订）

> **回滚以数据库凭据与应用配置恢复一致为目标。**
> 恢复旧凭据必须依赖事先建立的受控恢复材料及经过验证的补偿步骤，**不能假定能够读取数据库当前密码**。

### 1.8 保留的原则（ChatGPT 予以保留）

- 密码备份加密
- 权限 600
- 非 Web 目录
- 不进入 Artifact 和日志

### 1.9 `deploy.yml` 的修改（设计，不实施）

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

---

## 二、C2：`update-feishu-env.yml` → 固定 production（R4 修订）

### 2.1 ChatGPT R4 终审

> **既然已经固定 production，就没有必要再提供 target 输入参数。建议直接删除 target。**
> 否则，未来维护人员可能误以为它是可配置的部署目标。

### 2.2 修订后设计（删除 target）

```yaml
name: Update Feishu ENV (manual, production-gated)

on:
  workflow_dispatch:
    inputs:
      reason:
        description: '变更原因（必填，≥10 字符）'
        required: true
        type: string

concurrency:
  group: feishu-env-update
  cancel-in-progress: false

jobs:
  update:
    environment: production          # 固定，不接受输入
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - name: Validate reason
        run: |
          if [ ${#INPUT_REASON} -lt 10 ]; then
            echo "ERROR: reason must be >= 10 chars"; exit 1
          fi
        env:
          INPUT_REASON: ${{ github.event.inputs.reason }}

      - name: Update Feishu env via SSH
        uses: appleboy/ssh-action@v1.0.3
        with:
          host: ${{ secrets.SERVER_HOST }}
          username: ${{ secrets.SERVER_USER }}
          key: ${{ secrets.SSH_PRIVATE_KEY }}
          script: |
            # 仅修改 Feishu 相关变量
            # 不触碰 DATABASE_URL / 其他 Secret
            ...
```

### 2.3 要点

| 项 | 设计 |
|---|---|
| 触发 | 仅 `workflow_dispatch`（删除 `push`） |
| Environment | **固定 `production`** |
| **target 输入** | **已删除** |
| reason 校验 | ≥ 10 字符（**不作为审批/授权依据**） |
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

### 3.2 实际生效验证要求（ChatGPT 明确）

必须验证：
1. **未审批不能执行生产步骤**
2. **非 main 分支不能通过保护**
3. **管理员不能绕过审批**
4. **审批通过后才能获取必要的生产 Secrets**
5. **测试不得触碰真实生产数据**

### 3.3 验证方法（只读）

```bash
# 1. 配置检查
gh api repos/fys2388/nuotao-outdoor/environments/production \
  --jq '{protection_rules, can_admins_bypass, deployment_branch_policy}'

# 2. 未审批场景（使用测试 workflow，不触生产数据）
#    预期：workflow 暂停在 "Waiting for approval"

# 3. 非 main 分支
#    预期：被 Environment 分支策略拒绝

# 4. 管理员绕过
#    预期：无法绕过（can_admins_bypass=false）
```

---

## 四、C4：授权边界（设计批准 vs 实施授权）

### 4.1 已批准（ChatGPT R4 终审）

- A-R3 文档修订（有条件通过）
- B 风险治理报告补充（未关闭）
- **C-R4 可进入下一阶段实施授权申请准备**（不代表已获实施授权）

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
| 7 | ChatGPT 对最终修订设计复核 | ✅ R4 通过（C 可进入申请准备） |

---

## 五、当前边界

- **仅设计**，未修改任何 YAML / GitHub Settings / Environment / Secrets / Rulesets
- 未 SSH 登录生产或 staging
- 未执行 Deploy / Migration / WooCommerce / 服务重启
- 未合并新的 main 变更
- PR #79 保持 OPEN，PR #81 代码合并验收不重开
- **生产部署自动触发保持冻结**
