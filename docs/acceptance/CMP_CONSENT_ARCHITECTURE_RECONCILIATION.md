# CMP Consent 架构责任关系核对与收敛建议（D8-E Round 7 · Task B）

> **性质**：READ-ONLY ARCHITECTURE REVIEW。本轮**不修改生产配置、不部署、不改任何代码/hook、不推翻既有决策**。仅从本地文档与仓库源码确定"能确定的"，需生产/Staging 才能确定的**如实标 NOT VERIFIED**。
> **执行环境**：本地仓库 `E:\AI\nuotao-ai-os`。**无生产服务器 / CMP Staging / GA4 后台 / GitHub 访问权限**。
> **铁律**：缺证据即 NOT VERIFIED；不伪造、不把历史 PARTIAL 升级为 PASS；不代 Owner 二选一。
> **生成日期**：2026-12-03
> **上游依据**：`CMP_CONSENT_OWNER_DECISION.md`、`CMP_CONSENT_OWNER_FINAL_DECISION.md`（Round 6）、`GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md`、`GDPR_CONSENT_IMPLEMENTATION_DESIGN.md`、`CONSENT_PRIVACY_AUDIT.md`、`CMP_CONSENT_EIGHT_SCENARIO_EVIDENCE.md`、`website-assets/nuotao-social-enhancements/includes/class-tracking.php`

---

## 0. 三套环境前提（必须先分清，否则误判）

| 环境 | 标识 | Complianz | Consent 实际实现 |
|---|---|---|---|
| **A. 本地 Docker 隔离** | `localhost:8080`，模拟 Measurement ID，无真实 GA4 Property | 已装 | Complianz（隔离环境） |
| **B. Hetzner CMP Staging（C 方案）** | 95.217.218.178，独立容器/网络，仅 SSH Tunnel | **矛盾**：Deployment 报告"待安装" vs Round5 总结"7.5.7 激活 ✅" | 未定论 |
| **C. 生产 B2C 站点** | `nuotaooutdoor.com`，GA4 `G-30GWC4FYMG` | **未装 Complianz** | **Code Snippet「Nuotao GA4 + Consent Mode v2」自建 banner**（`GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2.1/§2.2） |

> 关键事实：`class-tracking.php` 所在的 `nuotao-social-enhancements` 插件在生产**上传失败并已删除**（同报告 §2.1），生产 GA4 注入载体**已变更为 Code Snippet**。

---

## 1. 五个明确问题的回答

> "确定"= 可由本地文档/源码直接确定；"NOT VERIFIED"= 需生产/Staging/GA4 后台才能确定。

### Q1. 唯一 Consent Owner 是谁（Complianz vs 手工 Code Snippet）

**结论：文档与生产不一致 —— 决策文档称 Complianz，生产实际是手工 Code Snippet。**

| 视角 | Owner | 依据 |
|---|---|---|
| 决策文档（2026-11-20） | **Complianz = 唯一 Consent Owner**；`class-tracking.php` = 只读 consent state 的被驱动加载器 | `CMP_CONSENT_OWNER_DECISION.md` §技术决策 |
| 生产实际（2026-11-18 起生效） | **手工 Code Snippet「Nuotao GA4 + Consent Mode v2」= 实际 Consent 实现**（自建 banner + `localStorage: nuotao_consent_v2`）；**Complianz 生产未装** | `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2.1/§2.2 |
| 仓库源码 | 决策要求的"读取 Complianz cookie 才注入"模式**未落地**：`class-tracking.php` 的 `should_inject()` 仅 `is_excluded_user()`，**全文件 0 处 `cmplz_*`/consent 判断**（本轮回读确认，L39-44） | 本地 `website-assets/.../class-tracking.php` |

**判定：❌ 决策与生产实现、仓库源码三方不一致。**"Complianz = 唯一 Consent Owner"这一决策结论**在当前生产不成立**（生产 Owner 实为 Code Snippet）。此项 Round 6 已登记为 OWNER ACTION REQUIRED，本轮维持并细化，**不代 Owner 二选一**（收敛路径见 §3）。

### Q2. GA4 初始化责任方

**结论：生产 GA4 初始化 = 手工 Code Snippet（确定，来自生产 HTML 实测文档）。**

