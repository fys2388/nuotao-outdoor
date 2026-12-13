# NUOTAO-DEPLOY-AUTOMATION-R7-2-CRITICAL-WORKFLOWS-AUDIT

> 四个 Critical Workflow 的只读逐行审计
> 状态：**只读审计，未修改任何文件**
> 日期：2026-12-13
> Git commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

---

## 一、四个 Workflow 清单

| # | 文件 | 行数 | SHA-256 | 触发 |
|---|---|---|---|---|
| 1 | `deploy.yml` | **656** | `972E2E4EB4EC7B37FAE4E75FC2233B2AFC4B772378CAA36E9E6F4C19208253B9` | `push [main, master]`（**无限制**）+ `workflow_dispatch` |
| 2 | `staging-acceptance-v016.yml` | **496** | `A560B927143652435F7941C6B82A3630FC24B7EBD33A3D25B57A07F247D644F2` | `push [main]`（**commit message 含 `TRIGGER-STAGING-ACCEPTANCE`**）+ `workflow_dispatch` |
| 3 | `update-feishu-env.yml` | **52** | `BC58AA7D9AD63A2CDF02DA7762FE449A4850996A5CC0DB5B85BD283D536E0E9A` | `push paths: [.github/workflows/update-feishu-env.yml]`（**仅改自身文件**）+ `workflow_dispatch` |
| 4 | `ssh-harden-s4-verify.yml` | **84** | `E5835BAD16194C7B429EF51F7F1535D0728B49B5790A482915021AD9A8AA4268` | `push [main] paths: [...ssh-harden-s4-verify.yml, ssh-harden-s3-fail2ban.yml]`（**仅改相关文件**）+ `workflow_dispatch` |

---

## 二、逐项审计

### 2.1 `deploy.yml`（656 行）—— Critical

**Job 结构**：
| Job | needs | environment | 副作用 |
|---|---|---|---|
| `ci-gate`（L21） | — | — | 无 |
| `stage-validate`（L67） | ci-gate | — | staging rsync + migration dry-run |
| **`hotfix-env`（L171）** | **无** | **无** | **SSH + ALTER USER + 密码明文日志** |
| `deploy-production`（L655） | [ci-gate, stage-validate] | production（**无 required reviewers**） | rsync + restart + nginx |

**SSH 目标**：`secrets.SERVER_HOST`（生产）

**Secrets 链**：`SERVER_HOST` → `SERVER_USER` → `SSH_PRIVATE_KEY` → 远程命令

**写入行为**：
- `rsync -a --delete`（L96）
- `ALTER USER` ×3（L288/291/303）
- `systemctl restart` ×3（L549/570/625）

**凭据暴露**：
- L280 密码明文日志（**Critical**）
- L231-240 历史备份提取密码（**Critical**）
- L288/291/303 命令行参数（**Critical**）

**审批门禁**：`hotfix-env` 无任何门禁

**绕过路径**：`workflow_dispatch` 也可触发（无审批）

**结论**：**Critical 成立**（5 项）

---

### 2.2 `staging-acceptance-v016.yml`（496 行）—— 降为 Medium

**触发条件**（关键）：
```yaml
# L26
push:
  # Auto-trigger only for a commit whose message carries the marker
  # A docs commit "TRIGGER-STAGING-ACCEPTANCE: v0.16" runs it.
  branches: [main]
```

**Job 条件**：
```yaml
# L43, L47
if: github.event_name != 'push' || contains(github.event.head_commit.message, 'TRIGGER-STAGING-ACCEPTANCE')
```

**Job 结构**：
| Job | needs | environment | 副作用 |
|---|---|---|---|
| `staging-acceptance`（L38） | — | — | SSH + staging DB migration |

**SSH 目标**：`secrets.SERVER_HOST`

**写入行为**（**仅 staging**）：
- L60 `systemctl status nuotao-backend-staging`（**只读**）
- L62 `psql -d nuotao_staging`（**staging DB**）
- L69 `alembic current`（只读）
- L70-71 `alembic upgrade head`（**staging migration**）

**目标隔离**：`nuotao_staging` 数据库 + `nuotao-backend-staging` 服务 → **与生产隔离**

**审批门禁**：无 `environment`，但 push 有 message 标记限制

**结论**：**Medium**（原 Critical 降级）
- 理由：push 需 commit message 标记 + 仅操作 staging DB

**建议**：加 `environment: staging`（或移除 push 触发）

---

### 2.3 `update-feishu-env.yml`（52 行）—— 降为 High

**触发条件**：
```yaml
# L4
push:
  paths:
    - '.github/workflows/update-feishu-env.yml'
```

**Job 结构**：
| Job | needs | environment | 副作用 |
|---|---|---|---|
| `update-env`（L10） | — | — | SSH + `.env` 修改 + **重启生产** |

**SSH 目标**：`secrets.SERVER_HOST`

**写入行为**：
- L29 `sed -i '/^FEISHU_/d' $ENV_FILE`（修改 `.env`）
- L43 `systemctl restart nuotao-backend`（**重启生产**）

**审批门禁**：**无**（无 `environment`）

**结论**：**High**（原 Critical 降级）
- 理由：push 仅改自身文件时触发（频率低），但仍可重启生产且无审批

**建议**：移除 push 触发 + 固定 `environment: production`（见 C-R4）

---

