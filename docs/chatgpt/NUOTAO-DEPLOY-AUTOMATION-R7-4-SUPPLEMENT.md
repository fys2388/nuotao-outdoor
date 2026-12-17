# NUOTAO-DEPLOY-AUTOMATION-R7-4-SUPPLEMENT

> R7-4 补充：口径修正 + 2 项 UNKNOWN 源码核查
> 状态：**只读审计，未修改任何文件**
> 日期：2026-12-13
> Git commit：`e169b908273fa70a8d99c165ba8a5babada86fa6`

---

## 一、R7-4 报告 SHA-256

| 文件 | SHA-256 |
|---|---|
| `NUOTAO-DEPLOY-AUTOMATION-R7-4-B1-EXACT-RECONCILIATION.md` | **待计算**（见文末） |
| 本补充文件 | **待计算** |

---

## 二、口径修正（ChatGPT 要求）

### 修正 1：SSH=N ≠ Low

**8 个 SSH=N 文件**改为「**SSH-N：待确认实际副作用**」：

| # | 文件 | 原因 |
|---|---|---|
| 8 | `ci-check.yml` | 无 SSH，但需确认是否有外部 API/凭据使用 |
| 9 | `ci-required-gate.yml` | 同上 |
| 39 | `dependency-review.yml` | 同上 |
| 41 | `deploy-b2b-pages.yml` | 同上（可能有 Cloudflare API） |
| 66 | `pii-ci-integration.yml` | 同上 |
| 89 | `redis-public-verify.yml` | 同上 |
| 96 | `secret-scanning.yml` | 同上 |
| 112 | `three-site-baseline.yml` | 同上 |

**结论**：**不预先赋予 Low 等级**，待 R7-3-C 逐项确认。

### 修正 2：SSH=Y ≠ root/sudo

112 个 SSH Workflow 的权限范围需逐项确认：
- Secret 被引用（`env:` 或 `with:`）
- Secret 传递给 `appleboy/ssh-action`
- SSH 连接是否建立
- **远程命令以何种用户执行**
- 该用户是否拥有 root/sudo

**当前报告**：统一写"生产主机 root/sudo" → **过度概括**，需逐项确认。

### 修正 3：`set -x` 只是潜在风险

- `set -x` 是 shell 调试选项
- **是否启用**需逐脚本确认
- **是否在 Secret 展开后执行**需确认
- **输出是否脱敏**需确认
- **不能写成"已经打印了 Secrets"**

### 修正 4：Secret 生命周期区分

| 阶段 | 说明 |
|---|---|
| 1. Secret 在仓库中存在 | GitHub Secrets 配置 |
| 2. Workflow 引用了 Secret | `${{ secrets.XXX }}` |
| 3. Secret 传递给 Action/脚本 | `with:` 或 `env:` |
| 4. Secret 实际被目标命令消费 | SSH 脚本使用 |
| 5. Secret 是否可能被输出或泄露 | 日志/错误/Artifact/命令行 |

**当前报告**：合并为"使用" → 需区分。

---

## 三、UNKNOWN 核查（DSH 责任 2 项）

### 3.1 staging 的 DB 连接目标

**核查结果**：

```yaml
# staging-acceptance-v016.yml
# L4: Staging = /opt/nuotao/staging, port 8001, DB nuotao_staging
# L9: /opt/nuotao/staging/backend, whose .env points at nuotao_staging
# L61: echo "staging DB (nuotao_staging) reachable:"
# L62: sudo -u postgres psql -d nuotao_staging -tAc "SELECT current_database();"
# L203: _DB_URL = _settings.database_url
```

**结论**：
- staging 使用 `/opt/nuotao/staging/backend/.env` 的 `DATABASE_URL`
- 目标数据库：`nuotao_staging`
- **与生产隔离成立**（需确认 `.env` 实际内容，但代码层面指向 staging）