- 生产 GA4 由已激活 Code Snippet 通过 `wp_head` 注入：Consent Mode v2 default → `<script async src="...gtag/js?id=G-30GWC4FYMG">` → `gtag('config','G-30GWC4FYMG',{'anonymize_ip':true})`，Measurement ID 硬编码于 Snippet（生产 DB `wp_snippets` 持久化）。
- 依据：`GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2.2/§3.2/§3.3（生产 HTML 实测捕获该片段）。
- 原决策设想的"GA4 由 Complianz 驱动、经 `class-tracking.php` 注入"链路**在生产不存在**。
- 注入排除条件：`current_user_can('manage_options')` 时不注入（管理员排除），**非** consent 门控。

**判定：✅ 载体确定 = Code Snippet（生产 HTML 级证据）；但该 Snippet 的当前线上状态（是否仍 Active、是否已被改动）本轮 NOT VERIFIED（无生产访问）。**

### Q3. 默认 Consent 状态（denied / granted）

**结论：默认 denied（合规底线在生产成立 —— 这是全项唯一在生产有实测证据的结论）。**

- 生产 HTML 实测确认 `gtag('consent','default',{ad_storage:'denied', ad_user_data:'denied', ad_personalization:'denied', analytics_storage:'denied', functionality_storage:'denied', personalization_storage:'denied', security_storage:'granted'})`（`GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2.2/§3.3 表格"Consent Mode v2 default（denied）✅ True"）。
- 仅 `security_storage` 为 granted（安全类，合规允许）；其余 6 项 denied。
- 与设计文档一致：`GDPR_CONSENT_IMPLEMENTATION_DESIGN.md` §2/§4.1 要求 Analytics/Marketing/Preferences 默认拒绝，仅 Necessary 始终启用。

**判定：✅ 默认 denied 在生产成立（HTML 级）。** 但"未同意前 GA4 实际不发送非必要网络请求"（Consent Mode Basic 行为）**NOT VERIFIED** —— 见 Q5 与 `CMP_CONSENT_EIGHT_SCENARIO_EVIDENCE.md` §3。

### Q4. 拒绝(Reject)与撤回(Withdraw)的阻断机制

**结论：机制由 Code Snippet 自建 banner 提供，设计上靠 `gtag('consent','update')` + 不注入非必要脚本；但生产级阻断证据 NOT VERIFIED。**

| 维度 | 设计/文档描述 | 生产实测证据 | 判定 |
|---|---|---|---|
| **Reject All** | 生产 Code Snippet banner 有 Accept/Reject 两按钮；Reject 后保持 denied | 生产 HTML 确认 banner 代码存在（§3.3"Cookie Banner 代码 ✅"）；但 Reject 点击后网络请求停止**未采集** | 机制存在（代码级）；**阻断效果 NOT VERIFIED** |
| **Withdraw（撤回）** | 设计要求页脚常驻「Cookie 设置」入口，撤回后立即 `update` 回 denied + 停止采集（`GDPR_CONSENT_IMPLEMENTATION_DESIGN.md` §3.3） | 生产 Code Snippet 自建 banner 的**撤回入口存在性未单独记载**（隔离环境 A 有撤回入口结论，`CMP_CONSENT_TEST_MATRIX.md` §1 S6，但环境 A 是 Complianz 非生产 Code Snippet） | **生产撤回入口与撤回后停止采集 = NOT VERIFIED** |
| **阻断实现方式** | Consent Mode Basic：未同意不加载标签（`GDPR_CONSENT_IMPLEMENTATION_DESIGN.md` §4.3 推荐 Basic） | 生产 Snippet 实际是 Basic 还是 Advanced 未记载 | **Basic/Advanced 模式 = NOT VERIFIED** |

**重要风险提示**：生产实际 Owner（Code Snippet）是否实现了设计文档 §3.3 要求的"撤回难度须与给予同意相当（GDPR Art.7(3)）"和 §V4"撤回立即停止采集"，**本地无法确定，须在 Staging/生产实测**。

### Q5. 重复 gtag / page_view 风险

**结论：NOT TESTED / NOT VERIFIED —— 全环境无任何原始证据，风险未排除。**

- 八项场景（含 Reload/Persisted Consent）**均未记录重复 gtag/page_view**（`CMP_CONSENT_EIGHT_SCENARIO_EVIDENCE.md` §2 第 6 行、§3）。
- 生产 Code Snippet 同时承担 banner + GA4 config，**是否存在双 banner / 重复初始化**取决于 Snippet 实现细节，本地仓库无该 Snippet 源码（Snippet 存于生产 DB `wp_snippets`，非仓库文件）→ **无法静态审查**。
- 隔离环境 A 用的是 Complianz，其"刷新后无重复 banner/page_view"结论**不能外推到生产 Code Snippet**（不同实现体）。

**判定：重复 gtag/page_view 风险 = NOT TESTED（生产）。** 须在 Staging 用真实 GA4 DebugView 观察单次页面加载的 gtag/page_view 计数。

---

## 2. 背景矛盾呈现（如实，交 Owner）

**矛盾核心**：

```
决策文档（2026-11-20）            生产现实（2026-11-18 起）
─────────────────────────        ─────────────────────────
Complianz = 唯一 Consent Owner    Complianz 生产未装
class-tracking.php = 被驱动加载器  class-tracking.php 插件已删除
                                   实际 Owner = 手工 Code Snippet（自建 banner）
```

- 决策文档描述的"Complianz ↔ class-tracking.php"生产链路**在生产并不存在**。
- 合规底线（Consent Mode default denied）**在生产成立**，但达成方式与决策文档不符。
- 叠加矛盾：Hetzner Staging（环境 B）Complianz 状态**自相矛盾**（Deployment"待安装" vs Round5 总结"7.5.7 激活 ✅"），**NOT VERIFIED**。

---

## 3. 收敛建议（两条路径，均需 Owner 终审授权，本轮不执行）

