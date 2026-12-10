# CMP Staging Round 7 待补测试证据（D8-E Round 7 · Task C）

> **性质**：STATUS DECLARATION + 补测操作清单。本文件**不包含任何测试结果**，因当前**无 CMP Staging 访问权限**，8 项待补测试**全部如实标注 NOT VERIFIED**。
> **执行环境**：本地仓库 `E:\AI\nuotao-ai-os`。**无 CMP Staging / 生产站点 / GA4 后台访问权限。**
> **红线**：**禁止编造任何测试结果或 PASS。** 本文件所有 8 项均为 **NOT VERIFIED**，无一例外。
> **生成日期**：2026-12-03
> **上游依据**：`CMP_CONSENT_EIGHT_SCENARIO_EVIDENCE.md`（Round 6 八项场景核对）、`CMP_CONSENT_TEST_MATRIX.md`、`CMP_STAGING_IMPLEMENTATION_REPORT.md`、`CMP_STAGING_DEPLOYMENT_REPORT.md`

---

## 1. 现状声明（为什么全部 NOT VERIFIED）

ChatGPT 要求在 **CMP Staging 环境**补做 8 项交互测试。这些测试的**共同前置条件**是：

1. **需 CMP Staging 环境交互访问**（浏览器打开 Staging 站点 + 浏览器 DevTools Network/Console 面板）。
2. **需真实 GA4 DebugView / Tag Assistant**（观察 consent 信号 granted/denied、事件接收、page_view 计数）。
3. 部分项需**真实移动设备/移动浏览器**、**全新浏览器会话**。

**当前本地仓库环境不具备以上任何一项**：
- 本地仓库无 Staging 站点、无 SSH Tunnel、无浏览器交互入口。
- 本地无真实 GA4 Property（历史隔离环境 A 用的是**模拟 Measurement ID**，`CMP_STAGING_IMPLEMENTATION_REPORT.md` §4.4 自述"隔离环境无真实 GA4 Property，无法验证事件接收"）。
- 因此 **8 项测试本地均无法执行 → 全部 NOT VERIFIED（原因：需 CMP Staging 环境交互测试，本地仓库无法执行）**。

> **明确声明**：Round 6 已有的环境 A（本地 Docker 隔离）结论级记录**不构成 PASS**，且 Round 6 已判定其"全部缺 Network Request 原始证据"。本轮**不重跑、不补写、不把任何历史 PARTIAL 升级为 PASS**。

---

## 2. 8 项待补测试标注（全部 NOT VERIFIED）

| # | 待补测试项 | 状态 | NOT VERIFIED 原因 | 需要的环境/工具 |
|---|---|---|---|---|
| 1 | **Network Request 原始证据**（授权前无非必要请求） | ⛔ **NOT VERIFIED** | 需 Staging 浏览器 DevTools Network 面板采集请求 URL/时间线/载荷；本地无访问、无真实 GA4 | Staging 浏览器 DevTools Network + 真实 GA4 Property |
| 2 | **New Session（新会话/新标签）** | ⛔ **NOT VERIFIED** | Round 6 仅测多标签共享（B3），**新浏览器会话（cookie 保留下新开 session）无独立用例**；需全新会话实测 | Staging + 全新浏览器会话（无痕/清 cookie 后新开） |
| 3 | **Mobile Browser（真实移动设备）** | ⛔ **NOT VERIFIED** | Round 6 仅测**桌面浏览器移动视口**（responsive），**非真实移动设备/移动浏览器**；需真机实测 | Staging + 真实移动设备/移动浏览器 |
| 4 | **Consent 默认 denied** | ⛔ **NOT VERIFIED（Staging）** | 生产有 HTML 级 default denied 证据，但 **Staging 环境 default denied 未在真实 GA4 DebugView 下核验** | Staging + GA4 DebugView（首次访问未交互） |
| 5 | **Statistics Only（Analytics Only）** | ⛔ **NOT VERIFIED（Staging + Network）** | 隔离环境 A 有结论，但缺 Network 原始证据；Staging 下"仅 GA4 加载、Marketing 不加载"未用真实请求验证 | Staging 浏览器 DevTools Network |
| 6 | **Reject All** | ⛔ **NOT VERIFIED（Staging + Network）** | 隔离环境 A 有结论；Staging 下"Reject 后无 GA4/Pixel 采集请求"缺 Network 原始证据 | Staging 浏览器 DevTools Network |
| 7 | **Withdraw Consent（撤回）** | ⛔ **NOT VERIFIED** | 撤回入口存在有结论，但**撤回后立即停止采集**无请求停止证据；生产 Code Snippet 撤回入口本身也未记载 | Staging + GA4 DebugView + Network |
| 8 | **重复 gtag / page_view** | ⛔ **NOT VERIFIED（NOT TESTED）** | **八项场景全环境均无记录**；生产 Code Snippet 源码不在仓库无法静态审查 | Staging + GA4 DebugView（单次加载计数） |

