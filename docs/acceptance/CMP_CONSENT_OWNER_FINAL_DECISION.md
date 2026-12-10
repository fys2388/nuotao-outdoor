# CMP Consent Owner 最终决策核对（D8-E Round 6 · P1-B）

> **性质**：READ-ONLY EVIDENCE CLOSURE。本轮**不推翻、不重写** `CMP_CONSENT_OWNER_DECISION.md` 的技术决策，仅**核对决策与生产/仓库实际的偏差**，并如实登记需 Owner 终审的分歧点。
> **铁律**：不擅自把 PARTIAL 升级为 PASS；不擅自改生产配置来"使决策成立"。
> **生成日期**：2026-12-02

---

## 1. 决策原貌（引用，不改动）

`CMP_CONSENT_OWNER_DECISION.md`（决策日期 2026-11-20）确立：

| 组件 | 角色 | 是否有 consent 决策权 |
|---|---|---|
| **Complianz** | **唯一 Consent Owner** | ✅ 是（Banner、分类、同意/拒绝/撤回、Consent Mode v2 信号发射、`cmplz_*` cookie、`cmplz_consent_log`） |
| `class-tracking.php` | Tracking Script Loader | ❌ 否（仅读取 Complianz cookie/`cmplz_status`，据 consent state 决定是否注入脚本） |
| LiteSpeed Cache | 缓存层 | ❌ 否（须排除 consent 页面缓存） |
| GA4 gtag.js | Analytics 执行层 | ❌ 否（受 consent state 控制） |

**决策要求的代码模式**：`class-tracking.php` 应 `if (compliance_consent_given('analytics_storage')) { load_ga4_script(); } else { /* fail-closed */ }`。

**生效范围**（决策原文）：所有新 consent 功能经 Complianz 统一管理；`class-tracking.php` 改为只读 Complianz cookie、移除独立 consent 决策。

---

## 2. 与实际的偏差核对（Round 6 只读发现）

| # | 核对项 | 决策预期 | 实际证据 | 偏差 |
|---|---|---|---|---|
| 1 | 生产 GA4 注入载体 | `class-tracking.php`（受 Complianz 驱动） | `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2.1：生产改用 **Code Snippet「Nuotao GA4 + Consent Mode v2」**；原 `nuotao-social-enhancements` 插件上传失败、2 个损坏副本**已删除**；「原插件 `should_inject()` 逻辑不再适用」 | ❌ **载体变更**：决策描述的 `class-tracking.php` 链路在生产**不存在** |
| 2 | 生产 Consent Owner | Complianz | 生产**未装 Complianz**；Consent 由 Code Snippet 自建 banner（`localStorage: nuotao_consent_v2`）+ Consent Mode v2 default denied 提供（§2.2、§3.3） | ❌ **Owner 实现体变更**：生产实际 Owner = 自建 Code Snippet，非 Complianz |
| 3 | `class-tracking.php` 源码（本地仓库 `website-assets/nuotao-social-enhancements/includes/`） | 应只读 Complianz cookie、fail-closed | L39-44 `should_inject()` 仅 `is_excluded_user()`；全文件 grep `consent/cmplz`：**0 处 consent 判断**；L115-141 `inject_ga4()` 直接 `gtag('js')/gtag('config')` | ❌ **决策未落地到该插件源码**（注：该插件在生产已删除，此为仓库留存副本） |
| 4 | Staging（Hetzner C 方案）Complianz | 应为唯一 Owner 实例 | `CMP_STAGING_DEPLOYMENT_REPORT.md` §4「Complianz 插件安装=待执行」vs `D8_E_ROUND5_EXECUTION_SUMMARY.md` §2「Complianz 7.5.7 激活 ✅」 | ⚠️ **自相矛盾，NOT VERIFIED** |
| 5 | Consent Mode v2 默认拒绝（合规底线） | 必须 default denied | 生产 HTML 实测确认 default denied（GA4 Prod §3.3） | ✅ **合规底线已在生产成立**（但 Owner 实现体非 Complianz） |

---

## 3. 分歧本质（供 Owner 终审）

**决策文档（Complianz = 唯一 Owner，class-tracking.php = 被驱动加载器）与生产现实（Code Snippet = 实际 Consent 实现，Complianz 未装、class-tracking 插件已删除）不一致。**

两条可能的收敛建议路径（**均需 Owner 决策与授权，本轮不执行**）：

- **路径 1：以 Complianz 为准（回归原决策）** —— 在 Staging 真正安装并激活 Complianz，解决 §2#4 矛盾；生产下线自建 Code Snippet banner，改由 Complianz 驱动。成本：生产变更，需新授权 + 法务文案 + 双 banner 下线时机。
- **路径 2：以现实为准（修订决策）** —— 承认生产实际 Owner = 自建 Code Snippet「Nuotao GA4 + Consent Mode v2」，将决策文档的 Owner 字段由 Complianz 改为该 Snippet；Complianz 仅作为 Staging 评估件或弃用。成本：修订决策文档 + 重新确认 GDPR accountability（同意记录存储、撤回入口、政策链接是否达到 Complianz 同等水平）。

**Round 6 立场**：**不代 Owner 二选一**。两种路径都改变生产或推翻既有决策，超出只读授权。如实登记为 **OWNER ACTION REQUIRED**。

---

## 4. 验证方法（决策文档自带，尚未执行的列为缺口）

决策文档 §验证方法要求：
1. 删除/禁用 Complianz → `class-tracking.php` 应无法获取 consent state → 默认拒绝（fail-closed）。
2. 直接改 `class-tracking.php` → 不应能绕过 Complianz 决策。

| 验证 | 状态 |
|---|---|
| 验证 1（禁用 Complianz 的 fail-closed） | **NOT VERIFIED**——生产无 Complianz、Staging 状态矛盾，无法执行；且生产载体已是 Code Snippet，验证对象失效 |
| 验证 2（改 class-tracking 不可绕过） | **NOT VERIFIED**——同上 |

---

## 5. 本项状态判定

**PARTIAL + OWNER ACTION REQUIRED** —— 决策文档存在且内部一致（决策层 PASS）；但**决策与生产实现、仓库源码三方不一致**，且 Staging Complianz 状态自相矛盾。合规底线（Consent Mode default denied）在生产成立，但"Complianz = 唯一 Consent Owner"这一**决策结论在当前生产不成立**。需 Owner 在路径 1 / 路径 2 间终审。

---

## 6. 本轮只读动作

仅读取并引用 `CMP_CONSENT_OWNER_DECISION.md`、`GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md`、`CMP_STAGING_DEPLOYMENT_REPORT.md`、`D8_E_ROUND5_EXECUTION_SUMMARY.md`、`website-assets/.../class-tracking.php`；**未修改任何决策文档、未改生产配置、未改源码**。

---

*CMP Consent Owner 最终决策核对：2026-12-02，Round 6 只读证据闭环。分歧如实登记，交 Owner 终审。*
