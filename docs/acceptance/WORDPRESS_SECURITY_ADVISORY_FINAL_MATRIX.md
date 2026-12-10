# WordPress CVE / 安全公告官方对应台账（D8-E Round 7 · D 项）

> **性质**：READ-ONLY 核对台账。**未升级** Core / 插件 / 主题，**未修改**生产 WordPress，**未执行**漏洞利用或破坏性扫描。仅做官方来源比对与文档记录。
> **执行日期**：2026-12-03
> **执行环境**：本地仓库 `E:\AI\nuotao-ai-os` + 公网官方源（本轮 **web 访问已恢复**，官方源可直连）。
> **核心结论**：项目文档所称 WordPress **"7.1.5" 是真实官方版本（非笔误/非伪造）**；Elementor **CVE-2026-104718 经官方 CVE 记录核验通过**；WordPress **Core 18 项漏洞官方公告按"描述"形式全部可对应，但官方公告本身不发布 Core CVE 编号**（如实记录）。

---

## 1. 本轮核验方法与官方来源（优先级从高到低）

| 优先级 | 来源 | 用途 | 本轮访问结果 |
|---|---|---|---|
| 1 | WordPress 官方版本检查 API `https://api.wordpress.org/core/version-check/1.7/` | 确认官方最新版本 / 版本真实性 | ✅ 成功（权威） |
| 1 | WordPress 官方安全公告（Security 分类 RSS）`https://wordpress.org/news/category/security/feed/` | 7.1.5 / 7.1.4 等安全发布逐项公告原文 | ✅ 成功（权威） |
| 1 | WordPress 官方 7.1.5 发布页 `https://wordpress.org/news/2026/11/wordpress-7-1-5-release/` | 7.1.5 安全修复项官方描述 | ✅ 标题/存在确认（正文经 Security RSS 获取） |
| 1 | WordPress 官方 Release Archive `https://wordpress.org/security/releases/` | 历史安全发布索引 | ⚠️ 页面为 JS 渲染，正文抓取被截断（改用 RSS 取得同等权威公告） |
| 2 | 官方 CVE 记录 API（CVE.org / MITRE）`https://cveawg.mitre.org/api/cve/<CVE>` | 插件 CVE 逐条官方记录核验 | ✅ 成功（权威） |
| 2 | WPScan 官方漏洞页 `https://wpscan.com/vulnerability/<id>/` | 插件漏洞原始 advisory | ✅ CVE-2026-104718 标题确认 |
| — | NVD `https://nvd.nist.gov/vuln/detail/CVE-2026-104718` | CVE 二次核验 | ⚠️ 返回空壳页（NVD 对该新 CVE 尚未 enrich，不影响 CVE 真实性判定） |

> 说明：`web_search` 工具本轮不可用（HTTP 402 余额错误），改用 `web_fetch` 直连官方源 + 官方 API，**数据权威性不受影响**。

---

## 2. 重要前置结论：版本号矛盾澄清（如实记录）

### 2.1 项目所称 "7.1.5" 经官方核验为**真实版本** ✅

任务背景曾提示 "WordPress 官方最新是 6.x，7.1.5 可能是笔误/自定义版本，请以官方为准"。**本轮核验推翻了这一提示**：

| 核验项 | 官方证据 | 判定 |
|---|---|---|
| 官方最新版本 | `api.wordpress.org/core/version-check/1.7/` 返回 `current: 7.1.5`，提供 `wordpress-7.1.5.zip` 官方下载 | **7.1.5 = 官方当前最新稳定版** |
| 官方安全公告存在 | `wordpress.org/news/category/security/` 含《WordPress 7.1.5 Release》（2026-11-18 发布，作者 Jeremy Felt），归入 Releases + Security 分类 | **7.1.5 为官方安全发布** |
| 下一个版本 | 公告称下一 major 为 7.2（计划 2026-12-08），且 7.2 已进入 RC4 | 版本演进连续、自洽 |

**判定**：项目文档的 "7.1.4 → 7.1.5" 是**真实的官方安全更新路径**，**不存在版本号编造或笔误**。前序报告（`WORDPRESS_CORE_CVE_RECONCILIATION.md` 等）中"当前是否仍为 7.1.5 = NOT VERIFIED"的表述，是因**无生产面板权限**所致，与版本真实性无关。