> **图例**：⛔ NOT VERIFIED = 本轮未执行且无原始证据。**无任何一项标 PASS / TESTED-PASS。**

---

## 3. 补测前置条件（须先满足，否则无法执行）

| 前置条件 | 说明 | 当前状态 |
|---|---|---|
| **P1. CMP Staging 环境访问** | SSH Tunnel 或浏览器可直达 Staging 站点（95.217.218.178，独立容器 `cmp-staging-wp`/`cmp-staging-db`） | ⛔ 本轮无权限 |
| **P2. 真实 GA4 Property + DebugView** | 隔离环境 A 用模拟 Measurement ID，无法验证事件接收；须在真实 GA4 Property（生产 `G-30GWC4FYMG` 或专用测试 Property）开 DebugView | ⛔ 本轮无 GA4 后台访问 |
| **P3. Staging Complianz 状态先裁定** | Deployment 报告"待安装" vs Round5 总结"7.5.7 激活 ✅"自相矛盾；补测前须 `wp plugin list` / 页面源码确认 Staging 到底跑的是 Complianz 还是 Code Snippet，否则测试对象不明 | ⛔ NOT VERIFIED |
| **P4. 真实移动设备** | Mobile Browser 项需真机或可信移动浏览器仿真 | ⛔ 本轮无 |
| **P5. Owner 授权** | 补测属只读交互，但访问 Staging/GA4 仍需 Owner 授权相应入口（见 `OWNER_SECURITY_ACTIONS_REQUIRED.md` §3 N2/N3） | ⛔ 待 Owner |

> **关键前提（P3）**：若 Staging 实际未装 Complianz，则本 8 项测试的**测试对象需重新定义**（测 Complianz 还是测 Code Snippet）。这与 Task B 的 Consent Owner 收敛直接相关。

---

## 4. 补测操作步骤清单（供后续在 Staging 执行）

> 以下为**标准操作程序（SOP）**，供具备 P1–P5 前置条件后执行。**本清单不构成任何测试结果。**

### 4.0 通用准备（每次会话）
1. SSH Tunnel 连通 Staging（95.217.218.178），浏览器打开 Staging 站点。
2. 打开 DevTools：**Network**（勾选 Preserve log、Disable cache、Filter: `gtag|googletagmanager|google-analytics|collect|facebook|tiktok`）+ **Console**。
3. GA4 后台打开对应 Property 的 **DebugView**（需浏览器装 Google Analytics Debugger 或启用 `debug_mode`）。
4. 确认 Staging 测试对象（Complianz 或 Code Snippet，见 P3）。
5. 每个场景**录屏或截图** Network 面板时间线 + DebugView 事件流，记录 UA/设备/时间戳。

### 4.1 Network Request 原始证据（授权前）
1. 清除 `cmplz_*` / `nuotao_consent_v2` cookie + localStorage，使用无痕窗口（首次访问态）。
2. 加载首页，**不点击任何 consent 按钮**。
3. Network 面板核查：是否出现 `google-analytics.com/g/collect`、`googletagmanager.com/gtag/js`（非必要请求）、任何 Pixel 请求。
4. **判定标准**：Consent Mode Basic 下，未同意**不应**发送 `collect`（page_view 采集）请求；如出现即记录为风险。
5. 导出 Network HAR + 截图，作为原始证据。