**注意**：路径是 `/opt/nuotao/staging`（**非 `/opt/nuotao-ai-os/staging`**）

### 3.2 Feishu `$ENV_FILE` 路径

**核查结果**：

```yaml
# update-feishu-env.yml L14-30
ENV_FILE=/opt/nuotao/backend/.env

echo "=== 1. 备份现有 .env ==="
cp $ENV_FILE ${ENV_FILE}.bak.$(date +%Y%m%d_%H%M%S)

echo "=== 2. 移除旧的 FEISHU_* 变量 ==="
sed -i '/^FEISHU_/d' $ENV_FILE

echo "=== 3. 写入新的 FEISHU_* 变量 ==="
printf 'FEISHU_APP_ID=%s\n' '${{ secrets.FEISHU_APP_ID }}' >> $ENV_FILE
printf 'FEISHU_APP_SECRET=%s\n' '${{ secrets.FEISHU_APP_SECRET }}' >> $ENV_FILE
printf 'FEISHU_CHAT_ID=%s\n' '${{ secrets.FEISHU_CHAT_ID }}' >> $ENV_FILE
printf 'FEISHU_CALLBACK_BASE_URL=%s\n' '${{ secrets.FEISHU_CALLBACK_BASE_URL }}' >> $ENV_FILE
```

**结论**：
- `ENV_FILE = /opt/nuotao/backend/.env`
- **注意**：与 `deploy.yml` 的 `/opt/nuotao-ai-os/backend/.env` **不同**
- **存在两套部署目录**：`/opt/nuotao/` 和 `/opt/nuotao-ai-os/`

**⚠️ 新发现**：部署目录不一致 → 需确认哪一套是实际生产

---

## 四、新发现：部署目录不一致

| Workflow | ENV_FILE 路径 |
|---|---|
| `deploy.yml` | `/opt/nuotao-ai-os/backend/.env` |
| `update-feishu-env.yml` | `/opt/nuotao/backend/.env` |

**风险**：两套目录 → 可能：
1. 一套是旧版本（遗留）
2. 或分别服务不同组件
3. **需 Owner/运维确认实际生产目录**

**状态**：**UNKNOWN（需 Owner/运维核查）**

---

## 五、R7-3 审计顺序（按 ChatGPT 裁定）

| 批次 | 范围 | 状态 |
|---|---|---|
| R7-3-A | 生产写入入口（`deploy.yml`、`update-feishu-env.yml` + R7-4 其他） | 待执行 |
| R7-3-B | 其余人工触发 + SSH/DB/WooCommerce | 待执行 |
| R7-3-C | 只读诊断 + SSH-N | 待执行 |
| R7-3-Final | 全量数量 + 风险等级对账（合计 120） | 待执行 |

**每批必须更新**：
- 已审计数量
- 未审计数量
- Critical/High/Medium/Low 数量
- UNKNOWN 数量
- 新发现的生产写入入口
- 有无未经审批的生产写入能力

**特别要求**：不把 UNKNOWN 强行归入 Low。

---

## 六、4 项 UNKNOWN 分工

| UNKNOWN | 责任方 | 状态 |
|---|---|---|
| PR #81 合并时 hotfix-env 是否执行 | **Owner/运维** | 待核查 |
| L280 历史日志是否暴露密码 | **Owner/运维** | 待核查 |
| staging DATABASE_URL 来源 | **DSH** | ✅ **已核查**（`nuotao_staging`） |
| Feishu ENV_FILE 路径 | **DSH** | ✅ **已核查**（`/opt/nuotao/backend/.env`） |

---

## 七、声明

- 只读审计，未修改任何文件
- 未 SSH 登录生产或 staging
- 未运行生产或 staging Workflow
- 未执行数据库命令、密码轮换、服务重启或文件同步
- 未创建 PR、未合并、未部署
- 历史日志未重新执行 Workflow 验证
- 未将真实密码复制到报告或聊天
- 生产自动部署保持冻结
