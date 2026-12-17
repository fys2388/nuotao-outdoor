# NUOTAO-DEPLOY-AUTOMATION-B345-IMPLEMENTATION-PLANS-R1

> B3 审批机制、B4 废弃清理、B5 Environment 验证的实施方案（仅方案，不执行）
> 日期：2026-12-13

---

## 一、B3：审批机制实施方案

### 1.1 目标

为所有高风险 Workflow（Critical 4 + High ~50）建立可验证的审批门禁。

### 1.2 方案

#### 阶段 1：production Environment 保护（GitHub Settings）

```bash
# 需 Owner 授权后执行
gh api -X PUT repos/fys2388/nuotao-outdoor/environments/production \
  -f wait_timer=0 \
  --input - <<'JSON'
{
  "reviewers": [{"type": "User", "id": "<owner_user_id>"}],
  "deployment_branch_policy": {
    "protected_branches": true,
    "custom_branch_policies": false
  }
}
JSON

# 关闭管理员绕过
gh api -X PUT repos/fys2388/nuotao-outdoor/environments/production \
  -F can_admins_bypass=false
```

**验证**：
```bash
gh api repos/fys2388/nuotao-outdoor/environments/production \
  --jq '{protection_rules, can_admins_bypass, deployment_branch_policy}'
```

#### 阶段 2：Workflow 改造（需单独授权）

| Workflow | 改造 |
|---|---|
| `deploy.yml` | 删除 `hotfix-env` job |
| `update-feishu-env.yml` | 移除 `push` + 固定 `environment: production` |
| `staging-acceptance-v016.yml` | 移除 `push` 或改为 staging-only |
| `ssh-harden-s4-verify.yml` | 移除 `push` 触发 |
| ~50 个 High | 加 `environment: production` |

### 1.3 涉及配置与授权

| 操作 | 涉及 | 需 Owner 授权 |
|---|---|---|
| 修改 GitHub Environment | GitHub Settings | ✅ 是 |
| 修改 Workflow YAML | 仓库文件 | ✅ 是 |
| 修改 Rulesets | GitHub Settings | ✅ 是 |

### 1.4 验收标准

- 未审批时生产 Job 不能执行
- 非 main 分支不能通过门禁
- 管理员不能绕过审批
- 审批后才能进入生产操作步骤
- 测试不触碰真实生产数据

---

## 二、B4：废弃 Workflow 清理方案

### 2.1 目标

识别失效、重复、遗留的执行入口，避免它们成为绕过门禁的路径。

### 2.2 识别标准

| 标准 | 说明 |
|---|---|
| 长期失败 | 最近 10 次运行均失败 |
| 重复功能 | 多个 workflow 做同一件事（如 `fix-staging-*` 系列 10+ 个） |
| 一次性任务 | 文件名含 `debug-*`、`check-*`、`test-*` 且已完成 |
| 无触发记录 | 从未被触发 |

### 2.3 候选清理清单（示例）

| 类别 | 文件（示例） | 理由 |
|---|---|---|
| 重复修复 | `fix-staging-fastapi/port/gunicorn/uvicorn/venv/workers/pycache.yml`（7 个） | 功能重叠 |
| 调试残留 | `debug-staging-final/final2/health-final/router-code/router-types/routes/trace/uvicorn.yml`（8 个） | 一次性调试 |
| 诊断脚本 | `check-backend-*`、`check-db-schema`、`check-feishu-logs`（4 个） | 可能已过期 |
| Redis 系列 | `redis-*`（~25 个） | 大部分为一次性修复 |

### 2.4 清理流程

1. **只读盘点**（本报告）
2. Owner 审核清理清单
3. **授权后**删除文件
4. 验证无调用关系
5. 记录 Git 历史

### 2.5 涉及授权

| 操作 | 需 Owner 授权 |
|---|---|
| 删除 Workflow 文件 | ✅ 是 |
| 修改调用关系 | ✅ 是 |

---

## 三、B5：Environment 门禁验证方案

### 3.1 目标

证明 `production` Environment 的保护**实际生效**，而非仅 YAML 声明。

### 3.2 当前状态

```json
{
  "name": "production",
  "can_admins_bypass": true,
  "protection_rules": [],
  "deployment_branch_policy": null
}
```

→ **无任何保护**

### 3.3 验证方案（需授权后执行）

| # | 测试 | 方法 | 预期 |
|---|---|---|---|
| 1 | 未审批不能执行 | 触发 `deploy.yml` 的 `deploy-production` | 暂停在 "Waiting for approval" |
| 2 | 非 main 分支被拒 | 从测试分支触发 | Environment 分支策略拒绝 |
| 3 | 管理员不能绕过 | 管理员触发（不批准） | 仍暂停 |
| 4 | 审批后获 Secrets | 审批通过后 | 可读取 `SERVER_HOST` 等 |
| 5 | 测试不触真实数据 | 使用 staging 或 mock | 无生产影响 |

### 3.4 涉及授权

| 操作 | 需 Owner 授权 |
|---|---|
| 触发测试 workflow | ✅ 是 |
| 审批测试 | ✅ 是 |
| 查看 Environment 配置 | 只读（已授权） |

---

## 四、实施顺序（ChatGPT 建议）

| 阶段 | 执行者 | 交付 |
|---|---|---|
| R6-A | DSH | A 脱敏增强、最终命令核验 |
| R6-B1 | DSH | Secrets / 写入范围矩阵 |
| R6-B2 | DSH | SSH 脚本逐行审计 |
| R6-C | DSH | B3/B4/B5 实施方案与授权清单 |
| R7 | ChatGPT | 风险复核及实施授权裁定 |
| R8 | DSH | 经授权的门禁实施 |
| R9 | DSH | 实际门禁验证及最终证据 |
| Final | ChatGPT | 全量审计关闭裁定 |

---

## 五、当前边界

- 仅方案，未修改任何 Workflow / Environment / Secrets / Rulesets
- 未 SSH 登录生产或 staging
- 未执行 Deploy / Migration / WooCommerce / 服务重启
- 未合并新的 main 变更
- PR #79 保持 OPEN，PR #81 代码合并验收不重开
- **生产部署自动触发保持冻结**