### 4.2 New Session（新会话）
1. 先完成一次 Accept，确认 cookie 已持久化。
2. **保持 cookie**，关闭浏览器全部窗口，重新打开新浏览器会话（或新开无痕窗口加载）。
3. 核查：是否复现 banner（不应复现，应用既有选择）；DebugView 是否**仅一次** page_view（无重复）。
4. 记录新会话下 consent 状态是否正确继承。

### 4.3 Mobile Browser（真实移动设备）
1. 用真实移动设备/移动浏览器访问 Staging。
2. 核查 banner 展示与操作（Accept/Reject/设置面板）在触屏下可用。
3. 记录移动 UA、视口、是否触发 mobile 专属请求。
4. 与桌面行为对比 consent 状态一致性。

### 4.4 Consent 默认 denied
1. 首次访问（清 cookie）不交互。
2. DebugView 核查 `consent` default 信号：`analytics_storage/ad_storage/ad_user_data/ad_personalization` 均 `denied`。
3. 记录 default consent 事件参数。

### 4.5 Statistics Only（Analytics Only）
1. 在设置面板**仅勾选 Analytics**，保存。
2. Network 核查：GA4 加载；Marketing（Meta/TikTok/Ads）**不加载**。
3. DebugView 核查 `analytics_storage=granted`、`ad_storage=denied`。

### 4.6 Reject All
1. 首次访问点击 **Reject All / 仅必要**。
2. Network 核查：无 GA4 `collect`、无 Pixel 采集请求。
3. DebugView 核查 4 信号均 `denied`。
4. 确认必要功能（购物车/登录）不受影响。

### 4.7 Withdraw Consent（撤回）
1. 先 Accept All（确认 granted + 采集正常）。
2. 通过页脚「Cookie 设置」入口重开面板，关闭某分类（或全部）。
3. **立即**在 Network/DebugView 核查：对应标签停止采集（撤回后无新增 `collect`/Pixel 请求）。
4. 记录撤回到生效的时延（须即时）。

### 4.8 重复 gtag / page_view
1. 单次页面加载（清 cookie 首访 + 加载一次）。
2. DebugView / Network **计数** `page_view` 事件与 `gtag('js'/'config')` 调用次数。
3. 刷新一次，再次计数。
4. **判定标准**：单次加载应**仅一次** page_view/初始化；出现多次 = 重复初始化风险，需定位（双 banner / 重复 snippet / 主题+snippet 冲突）。
5. 记录每次计数原始截图。

### 4.9 证据归档
- 每项收集：Network HAR / 截图、DebugView 截图、设备/UA/时间戳、Pass/Fail 判定。
- 回填本文件 §2 表格"状态"列为实测结果，并注明执行环境与日期。
- **未执行的项保持 NOT VERIFIED，不得凭推测回填。**

---

## 5. 本轮边界重申

- 本文件为**现状声明 + SOP**，**未执行**任何 8 项测试。
- **未伪造任何结果、未标任何 PASS**；8 项全部 NOT VERIFIED。
- 未连 Staging、未连生产、未访问 GA4 后台、未改配置。
- 补测执行需 Owner 授权 P1–P5 前置条件（关联 `OWNER_SECURITY_ACTIONS_REQUIRED.md` §3 N2/N3）。

---

## 6. 本项状态判定

**NOT VERIFIED（全部 8 项）+ 前置条件未满足** —— 当前无 CMP Staging / GA4 后台访问权限，8 项待补测试无法执行，全部如实标注 NOT VERIFIED（原因：需 Staging 环境交互测试，本地仓库无法执行）。本文件提供补测前置条件与操作步骤清单，供后续在 Staging 执行。**禁止编造任何 PASS —— 本文件零 PASS 声明。**

---

*_CMP Staging Round 7 待补测试证据：2026-12-03，Round 7 Task C。8/8 项 NOT VERIFIED，零伪造，附补测 SOP 待 Staging 环境执行。_*