### 2.4 `ssh-harden-s4-verify.yml`（84 行）—— 降为 Medium

**触发条件**：
```yaml
# L8
push:
  branches: [main]
  paths:
    - '.github/workflows/ssh-harden-s4-verify.yml'
    - '.github/workflows/ssh-harden-s3-fail2ban.yml'
```

**Job 结构**：无显式 job 名（SSH 在 L20）

**SSH 目标**：`secrets.SERVER_HOST`

**写入行为**：未发现 `systemctl` / `rsync` / `psql`（当前 SSH 只读验证）

**审批门禁**：无

**结论**：**Medium**（原 Critical 降级）
- 理由：push 仅改相关文件时触发 + SSH 只读

**建议**：移除 push 触发（改 `workflow_dispatch` only）

---

## 三、风险修正汇总

| Workflow | 原等级 | 修正 | 理由 |
|---|---|---|---|
| `deploy.yml` | Critical | **Critical** | push 无限制 + 5 项 Critical |
| `staging-acceptance-v016.yml` | Critical | **Medium** | message 标记 + staging 隔离 |
| `update-feishu-env.yml` | Critical | **High** | 仅改自身文件 + 无审批 + 重启生产 |
| `ssh-harden-s4-verify.yml` | Critical | **Medium** | 仅改相关文件 + SSH 只读 |

**Critical 实际数量：1 个**（`deploy.yml`）

---

## 四、跨 Workflow 触发关系

```
push to main
  ├─ deploy.yml（无限制）→ Critical
  ├─ staging-acceptance-v016.yml（message 标记）→ Medium
  ├─ update-feishu-env.yml（仅改自身）→ High
  └─ ssh-harden-s4-verify.yml（仅改相关）→ Medium
```

**无间接调用**：
- 无 `uses: ./.github/workflows/...`
- 无 `workflow_run`
- 无 `repository_dispatch`

**结论**：四个 Workflow 相互独立，无间接触发链。

---

## 五、生产与 staging 隔离

| Workflow | 目标 | 隔离 |
|---|---|---|
| `deploy.yml` | 生产（`/opt/nuotao-ai-os/`）+ staging 子目录 | staging 隔离，生产无审批 |
| `staging-acceptance-v016.yml` | **staging DB**（`nuotao_staging`）+ staging 服务 | ✅ 隔离 |
| `update-feishu-env.yml` | **生产** `.env` + 生产服务 | ❌ 无隔离 |
| `ssh-harden-s4-verify.yml` | 生产 SSH（只读） | ❌ 无隔离 |

---

## 六、凭据暴露风险

| Workflow | 暴露点 | 风险 |
|---|---|---|
| `deploy.yml` | L280 密码明文日志、L231-240 备份提取、L288/291/303 命令行 | **Critical** |
| `staging-acceptance-v016.yml` | 未发现明文密码输出 | Low |
| `update-feishu-env.yml` | 未发现明文密码输出 | Low |
| `ssh-harden-s4-verify.yml` | 未发现 | Low |

---

## 七、审批门禁现状

| Workflow | environment | required reviewers | 结论 |
|---|---|---|---|
| `deploy.yml` | `production`（仅 `deploy-production`） | **无**（`protection_rules: []`） | 无有效门禁 |
| `staging-acceptance-v016.yml` | 无 | — | 无门禁 |
| `update-feishu-env.yml` | 无 | — | 无门禁 |
| `ssh-harden-s4-verify.yml` | 无 | — | 无门禁 |

**结论**：**四个 Workflow 均无有效审批门禁**。

---

## 八、尚未确认事项（UNKNOWN）

| # | 事项 | 状态 |
|---|---|---|
| 1 | `deploy.yml` 的 `hotfix-env` 在 PR #81 合并时是否已执行部分生产修改 | ⏳ 待 Owner/运维只读核查 |
| 2 | 历史 GitHub Actions 日志中是否已泄露密码（L280） | ⏳ 需评估历史运行日志 |
| 3 | `staging-acceptance` 的 `alembic upgrade head` 是否可能误连生产 DB | ⏳ 需确认 `DATABASE_URL` 来源 |
| 4 | `update-feishu-env` 的 `$ENV_FILE` 具体路径 | ⏳ 需查看 L14-30 完整脚本 |

---

## 九、修复建议（需 Owner 授权）

| # | 建议 | 涉及 |
|---|---|---|
| 1 | `deploy.yml`：删除 `hotfix-env` job | deploy.yml |
| 2 | `deploy.yml`：删除 L280 密码输出 + L279 弱密码回退 | deploy.yml |
| 3 | `deploy.yml`：删除 L231-240 备份密码提取 | deploy.yml |
| 4 | `staging-acceptance-v016.yml`：移除 push 或加 `environment: staging` | 该文件 |
| 5 | `update-feishu-env.yml`：移除 push + 固定 `environment: production` | 该文件 |
| 6 | `ssh-harden-s4-verify.yml`：移除 push（改 dispatch only） | 该文件 |
| 7 | GitHub Environment：配置 required reviewers + `can_admins_bypass: false` | GitHub Settings |

---

## 十、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未执行 Workflow / 部署 / 数据库命令 / 生产验证
- 未修改 GitHub Environment / Secrets / Rulesets
- 未提交代码，未创建 PR，未合并
- 生产自动部署保持冻结