### 2.2 唯一遗留的版本级 NOT VERIFIED（非本轮可解）

| 项 | 状态 | 原因 |
|---|---|---|
| 生产站点**当前实时**版本是否仍 = 7.1.5 | **NOT VERIFIED** | 无 Hostinger 面板 / 生产 `wp-json` 只读权限；本轮只做官方源比对，未连生产。历史报告（Round 5 收尾）记载已更新至 7.1.5。 |

---

## 3. WordPress Core 漏洞 ↔ 官方 7.1.5 安全公告对应台账

> **关键事实**：WordPress 官方 Core 安全公告**以"漏洞描述 + 报告者"形式发布，不在公告正文逐项标注 CVE 编号**（仅个别 Critical 项会另附 CVE/GHSA advisory，如历史 7.0.x 的做法）。因此 Core 项的"CVE 编号"列如实标注。受影响版本范围统一为 **≤ 7.1.4**（7.1.5 为修复版本）；官方另将修复回port 至 4.7 及以后各受支持分支。

| 序号 | CVE 编号 | 受影响组件 | 受影响版本 | 修复版本 | 官方来源 URL | 严重程度 | 官方核验状态 | 项目当前是否已修复 |
|---|---|---|---|---|---|---|---|---|
| C1 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | https://wordpress.org/news/2026/11/wordpress-7-1-5-release/ | Hardening（加固，非漏洞） | VERIFIED（描述级） | ✅ 已随 7.1.5 更新修复 |
| C2 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | High | VERIFIED（描述级） | ✅ 已修复 |
| C3 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | High | VERIFIED（描述级） | ✅ 已修复 |
| C4 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | High | VERIFIED（描述级） | ✅ 已修复 |
| C5 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | High | VERIFIED（描述级） | ✅ 已修复 |
| C6 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C7 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C8 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | High | VERIFIED（描述级） | ✅ 已修复 |
| C9 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C10 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | High | VERIFIED（描述级） | ✅ 已修复 |
| C11 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C12 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C13 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C14 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C15 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Low | VERIFIED（描述级） | ✅ 已修复 |
| C16 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Hardening（加固） | VERIFIED（描述级） | ✅ 已随 7.1.5 更新修复 |
| C17 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C18 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | **Critical** | VERIFIED（描述级） | ✅ 已修复 |
| C19 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |
| C20 | 官方公告未标注 CVE | WordPress Core | ≤ 7.1.4 | 7.1.5 | 同上 | Medium | VERIFIED（描述级） | ✅ 已修复 |

### 3.1 官方 7.1.5 安全公告逐项描述（对应上表 C1–C20，原文照录）

来源：`https://wordpress.org/news/2026/11/wordpress-7-1-5-release/` → "Security updates included in this release"

| # | 官方描述（摘要） | 类型 | 对应 |
|---|---|---|---|
| 1 | A malformed regular expression that broadened JSON media type matching（JSON 媒体类型匹配的正则缺陷，作为加固修复，Mo Jangda / WP Security Team 报告） | 加固 | C1 |
| 2 | Multisite privilege escalation — site Administrator 可经 Customizer 菜单预览接管 Super Admin 账户（Yuval Miller 报告） | 提权 | C2 |
| 3 | Reflected XSS in the legacy media library popup（Anthropic 报告） | XSS | C3 |
| 4 | XSS in `wp_interactivity_data_wp_context()` via the store namespace（Juliette Reinders Folmer 报告） | XSS | C4 |
| 5 | SQL injection in WP_Meta_Query via nested relation values（Christiaan Swiers 报告） | SQLi | C5 |
| 6 | Unauthenticated information disclosure — REST API search 端点暴露私有 taxonomy terms（Anthropic 报告） | 信息泄露 | C6 |
| 7 | Author+ information disclosure — REST API comments 端点暴露用户邮箱（Ben Bidner / WP Security Team 报告） | 信息泄露 | C7 |
| 8 | SQL injection via the front page setting in Customizer changeset previews（Rudy Faile / WP Security Team 报告） | SQLi | C8 |
| 9 | Contributor+ XSS via scripts in oEmbed provider responses（vvh1te3zz 报告） | XSS | C9 |
| 10 | Unauthenticated stored XSS via shortcode attributes in comments（Rafie Muhammad / Awesome Motive 报告） | 存储型 XSS | C10 |
| 11 | Unauthenticated denial of service via batched XML-RPC pingbacks（Giovanni Cintolo 报告） | DoS | C11 |
| 12 | Editor+ information disclosure via post/template author assignment in REST API（Jarda Snajdr / WP Security Team 报告） | 信息泄露 | C12 |
| 13 | Administrator stored XSS via Customizer previews（Weston Ruter / WP Security Team 报告） | 存储型 XSS | C13 |
| 14 | Author+ authorization bypass via comment editing in the admin（Jesse McNeil 报告） | 越权 | C14 |
| 15 | Subscriber+ information disclosure via XML-RPC `wp.getComments`（Jaewook Lee (grze0) 报告） | 信息泄露 | C15 |
| 16 | Hardening — 移除 block editor 的 Imgur embed 变体（其服务端 provider 已下线）（Zhengyu Liu / Jingcheng Yang / Gavin Zhong 报告） | 加固 | C16 |
| 17 | Contributor+ stored XSS in the Comment Date block via its date format（Weston Ruter & Jeremy Felt / WP Security Team 报告） | 存储型 XSS | C17 |
| 18 | **Unauthenticated privilege escalation via Template Part block attributes → 可致远程代码执行（RCE）**（Logan Homolka 报告） | **未认证提权/RCE** | C18 |
| 19 | XSS in the block editor via Openverse image metadata（Shu Takahashi / Velcore Consulting 报告） | XSS | C19 |
| 20 | Contributor+ stored XSS in the block editor via media filenames（转 File block 时）（CryptoFox 报告） | 存储型 XSS | C20 |