| 路径 | 做法 | 成本 / 影响 | 代价 |
|---|---|---|---|
| **路径 1：回归 Complianz（以原决策为准）** | 在 Staging 真正安装激活 Complianz（先解决环境 B 矛盾）；生产下线自建 Code Snippet banner，改由 Complianz 驱动 GA4 + Consent Mode | 生产变更，需新授权 + 法务隐私/Cookie 文案 + 双 banner 下线时机 | 数据/合规能力更完整（Complianz 自带同意记录、撤回入口、政策链接、Consent Mode v2 信号），但需重新验收八项场景 |
| **路径 2：修订决策（以现实为准）** | 承认生产实际 Owner = Code Snippet「Nuotao GA4 + Consent Mode v2」，将决策文档 Owner 字段由 Complianz 改为该 Snippet；Complianz 降为 Staging 评估件或弃用 | 修订决策文档 + 重新确认 GDPR accountability 是否达 Complianz 同等水平 | 零生产变更，但需补齐 Code Snippet 的：同意记录留存、撤回入口（GDPR Art.7(3)）、隐私政策链接、双 banner/重复初始化排查 |

**Round 7 立场**：**不代 Owner 二选一**。两路径都改变生产或推翻既有决策，超出只读授权。如实登记为 **OWNER ACTION REQUIRED（维持 Round 6 登记）**。

> 收敛**前置条件**（无论选哪条）：① 先裁定环境 B Staging Complianz 是否真激活（`wp plugin list` / 页面源码）；② 补八项场景 Network 原始证据 + 重复 gtag/page_view 检测。

---

## 4. 能确定 vs NOT VERIFIED 汇总

| # | 核查项 | 判定 | 说明 |
|---|---|---|---|
| 1 | 唯一 Consent Owner | ❌ **不一致（确定）** | 文档=Complianz；生产=Code Snippet（三方矛盾） |
| 2 | GA4 初始化责任方 | ✅ **Code Snippet（生产 HTML 证据）** | 当前线上 Active 状态 NOT VERIFIED |
| 3 | 默认 Consent 状态 | ✅ **denied（生产 HTML 证据）** | 仅 security_storage=granted |
| 4 | Reject 阻断机制 | ⚠️ 代码存在；**阻断效果 NOT VERIFIED** | 无 Reject 后网络停止证据 |
| 5 | Withdraw 阻断机制 | ⛔ **NOT VERIFIED** | 生产撤回入口/撤回后停止采集未记载 |
| 6 | 重复 gtag/page_view | ⛔ **NOT TESTED** | 全环境无证据；Snippet 源码不在仓库 |
| 7 | GA4 授权前不发非必要请求 | ⛔ **NOT VERIFIED** | 无 Network 原始证据 |
| 8 | Staging Complianz 真激活 | ⛔ **NOT VERIFIED（矛盾）** | 两报告冲突 |
| 9 | 生产 Snippet Basic/Advanced 模式 | ⛔ **NOT VERIFIED** | 未记载 |

---

## 5. 本轮只读动作台账

| 动作 | 环境 | 结果 |
|---|---|---|
| 读取 `CMP_CONSENT_OWNER_DECISION.md` / `CMP_CONSENT_OWNER_FINAL_DECISION.md` | 本地 | ✅ 引用 |
| 读取 `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md`（§2/§3） | 本地 | ✅ 引用（生产 Code Snippet + default denied） |
| 读取 `GDPR_CONSENT_IMPLEMENTATION_DESIGN.md` / `CONSENT_PRIVACY_AUDIT.md` | 本地 | ✅ 引用（设计基线 + 缺口来源） |
| 读取 `CMP_CONSENT_EIGHT_SCENARIO_EVIDENCE.md` | 本地 | ✅ 引用（八项场景 + 重复 page_view 缺口） |
| 回读 `website-assets/.../class-tracking.php` 全文 | 本地 | ✅ 确认 `should_inject()` 无 consent/cmplz 门控（0 处） |
| 生产配置 / Code Snippet 源码（存于生产 DB） | 生产 | ⛔ NOT VERIFIED（无访问；Snippet 非仓库文件，无法静态审查） |
| Staging Complianz 状态裁定 | CMP Staging | ⛔ NOT VERIFIED（无访问） |

---

## 6. 本项状态判定

**PARTIAL + OWNER ACTION REQUIRED** —— 合规底线（Consent Mode default denied）在生产有 HTML 级证据成立；GA4 载体确定为 Code Snippet。但：**决策文档（Complianz=唯一 Owner）与生产现实（Code Snippet）三方不一致**、Reject/Withdraw 阻断效果与重复 gtag/page_view 全部 NOT VERIFIED/NOT TESTED、Staging Complianz 状态矛盾。**未把任何 NOT VERIFIED 升级为 PASS，未代 Owner 二选一。**

---

*_CMP Consent 架构责任关系核对：2026-12-03，Round 7 Task B 只读审查。未改生产配置、未改代码、未伪造、未代选。收敛路径交 Owner 终审。_*
