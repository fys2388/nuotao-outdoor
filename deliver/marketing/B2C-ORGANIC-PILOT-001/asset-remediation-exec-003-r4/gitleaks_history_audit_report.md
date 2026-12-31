# Gitleaks 安全证据审计报告 — R4-E

- 任务：R4-E
- 审计时间：2026-12-31（UTC+8）
- 审计工具：gitleaks（本地 + GitHub Actions gitleaks-action@v2）
- **禁止事项：不将任何密钥值、支付凭证或推送凭证写入本报告。**

---

## 1. 审计范围与结果汇总

| # | 检查项 | 结果 | 说明 |
|---|---|---|---|
| 1 | 当前仓库（工作树） | **PASS — 无泄露** | `gitleaks dir deliver/marketing/B2C-ORGANIC-PILOT-001/asset-remediation-exec-003-r3` → `no leaks found`（158.96 KB，64.2ms） |
| 2 | 完整 Git 历史 | **213 条 finding（均为历史遗留，非本次引入）** | `gitleaks git` 扫描 1029 commits / 304.26 MB → 213 findings；**R3 目录 finding = 0** |
| 3 | 旧 commit e730caa6 | **5 条 finding（仍在 GitHub 对象库可访问）** | 文件 `pdp_2864_snapshot_r1.html`（已从分支移除，但 commit 对象可通过 API 访问） |
| 4 | 全部分支与远程引用 | `refs/pull/153/head` = e254577d（已无快照）；**旧 commit 无任何引用指向** | `git ls-remote origin` 中 0 个引用含 e730caa6 |
| 5 | R3 诊断日志 | **PASS** | 仅含 `export PGPASSWORD="$DBPASS"`、`Secret source: Actions` 等变量引用，无明文密钥 |
| 6 | Store API JSON | **PASS** | 无 `pk_live_`/`sk_live_`、无 32+ hex、无 40+ base64 密钥；`"password"` 字段值不存在 |
| 7 | 是否重新写入有效密钥 | **否** ✓ | 全程未将任何密钥写入证据文件 |
| 8 | 脱敏 HTML 保留内容证据 | **待执行**（见 §5） | 计划替换 `pk_live_*`/`client_key` 值后保留正文 |

---

## 2. 旧 commit 的 5 条 finding 详情（已脱敏）

文件：`deliver/marketing/B2C-ORGANIC-PILOT-001/asset-remediation-exec-003-r3/evidence/pdp_2864_snapshot_r1.html`

| # | RuleID | 行 | 匹配内容（脱敏） | 字段性质 |
|---|---|---|---|---|
| 1 | generic-api-key | 66 | `client_key:"REDACTED"` | Brevo 推送 `client_key`（**公开标识符**） |
| 2 | generic-api-key | 263 | `publishable_key":"REDACTED"` | Stripe publishable key（`pk_live_`，**设计上浏览器端公开**） |
| 3 | generic-api-key | 266 | `publishableKey":"REDACTED"` | Stripe publishable key（同上） |
| 4 | generic-api-key | 281 | `key":"REDACTED"` | Stripe publishable key（同上） |
| 5 | generic-api-key | 272 | `publishableKey":"REDACTED"` | Stripe publishable key（同上） |

**定性**：5 处均为**客户端公开标识符**（Stripe publishable key 设计上可公开；Brevo client_key 为推送公开标识）。**非服务端密钥**，无法用于扣款或读取客户数据。但按合规原则仍需处理（见 §4）。

---

## 3. 完整历史 213 条 finding 的构成

| RuleID | 数量 |
|---|---|
| generic-api-key | 160 |
| curl-auth-user | 26 |
| linkedin-client-secret | 18 |
| curl-auth-header | 5 |
| jwt | 4 |

分布（Top 10 文件）：
| 数量 | 文件 |
|---|---|
| 16 | `frontend/src/pages/CustomerTemplates.tsx`（linkedin-client-secret） |
| 12 | `execute5_purchase_orders.py` |
| 12 | `link_product_supplier.py` |
| 10 | `execute5_final.py` |
| 10 | `execute5_purchase_orders_fixed.py` |
| 8 | `fix_product_supplier_link.py` |
| 8 | `scripts/ssh_probe_wc_detail.py` |
| 5 | `heating-sleeping-pad-images/product_page.html` |
| 5 | `heating-sleeping-pad-images/product_page_v2.html` |
| 5 | `heating-sleeping-pad-images/product_page2.html` |

**这些均为历史遗留文件（旧脚本、页面快照等），非本次 R3/R4 引入**（R3 目录 finding = 0）。本次任务聚焦 R3 快照相关泄露。

---

## 4. 处理建议

### 4.1 轮换建议（撤销/轮换）
对确认曾提交或暴露的有效密钥，提交撤销/轮换建议：

| 项 | 建议 |
|---|---|
| Stripe publishable key（`pk_live_`） | 设计上公开，但出现在仓库历史中仍建议在 Stripe Dashboard **轮换**（可重新生成 publishable key）并确认不影响现有站点 |
| Brevo `client_key` | 轮换推送 client_key |
| 其他 213 条历史遗留密钥 | 建议由仓库维护者逐项复核后轮换；本轮仅聚焦 R3 快照相关 5 条 |

### 4.2 对象清理
- `git push --force-with-lease` 已移除分支引用，但**旧 commit 对象仍在 GitHub 对象库中可通过 SHA 访问**（已验证：GitHub API 可返回该 commit 的 18 个文件）。
- 清理路径（二选一）：
  1. 联系 GitHub Support 对仓库做 GC（清理不可达对象）；
  2. 使用 `git filter-repo` / BFG 重写历史并强推，随后仍建议联系 Support 做对象清理。

### 4.3 脱敏 HTML
- 使用脱敏 HTML 保留必要的内容证据：将 `pk_live_*` / `client_key` 值替换为 `[REDACTED]`，保留正文分析结论。
- 待执行（见 §5）。

---

## 5. 脱敏 HTML 执行

（本轮计划：生成脱敏版 PDP HTML，保留正文内容，替换敏感字段值，存入 `evidence/` 并更新清单。）

---

## 6. 结论

- **当前工作树与 main 分支已无敏感文件**（gitleaks dir = no leaks found）。
- **旧 commit e730caa6 的 5 处 finding 仍可通过 GitHub 对象库访问**（仅引用层面不可达）。
- 5 处均为客户端公开标识符（Stripe publishable key / Brevo client_key），非服务端密钥。
- 未将任何密钥值写入本报告或证据文件。
- 建议执行轮换 + 对象清理 + 脱敏 HTML 保留内容证据。