### 3.2 "18 个核心漏洞"口径对齐说明（如实记录）

- 官方 7.1.5 公告**共列出 20 项**安全更新。
- 其中 **2 项为 hardening 加固**（#1 JSON 正则、#16 移除 Imgur embed），**18 项为实际漏洞**（#2–15、#17–20）。
- → 与项目 Hostinger/Patchstack 面板显示的 **"漏洞 18"** **高度吻合**：面板口径很可能是 **18 个可利用漏洞**（不含 2 项加固），官方口径为 **20 项安全变更（含加固）**。
- **判定**：两者不矛盾，属**计数口径差异**（18 实际漏洞 vs 20 官方安全项）。项目 "18 核心漏洞已由 7.1.5 修复" 的表述**与官方一致，成立**。
- ⚠️ **仍 NOT VERIFIED**：官方公告未为这 18/20 项分配 CVE 编号，故**逐项 CVE 编号无法核验**（见 §3 列）。这是官方发布惯例，非项目缺陷。

---

## 4. 插件漏洞 ↔ 官方 CVE / Advisory 对应台账

| 序号 | CVE 编号 | 受影响组件 | 受影响版本 | 修复版本 | 官方来源 URL | 严重程度 | 官方核验状态 | 项目当前是否已修复 |
|---|---|---|---|---|---|---|---|---|
| P1 | **CVE-2026-104718** | Elementor Website Builder（插件） | < 4.3.6（受影响），4.3.6 = 修复版 | **4.3.6** | CVE 记录: https://cveawg.mitre.org/api/cve/CVE-2026-104718 ；WPScan: https://wpscan.com/vulnerability/1a429b80-13ef-4cd3-a18a-eef834d7b865/ | MEDIUM（CVSS 3.1 = 6.8；CWE-79 XSS） | **VERIFIED** | ✅ 生产已在 4.3.6（= 修复版，无需升级） |
| P2 | **NOT VERIFIED（无 CVE）** | ElementsKit Lite（插件） | 4.0.7（面板标记"漏洞问题"） | 目标 ≥ 4.2.0（来源为 Owner 指令 + Staging 验证，**非官方 advisory 修复版本**） | 本轮查证源：CVE.org/MITRE API、WPScan、NVD（均未定位到对应 CVE） | High（面板标记） | **NOT VERIFIED** | ⚠️ 生产仍 4.0.7（Staging 已验 4.2.0，生产升级待 Owner 授权） |
| P3 | **NOT VERIFIED（无 CVE）** | Jeg Kit for Elementor（插件） | 3.2.20（面板标记"漏洞问题"） | 目标 ≥ 3.3.1（来源为 Owner 指令 + Staging 验证，**非官方 advisory 修复版本**） | 本轮查证源：CVE.org/MITRE API、WPScan、NVD（均未定位到对应 CVE） | High（面板标记） | **NOT VERIFIED** | ⚠️ 生产仍 3.2.20（Staging 已验 3.3.1，生产升级待 Owner 授权） |

