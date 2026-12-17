# NUOTAO-DEPLOY-AUTOMATION-R7-3-A-SUPPLEMENT

> R7-3-A 补充修正：统计口径与写入目标分类
> 状态：**只读审计，未修改任何文件**
> 日期：2026-12-13
> Git commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

---

## 一、修正 1：51 个改为「写入行为候选 Workflow」

### 7 类写入目标分类

| 分类 | 定义 | 数量 | 文件 |
|---|---|---|---|
| **Production-write** | 有证据证明目标是生产环境 | **2** | `deploy.yml`、`update-feishu-env.yml` |
| **Staging-write** | 目标明确为 staging | **1** | `staging-acceptance-v016.yml` |
| **Environment-dependent** | 目标由运行时配置决定，尚未确认 | **~10** | `db-migration-and-scheduler`、`enable-staging`、`hotdeploy-seedream5-i2i`、`production-deploy`、`server-code-repair` 等 |
| **External-API-write** | 通过 API 修改外部系统 | **7** | `check-backend-emergency`、`deploy-verify-wcclickback`、`diagnose-wcclickback-500`、`p1-batch-fill-activation`、`test-wcclickback-final`、`webhook-endpoint-correct-test`、`webhook-failclosed-prod-test` |
| **Local/repository-write** | 仅修改 Runner 或 Git 仓库 | **~7** | `ci-check`、`ci-required-gate`、`persistence-verification`、`b2b-lead-migration-gate`、`production-precheck` 等 |
| **Read-only** | 证据证明无写入副作用 | **0**（待 R7-3-B 确认） | — |
| **UNKNOWN** | 目标或副作用尚未确认 | **~24** | 其余 `fix-staging-*`、`debug-staging-*`、`redis-*` 等 |

**只有 Production-write 类（2 个）计入已确认生产写入入口。**

---

## 二、修正 2：风险等级 provisional 标记

| 等级 | 数量（provisional） | 说明 |
|---|---|---|
| Critical | 1 | `deploy.yml` |
| High | 6 | DB-migration + 生产写入候选 |
| Medium | ~40（**近似**） | service/sed-i/API-write |
| SSH-N | 8 | 待确认实际副作用 |
| 未审计 | 69 | 未完成副作用审计 |

**明确**：以上为 **provisional（初步分类）**，R7-3-Final 时按 120 个唯一文件重新对账。

**1 + 6 + 40 = 47 ≠ 51** → 需 R7-3-B 逐项审计后精确。

---

## 三、修正 3：69 个未命中关键词 = 未完成副作用审计

**不能归类为 Low**。

| 项 | 说明 |
|---|---|
| 69 个文件 | 未命中 `systemctl`/`psql`/`rsync` 等关键词 |
| 不等于 | 已证明安全 |
| 仍可能 | 通过 Action、Python、Shell、HTTP API、间接 Workflow 调用产生副作用 |
| 标记 | **「未完成副作用审计」** |

---

## 四、修正 4：8 个 SSH-N 继续逐项检查

| # | 文件 | 待检查 |
|---|---|---|
| 8 | `ci-check.yml` | 是否有外部 API/凭据 |
| 9 | `ci-required-gate.yml` | 同上 |
| 39 | `dependency-review.yml` | 同上 |
| 41 | `deploy-b2b-pages.yml` | Cloudflare API？ |
| 66 | `pii-ci-integration.yml` | 同上 |
| 89 | `redis-public-verify.yml` | 同上 |
| 96 | `secret-scanning.yml` | 同上 |
| 112 | `three-site-baseline.yml` | 同上 |

---

## 五、修正 5：Environment 管理员绕过纳入门禁风险矩阵

| 配置 | 当前值 | 风险 |
|---|---|---|
| `protection_rules` | `[]` | **无 required reviewers** |
| **`can_admins_bypass`** | **`true`** | **管理员可绕过审批** |
| `deployment_branch_policy` | `null` | 无分支限制 |

**ChatGPT 裁定**：
> "`can_admins_bypass: true` 比单纯没有 required reviewers 更值得重视：**管理员绕过能力也没有关闭**。应列为生产门禁整改的优先事项。"

**门禁风险矩阵**：
| 风险 | 等级 | 整改优先级 |
|---|---|---|
| 无 required reviewers | Critical | P0 |
| **管理员可绕过** | **Critical** | **P0** |
| 无分支限制 | High | P1 |

---

## 六、Owner/运维命令清单补充

### 补充要求 1：systemctl 输出脱敏

```bash
# 只输出非敏感字段，过滤含 SECRET/TOKEN/PASSWORD/KEY 的行
systemctl show nuotao-backend.service --property=FragmentPath,WorkingDirectory,EnvironmentFiles,ExecStart,User
systemctl cat nuotao-backend.service | grep -viE 'SECRET|TOKEN|PASSWORD|KEY|CREDENTIAL'
```

### 补充要求 2：`/proc/.../cwd` 的局限

> `/proc/.../cwd` 只能证明进程当前工作目录，**不能单独证明进程读取的所有配置文件**。应与 systemd `EnvironmentFiles`、`ExecStart` 及应用配置加载逻辑交叉验证。

```bash
# 1. 进程工作目录（辅助）
ls -l /proc/$(systemctl show -p MainPID --value nuotao-backend)/cwd 2>/dev/null

# 2. systemd EnvironmentFiles（主证据）
systemctl show nuotao-backend.service --property=EnvironmentFiles

# 3. 应用配置加载逻辑（源码）
grep -rn "dotenv\|load_dotenv\|\.env" backend/app/core/config.py backend/app/main.py 2>/dev/null | head -10
```

---

## 七、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未运行任何 Workflow
- 未执行数据库命令、服务重启、密码轮换或文件同步
- 未修改 GitHub Environment / Secrets / Rulesets
- 未创建 PR、未提交代码、未合并
- 生产自动部署保持冻结
- 未输出 `.env` 内容、密码、Token 或连接字符串

---

## 八、报告 SHA-256

| 文件 | SHA-256 |
|---|---|
| 本补充 | 待计算（见提交） |
