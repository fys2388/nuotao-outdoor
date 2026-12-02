# CI Secret 运行态核验（D8-E Round 7 · Task E）

> **性质**：运行态核验**BLOCKED** + 静态基线引用（不替代运行态）。本文件**不以本地 grep 冒充运行态验证结论**。
> **执行环境**：本地仓库 `E:\AI\nuotao-ai-os`。**无 GitHub Actions 运行态 / `gh run` / `gh secret list` / logs / Artifacts 访问权限。**
> **铁律**：**运行态 NOT VERIFIED ≠ 静态 PASS，两者不可互相替代。** 静态基线仅作背景引用，**不升级为运行态结论**。
> **生成日期**：2026-12-03
> **上游依据**：`CI_SECRET_MANAGEMENT_OPERATIONAL_AUDIT.md`、`CI_SECRET_OPS_AUDIT_ROUND2.md`、`D8_E_ROUND6_EVIDENCE_CLOSURE_SUMMARY.md` §6、`.github/workflows/*`（本地静态）、`F2_PRODUCTION_SECRET_REMEDIATION_REPORT.md`

---

## 1. 结论摘要

| 核验维度 | ChatGPT 要求 | 本轮结论 |
|---|---|---|
| 最近一次有效 Workflow 运行（CI_TEST_* Secrets 引用） | 运行态核验 | ⛔ **BLOCKED**（无 GitHub Actions 运行态访问） |
| Secret Scanning / Gitleaks 最近运行 | 运行态核验 | ⛔ **BLOCKED** |
| 运行日志（logs）凭证泄漏 | 运行态核验 | ⛔ **BLOCKED** |
| Artifact 凭证泄漏 | 运行态核验 | ⛔ **BLOCKED** |
| 测试凭证与生产凭证隔离（运行态确认） | 运行态核验 | ⛔ **BLOCKED**（仅静态注释可见，运行态未确认） |

**总体：运行态核验 = BLOCKED。** 原因：需 GitHub 仓库 Actions 运行态访问权限（`gh run list` / `gh run view --log` / Artifacts / `gh secret list`），**本地无法获取最近 run 的日志/artifact**，**不以本地 grep 代替运行态验证**。

---

## 2. 运行态核验 BLOCKED 明细

### 2.1 阻塞原因

- 最近一次有效 Workflow 运行的**运行态证据**（run 状态、触发 commit、各 job 结论、日志原文、产出 Artifact）**只存在于 GitHub Actions 运行态**。
- 本轮**无 GitHub 访问权限**（无 `gh` 认证 / 无 Actions 页面 / 无 API token 权限），本地仓库文件仅为 **workflow 定义（静态 YAML）**，**不含任何运行态数据**。
- 因此以下均 **BLOCKED，不得以本地 grep 代替**：
  - Secret Scanning / Gitleaks 最近一次 run 的通过状态；
  - CI_TEST_* Secrets 在最近 run 中是否被正确引用、是否泄漏到日志；
  - 日志（logs）中是否出现凭证明文；
  - Artifacts 中是否打包了 `.env` / 凭证文件；
  - 测试凭证（CI_TEST_*）与生产凭证在**运行时**是否真正隔离。

### 2.2 需要 Owner 授权的访问（解除 BLOCKED 的条件）

| 需要的访问 | 用途 |
|---|---|
| GitHub 只读（`gh run list` / `gh run view --log`） | 最近 run 状态 + 日志凭证泄漏扫描 |
| Artifacts 下载/检视权限 | Artifact 凭证泄漏检查 |
| `gh secret list` | Secrets 存在性与同步时间戳 |

> 关联 `OWNER_SECURITY_ACTIONS_REQUIRED.md` §3 N6（GitHub Secret 同步状态与 CI 运行复核）。

---

## 3. 静态基线引用（背景，**不等于运行态 PASS**）

> **本节仅为背景引用，明确声明：静态基线无新问题 ≠ 运行态 PASS。** 以下静态核对在 Round 6 已记录为"静态/基线层面无新问题"，本轮**只回读确认引用一致，未将其升级为运行态结论**。

### 3.1 CI_TEST_* 引用一致性（本地静态 grep，本轮回读确认）

本轮本地 `grep CI_TEST_ .github/workflows` 回读结果（19 处命中，与 Round 6 一致）：

| Workflow | 引用行 | CI_TEST_* Secrets |
|---|---|---|
| `ci-check.yml` | L20-22, L75-77 | `CI_TEST_JWT_KEY` / `CI_TEST_PII_HMAC_KEY` / `CI_TEST_PII_ENC_KEY` |
| `ci-required-gate.yml` | L59-61, L116-118 | 同上 3 项 |
| `deploy.yml`（ci-gate job） | L31-38 | 上述 3 项 + `CI_TEST_WC_KEY` / `CI_TEST_WC_SECRET` / `CI_TEST_WP_USER` / `CI_TEST_WP_PASS` |

- 共引用 **7 个 CI_TEST_* Secrets**，与 `CI_SECRET_OPS_AUDIT_ROUND2.md` §2"`gh secret list` 7 项 CI_TEST_*"数量一致（静态层面）。
- **判定：静态引用一致 ✅（仅静态）。** 运行态是否真实注入、是否泄漏 → **BLOCKED**。

### 3.2 测试凭证与生产凭证隔离（本地静态读 deploy.yml）