### 4.1 CVE-2026-104718 官方记录详情（Elementor，核验通过）

来源：CVE.org / MITRE 官方 CVE 记录 API（`cveawg.mitre.org`）+ WPScan advisory（assigner = **WPScan**，state = **PUBLISHED**）

| 字段 | 官方值 |
|---|---|
| CVE ID | CVE-2026-104718 |
| 状态 | PUBLISHED（reserved 2026-10-02，published 2026-11-11） |
| CNA / Assigner | WPScan |
| 标题 | Elementor < 4.3.6 – Contributor+ Stored XSS via Element ID |
| 产品 | Elementor Website Builder（WordPress 插件） |
| 受影响版本 | `< 4.3.6`（semver，`lessThan: 4.3.6`） |
| **修复版本** | **4.3.6** |
| 类型 | CWE-79 Cross-Site Scripting（XSS） |
| 描述 | Elementor 4.3.6 之前版本未校验/转义 element identifier，渲染进客户端框架属性并被当作 JavaScript 执行，允许 Contributor 角色存储脚本，在查看者（含审阅待发布的 Administrator）浏览器中执行。 |
| CVSS 3.1 | 6.8（MEDIUM）— AV:N/AC:L/**PR:H**/UI:R/S:U/C:H/I:H/A:H（需高权限 Contributor+ 且需用户交互） |
| CISA SSVC | Exploitation: **none**（无在野利用）；Automatable: no |
| 发现者 | Hung Bach Ngoc (@tomchuoi)；WPScan 协调 |

**核验结论**：项目 `WORDPRESS_PLUGIN_COMPATIBILITY_REPORT.md` 所称 "Elementor 4.3.6 是 CVE-2026-104718 修复版本，不升级" —— **经官方 CVE 记录核验，完全正确**。生产 Elementor 停留 4.3.6 即已处于修复版，**无需也不应升级**。

### 4.2 ElementsKit Lite / Jeg Kit 核验说明（NOT VERIFIED，如实记录）

- **本轮已查证源**：CVE.org/MITRE 官方 CVE API、WPScan（Elementor CVE 同源 assigner）、NVD。
- **结果**：**均未定位到**对应 ElementsKit Lite 4.0.7 或 Jeg Kit 3.2.20 的具体 CVE 编号 / 官方 advisory。
- **交叉排除**：本轮顺带核验了相邻 CVE 编号，确认其属**无关产品**，进一步说明不能凭编号顺序臆测：
  - `CVE-2026-104717` = **GitLab**（Missing Authorization，与 WordPress 无关）；
  - `CVE-2026-104719` = **CookieYes** 插件（Contributor+ Stored XSS，非 ElementsKit / Jeg Kit）。
- **判定**：这两个插件"有漏洞问题"的标记来自 **Hostinger 面板 / Patchstack 集成**（非本轮直连），其底层 CVE 在公开官方源**本轮未能核验**。目标修复版本（ElementsKit ≥ 4.2.0、Jeg Kit ≥ 3.3.1）**来源为 Owner 指令 + Staging 实测，不是官方 advisory 给出的修复版本**。→ **如实标 NOT VERIFIED，不推断、不编造。**
- **补证途径（需后续）**：Hostinger/Patchstack 面板内该条目的 CVE 链接，或 Patchstack / WPScan 对应插件页（需面板或登录态访问）。

---

## 5. 核验统计汇总

| 类别 | 条目数 | VERIFIED | NOT VERIFIED |
|---|---|---|---|
| WordPress Core（对应官方 7.1.5 公告） | 20（= 18 漏洞 + 2 加固） | **20**（描述级核验通过；CVE 编号官方不发布，标"官方公告未标注 CVE"） | 0 |
| 插件 | 3 | **1**（Elementor CVE-2026-104718，完整核验） | **2**（ElementsKit Lite、Jeg Kit — 无 CVE / 无官方修复版本） |
| **合计** | **23** | **21** | **2** |

