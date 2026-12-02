# no-env-commits hook — 安全边界分析

- **审查对象**：commit `30fb717`（`scripts/security/check_no_env_in_commit.py`）
- **审查角色**：独立审查者
- **审查日期**：2026-12-03

---

## 1. 豁免范围的精确性

新增豁免 `DOC_TEXT_EXEMPT_SUFFIX = (".md", ".mdx", ".rst", ".adoc")`：

| 维度 | 评估 |
|---|---|
| 收录类型 | 仅 4 个**纯文本标记语言**（Markdown / MDX / reStructuredText / AsciiDoc） |
| 是否含 `.txt` | ❌ 不含 → `credentials.txt` / `server_credentials.txt` / `webhook_secret.txt` 仍拦截（实测 PASS） |
| 是否含 `.json` | ❌ 不含 → `credentials.json` 仍拦截（实测 PASS） |
| 是否含 `.yaml`/`.yml` | ❌ 不含 |
| 是否含 `.env` | ❌ 不含 → `.env` 系列仍拦截（实测 PASS） |
| 是否含 `.pem`/`.key`/`.p12` | ❌ 不含 → 证书/私钥仍拦截（实测 PASS） |
| 大小写 | `name.lower().endswith(...)`，无大小写绕过 |

**结论**：豁免范围精确、最小，只覆盖「天然是人类可读审计文档」的格式，未扩大到任何可能栖身真实凭据的类型。✅

## 2. `.env` 拦截是否受影响 —— **不受影响（已查清）**

这是本次审查最关键的一点，已通过读代码 + 实测双重确认：

- `main()` 的判断顺序为：
  1. `rel in ALLOW_EXACT`（模板放行）
  2. `rel in DENY_EXACT`（`.env`/`.env.local`/`.env.staging`/`.env.production`/`_local_dev.env` 精确拦截）
  3. `_matches_name(path)`（`DENY_NAME_GLOBS` 文件名启发式 —— **豁免逻辑只插在这里**）
  4. `path.name.endswith(DENY_SUFFIX)`（任何 `*.env` 后缀拦截）
- `.env` 的拦截走 **第 2 步（DENY_EXACT）和第 4 步（DENY_SUFFIX）**，**两条路径都不经过 `_matches_name()`**，因此新增的文档豁免**对 `.env` 拦截零影响**。
- **实测佐证**：`backend/.env` rc=1、`.env.production` rc=1、`_local_dev.env` rc=1 —— 全部仍被拦截。

**结论**：`.env` 拦截完全独立于被改动的函数，**未受任何削弱**。✅

## 3. 能否把恶意/敏感内容伪装成 `.md` 绕过？

**攻击设想**：攻击者把真实密钥写进 `leak.md`，借 `.md` 豁免提交。

**分析**：
- `.md` 豁免**只跳过「文件名」启发式**（`DENY_NAME_GLOBS`），**不跳过内容扫描**。
- 真实密钥的检测由两个**独立的内容扫描器**负责：
  - **gitleaks**（`run_gitleaks_staged.py`）：将 `git diff --staged` 通过 stdin 喂给 `gitleaks stdin`，**按 diff 内容匹配密钥规则，不区分文件扩展名** → `.md` 里的真实密钥照样命中并 FAIL（returncode 非 0 → 阻断提交）。
  - **detect-secrets**（`run_detect_secrets.py`）：第二道独立内容检测，同样扫描内容。
- 因此「伪装成 `.md` 藏真实密钥」会被内容扫描层捕获，**该攻击路径未打通**。

**残余风险（诚实评估，非本次改动引入）**：
- gitleaks 仅扫 **staged diff**，且 gitleaks **未安装时优雅放行**（`run_gitleaks_staged.py` 第 61–66 行：工具缺失 → warn + rc=0）。这意味着若开发者机器未装 gitleaks，内容扫描这一层会静默缺失 —— 但这是**既有设计**（为避免「缺工具即阻塞所有人」），与 30fb717 无关。CI 侧 `secret-scanning.yml` 的 gitleaks diff 扫描是第二道兜底。
- 高熵但无规则匹配的自定义密钥，内容扫描本就可能漏 —— 这是一切规则型扫描器的固有限制，非本次改动引入。

**结论**：`.md` 豁免**未提供任何绕过内容扫描的通道**；把敏感内容伪装成 `.md` 仍会被 gitleaks/detect-secrets 拦截。✅

## 4. 是否绕过其他 Secret Scanning 检查？

| 检查项 | 状态 |
|---|---|
| `gitleaks` hook 是否启用 | ✅ 启用（`.pre-commit-config.yaml` 第 36–41 行，`stages: [commit]`，无 skip） |
| `detect-secrets` hook 是否启用 | ✅ 启用（第 49–54 行，`stages: [commit]`，无 skip） |
| `no-env-commits` hook 是否启用 | ✅ 启用（第 59–64 行，`stages: [commit]`，`pass_filenames: true`） |
| 30fb717 是否改动 pre-commit 配置 | ❌ 未改动（`git show 30fb717 --name-only` 仅列出 hook 脚本本身） |
| 30fb717 是否改动 gitleaks/detect-secrets 脚本 | ❌ 未改动（runner 脚本均存在且未被该 commit 触碰） |
| 30fb717 是否禁用/跳过任何 hook | ❌ 未发现任何 skip / disable |

**结论**：三个安全 hook 全部保持 active；本次改动**只动了 `no-env-commits` 一个脚本**，未绕过、未削弱 gitleaks 与 detect-secrets。✅

## 5. 总体安全结论

1. **改动安全**：仅放宽「纯文本文档的文件名启发式」，未触碰任何内容扫描层，未削弱 `.env` / 私钥 / 凭据文件的拦截。
2. **改动精确**：豁免仅 4 个纯文本文档格式，`.txt`/`.json`/`.yaml`/`.env`/`.pem`/`.key` 均不在豁免列表。
3. **改动最小**：单一函数单一提前返回 + 一个常量，作用域严格限定在 `DENY_NAME_GLOBS` 检查路径。
4. **无绕过**：gitleaks（扫 staged diff，不分文件类型）+ detect-secrets 仍完整生效，`.md` 内容照样被扫。

**最终判定：30fb717 修改安全、精确、最小 —— PASS。未发现削弱安全拦截或绕过其他检查的行为。**

---

### 遗留观察（供 owner 参考，均非阻塞、非本次改动引入）

- **OBS-1**：`creds.json` / `secrets.yaml` / `token.yml` 等缩写命名或非 `.txt` 后缀的敏感文件，名字启发式覆盖不到，完全依赖内容扫描（详见测试矩阵 §D）。如需收紧可后续追加 glob，属独立增强。
- **OBS-2**：gitleaks 本地未安装时优雅放行，内容扫描依赖开发者装好工具 + CI 兜底。属既有设计。
- **OBS-3（事实核查）**：git 层面 `check_no_env_in_commit.py` 在 30fb717 是 **new file**（首入库），commit message 的「修复误拦」口径描述的是逻辑意图而非对仓库既有文件的就地修改。不影响安全性，如实记录。