`deploy.yml` ci-gate job 注释（L24-28，本轮回读确认）：

> "CI runner has no .env; security.py fails closed (RuntimeError) when JWT_SECRET_KEY is unset. Inject a **throwaway test key** so import-integrity checks ... This key is **NEVER used in production** (server .env holds the real value) and **only lives for the duration of this job**."

- 生产 job（`hotfix-env`）的 `WOOCOMMERCE_CONSUMER_KEY/SECRET` 等走 `${{ secrets.WOOCOMMERCE_* }}`（生产 Secret，L17-18），与 ci-gate 的 `CI_TEST_*` **作用域分离**（ci-gate 为 job 级 env，生产为 workflow 级 env + 生产 job 单独引用）。
- **判定：静态隔离设计成立 ✅（仅静态代码/注释层面）。** 运行时是否真正隔离（生产 job 未误用 CI_TEST、CI runner 未触达生产）→ **BLOCKED**。

### 3.3 F2 硬编码机密处置（本地静态 grep，本轮回读确认）

- grep `deploy.yml`（`AAECAwQF` / `hotfix-env` / hardcoded 指纹）：`hotfix-env` L174-175 注释 **"F2: no hardcoded credentials; DB_PW and LOGIN_COOKIE are read from the server's backend/.env"**；L246/L563/L567 均为"从服务器 backend/.env 读取真实值（F2，不硬编码）"。
- 无硬编码机密残留（静态）。
- **判定：F2 已按原审计处置 ✅（静态）。** 详细见 `F2_PRODUCTION_SECRET_REMEDIATION_REPORT.md`。

### 3.4 历史运行态 PASS（**引用，非本轮运行态验证**）

- `CI_SECRET_MANAGEMENT_OPERATIONAL_AUDIT.md`：CI_TEST_* 7 项均为虚构值；Secret Scanning 连续通过 → 历史结论 PASS。
- `CI_SECRET_OPS_AUDIT_ROUND2.md`（commit 893db1c）：四 Gate 全绿；Gitleaks 连续通过 → 历史 P3 PASS。
- **重要**：以上是**历史 run 的运行态 PASS**，**不是本轮（Round 7）最近一次有效 run 的运行态验证**。**历史 PASS 不能替代"最近一次有效 run"的当前状态**（Secret/Workflow 自历史 run 后可能变更）。本轮对"最近一次有效 run"**BLOCKED**。

---

## 4. 运行态 NOT VERIFIED ≠ 静态 PASS（红线声明）

| 项 | 静态基线 | 运行态 |
|---|---|---|
| CI_TEST_* 引用一致 | ✅ 静态确认 | ⛔ BLOCKED |
| 测试/生产凭证隔离 | ✅ 静态设计成立 | ⛔ BLOCKED（运行时未确认） |
| F2 硬编码处置 | ✅ 静态无残留 | 不适用（静态项） |
| Secret Scanning / Gitleaks 最近 run | — | ⛔ BLOCKED |
| 日志凭证泄漏 | — | ⛔ BLOCKED |
| Artifact 凭证泄漏 | — | ⛔ BLOCKED |

**明确声明**：
1. §3 静态基线"无新问题"**不能**等同于"运行态 PASS"。
2. **不得用本地 grep 冒充运行态验证结论。**
3. 运行态 5 项（最近 run / Secret Scanning / 日志 / Artifact / 运行时隔离）**全部 BLOCKED**，待 Owner 授权 GitHub 只读访问后补验。

---

## 5. 本轮只读动作台账

| 动作 | 环境 | 结果 |
|---|---|---|
| grep `CI_TEST_` `.github/workflows` | 本地静态 | ✅ 19 处，7 个 CI_TEST_* 引用一致 |
| 读 `deploy.yml` ci-gate 注释（L24-38） | 本地静态 | ✅ 隔离设计成立（throwaway key） |
| grep `deploy.yml` F2 指纹 | 本地静态 | ✅ 0 硬编码残留 |
| 读 `CI_SECRET_OPS_AUDIT_ROUND2.md` / `...MANAGEMENT_OPERATIONAL_AUDIT.md` | 本地 | ✅ 引用（历史运行态 PASS，非本轮） |
| 最近一次有效 run 状态 / 日志 / Artifact | GitHub Actions 运行态 | ⛔ **BLOCKED（无访问）** |
| Secret Scanning / Gitleaks 最近 run | GitHub Actions 运行态 | ⛔ **BLOCKED（无访问）** |
| `gh secret list` | GitHub | ⛔ **BLOCKED（无访问）** |

---

## 6. 本项状态判定

**运行态核验 BLOCKED。** 静态基线（CI_TEST_* 引用一致、测试/生产凭证隔离设计、F2 已处置）经本地回读确认无新问题，但**运行态 NOT VERIFIED ≠ 静态 PASS**。最近一次有效 Workflow 运行的 Secret Scanning/Gitleaks/日志/Artifact/运行时隔离**全部 BLOCKED**，需 Owner 授权 GitHub 只读访问（`gh run list`/logs/Artifacts）后补验。**未以本地 grep 冒充运行态结论，未伪造任何运行态 PASS。**

---

*_CI Secret 运行态核验：2026-12-03，Round 7 Task E。运行态 BLOCKED（无 GitHub Actions 访问），静态基线仅作背景引用、不替代运行态。待 Owner 授权补验。_*