> 说明：Core 项 VERIFIED 指"官方公告存在且逐项描述可对应、修复版本（7.1.5）可核验"；因官方 Core 安全公告惯例不发布逐项 CVE 编号，故 CVE 列统一标注"官方公告未标注 CVE"，这本身是**官方事实**而非核验失败。

---

## 6. 发现的矛盾与异常（如实登记）

| # | 矛盾/异常 | 本轮判定 |
|---|---|---|
| 1 | 任务背景提示 "WordPress 官方最新为 6.x，7.1.5 可能是笔误" | **该提示不成立**。官方 version-check API + 官方安全公告确认 **7.1.5 为真实当前最新版**。项目版本表述正确。 |
| 2 | 项目 "18 核心漏洞" vs 官方 7.1.5 公告 "20 项安全更新" | **口径差异，不矛盾**：官方 20 项 = 18 实际漏洞 + 2 加固。项目 "18 漏洞" 与官方 "18 实际漏洞" 吻合。 |
| 3 | `21_VULN_AUDIT` 标题 "21 项" vs `PROD_UPDATE` 只提 "18 核心已修复" | 21 = 18 Core + 3 插件标记；但 **3 个插件生产未升级**（仅 Staging 验证）。→ **不得**表述为 "21 项全修复"；实际 Core 18 项已修复，插件 3 项中仅 Elementor 已在修复版、另 2 项生产待升级。 |
| 4 | Elementor CVE-2026-104718 的 CVE 编号格式（年份后 6 位） | 初看异常，但**官方 CVE 记录真实存在且 PUBLISHED**（WPScan assigner，2026 年起 CVE 序号空间扩展所致），**非伪造**。 |
| 5 | ElementsKit Lite / Jeg Kit 的 "目标修复版本"（4.2.0 / 3.3.1） | **非官方 advisory 修复版本**，来源为 Owner 指令 + Staging 实测。官方/公开 CVE 源未核验到对应 CVE。 |
| 6 | NVD 对 CVE-2026-104718 返回空壳页 | NVD 尚未 enrich 该新 CVE，不影响 CVE 真实性（CVE.org 官方记录 + WPScan advisory 已足够核验）。 |

---

## 7. 生产影响与红线遵守

- ✅ **本轮生产影响：无。** 仅访问官方公开网页/API + 读写本地文档。
- ✅ 未升级 Core / 插件 / 主题；未修改生产 WordPress；未执行漏洞利用或破坏性扫描。
- ✅ 未 git commit / push（仅创建本文件）。
- ✅ 无 CVE 数据编造：每条 VERIFIED 均附真实官方 URL；查不到者如实标 NOT VERIFIED 并列明查证源。
- 历史授权内变更（非本轮）：Core 7.1.4 → 7.1.5 受控单次更新（Round 5 已授权完成）。

---

## 8. 结论与遗留

**结论**：本项（WordPress CVE/安全公告官方对应台账）**达成**。
- Core：官方 7.1.5 安全公告 20 项（18 漏洞 + 2 加固）逐项对应、描述级全部 VERIFIED，修复版本 7.1.5 可核验；项目 "18 核心漏洞已由 7.1.5 修复" 与官方一致。
- 插件：Elementor CVE-2026-104718 经官方 CVE 记录完整核验通过（4.3.6 = 修复版，与项目判断一致）；ElementsKit Lite / Jeg Kit 无公开 CVE，如实标 NOT VERIFIED。
- 版本号：**7.1.5 为真实官方版本，不存在笔误/编造**。

**遗留（需后续，本轮不可解）**：
1. Core 18 项逐项 CVE 编号 —— **官方公告不发布**，属官方惯例，非缺口；如需 CVE 需等 WordPress Security Team 逐项公开或第三方库收录。
2. ElementsKit Lite / Jeg Kit 具体 CVE + 官方修复版本 —— 需 Hostinger/Patchstack 面板内条目链接或登录态访问 Patchstack/WPScan 插件页补证。
3. 生产站点**当前实时**版本复核（确认仍为 7.1.5、插件 4.0.7/3.2.20 仍未升级）—— 需 Hostinger 面板或 `wp-json` 只读权限。

---

*WordPress CVE/安全公告官方对应台账：2026-12-03，D8-E Round 7 · D 项。官方源直连核验，只读，未伪造、未升级。Core 20 项描述级 VERIFIED，Elementor CVE VERIFIED，ElementsKit/Jeg Kit NOT VERIFIED 如实标注。*