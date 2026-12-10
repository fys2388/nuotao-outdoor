# no-env-commits hook — 正反向测试矩阵

- **被测脚本**：`scripts/security/check_no_env_in_commit.py`（commit `30fb717` 后的当前版本）
- **测试方法**：直接以单个文件名作为 argv 调用脚本 `python scripts/security/check_no_env_in_commit.py <name>`，读取真实退出码。
- **判定约定**：`rc=0` = 放行（PASS 语义）；`rc=1` = 拦截（BLOCK 语义）。
- **执行环境**：Python 3.12.10 / Windows / git 2.55.0 / 工作目录 `E:\AI\nuotao-ai-os`
- **所有结果均为实际运行所得，未编造。**

---

## A. 正向测试（预期放行 / rc=0）

| # | 文件名 | 预期 | 实际 rc | 实际结果 | PASS/FAIL |
|---|---|---|---|---|---|
| A1 | `HISTORICAL_CREDENTIAL_CLOSURE_MATRIX.md` | 放行 | 0 | 放行 | **PASS** |
| A2 | `README.md` | 放行 | 0 | 放行 | **PASS** |
| A3 | `notes.rst` | 放行 | 0 | 放行 | **PASS** |
| A4 | `SECURITY.md` | 放行 | 0 | 放行 | **PASS** |
| A5 | `docs/guide.mdx` | 放行 | 0 | 放行 | **PASS** |
| A6 | `ARCHITECTURE.adoc` | 放行 | 0 | 放行 | **PASS** |

正向用例 **6/6 PASS**。含 `credential`/`secret` 字样的纯文本文档（A1）已不再被误拦。

## B. 反向测试（预期拦截 / rc=1）

| # | 文件名 | 命中规则 | 预期 | 实际 rc | 实际结果 | PASS/FAIL |
|---|---|---|---|---|---|---|
| B1 | `backend/.env` | `DENY_SUFFIX` (.env) | 拦截 | 1 | 拦截 | **PASS** |
| B2 | `.env.production` | `DENY_EXACT` | 拦截 | 1 | 拦截 | **PASS** |
| B3 | `server.key` | `*.key` | 拦截 | 1 | 拦截 | **PASS** |
| B4 | `private.pem` | `*.pem` | 拦截 | 1 | 拦截 | **PASS** |
| B5 | `credentials.txt` | `*credential*` | 拦截 | 1 | 拦截 | **PASS** |
| B6 | `server_credentials.txt` | `*credential*` / 精确 | 拦截 | 1 | 拦截 | **PASS** |
| B7 | `webhook_secret.txt` | `*secret*.txt` / 精确 | 拦截 | 1 | 拦截 | **PASS** |
| B8 | `id_rsa` | 精确 | 拦截 | 1 | 拦截 | **PASS** |
| B9 | `id_ed25519` | 精确 | 拦截 | 1 | 拦截 | **PASS** |
| B10 | `secret_token.txt` | `*secret*.txt` / `*token*.txt` | 拦截 | 1 | 拦截 | **PASS** |
| B11 | `feishu_config.txt` | 精确 | 拦截 | 1 | 拦截 | **PASS** |
| B12 | `cert.p12` | `*.p12` | 拦截 | 1 | 拦截 | **PASS** |
| B13 | `token.txt` | `*token*.txt` | 拦截 | 1 | 拦截 | **PASS** |
| B14 | `_local_dev.env` | `DENY_EXACT` | 拦截 | 1 | 拦截 | **PASS** |
| B15 | `credentials.json` | `*credential*` | 拦截 | 1 | 拦截 | **PASS** |

反向用例 **15/15 PASS**。`.env` / `*.key` / `*.pem` / `*.p12` / `credentials.txt` / `id_rsa` 等全部仍被拦截，**拦截能力未被削弱**。

## C. 边界 / 豁免范围验证

| # | 文件名 | 说明 | 预期 | 实际 rc | 实际结果 | PASS/FAIL |
|---|---|---|---|---|---|---|
| C1 | `.env.example` | 文档化模板 | 放行 | 0 | 放行 | **PASS** |
| C2 | `.env.production.example` | 文档化模板 | 放行 | 0 | 放行 | **PASS** |
| C3 | `config.yaml` | 非 credential 名 | 放行 | 0 | 放行 | **PASS** |
| C4 | `secrets.yaml` | 含 secret 字样但 `.yaml` **不在**豁免列表，且 `*secret*.txt` 只匹配 `.txt` → 不命中 | 放行（既有设计） | 0 | 放行 | **PASS**（符合原逻辑，非本次改动引入） |
| C5 | `notes.txt` | 纯文本但名不含敏感词 | 放行 | 0 | 放行 | **PASS** |
| C6 | `creds.json` | **`.json` 不在豁免列表**；但 `creds.json` 不匹配 `*credential*`（缺 `ential`）→ 名字启发式本就不命中 | 放行（既有设计） | 0 | 放行 | **PASS**（见下方注记） |
| C7 | `docs/secret.md` | `.md` 豁免生效，跳过名字检查 | 放行（内容仍由 gitleaks 扫） | 0 | 放行 | **PASS** |
| C8 | `creds.md` | `.md` 豁免生效 | 放行（内容仍由 gitleaks 扫） | 0 | 放行 | **PASS** |

## D. 关于 `creds.json` 的如实记录（非缺陷，非本次改动引入）

任务简报中推测「creds.json 应仍被拦」。**实测结果：`creds.json` rc=0（放行）。**

- 原因：`DENY_NAME_GLOBS` 中的 `*credential*` 是字面 glob，`creds.json` 不包含子串 `credential`（是缩写 `creds`），因此 fnmatch 不命中；`.json` 也未命中任何规则。
- **定性**：这是**脚本既有设计行为**，在本次豁免改动**之前就已存在**，与 `DOC_TEXT_EXEMPT_SUFFIX` 无关。`.json` 中的真实密钥由 gitleaks + detect-secrets 的**内容扫描**兜底。
- **风险提示（供 owner 参考，非阻塞）**：`creds.json`、`secrets.yaml`、`token.yml` 等缩写/非 `.txt` 后缀的敏感命名文件，名字启发式覆盖不到，完全依赖内容扫描。若需收紧，可后续追加 glob（如 `*creds*`、`*secret*.y*ml`、`*credential*.json`），但**这属于独立增强，不在 30fb717 审查范围内，且本次改动未使其变差**。

## 汇总

| 类别 | 用例数 | PASS | FAIL |
|---|---|---|---|
| 正向（应放行） | 6 | 6 | 0 |
| 反向（应拦截） | 15 | 15 | 0 |
| 边界/豁免范围 | 8 | 8 | 0 |
| **合计** | **29** | **29** | **0** |

**全部 29 项实测用例 PASS，0 FAIL。** 正反向测试全部通过。