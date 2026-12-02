# WordPress Core 与漏洞对应核对（D8-E Round 6 · P2）

> **性质**：READ-ONLY EVIDENCE CLOSURE。**未升级** Core/插件/主题，**未修改**生产 WordPress，**未执行**漏洞利用或破坏性扫描。
> **本轮执行环境**：本地仓库 `E:\AI\nuotao-ai-os`。**无 Hostinger 面板 / 生产站点 / Patchstack / WordPress.org 访问权限**。
> **重要限制**：本轮 web 检索工具调用失败（模型供应商余额错误，HTTP 402），**无法访问 CVE / 官方 Advisory 原始页面**。所有 CVE/Advisory 对应关系凡无现有报告明文记载者，一律标 **NOT VERIFIED**。
> **生成日期**：2026-12-02

---

## 1. 结论速览

| # | 核查项 | 状态 | 说明 |
|---|---|---|---|
| 1 | 生产 WordPress 当前版本 | **VERIFIED（引用）= 7.1.5**（以最终更新报告为准；历史报告存在时序差异，见 §2） | 引用 `WORDPRESS_CORE_7_1_5_PRODUCTION_UPDATE_REPORT.md` §1 |
| 2 | 7.1.4→7.1.5 更新记录 | **VERIFIED（引用）** | 引用同上（受控单次更新 + 面板确认文案） |
| 3 | 报告所称漏洞的 CVE/官方 Advisory 编号 | **NOT VERIFIED** | 现有报告**未记载任何具体 CVE 编号**（Core 18 项与插件 3 项均"待采集"）；本轮 web 不可用 |
| 4 | 每项漏洞受影响版本 / 修复版本 | **NOT VERIFIED**（Core 聚合级除外） | 仅"7.1.5 含安全修复""Elementor 4.3.6=CVE-2026-104718 修复版本"两条有报告级记载 |
| 5 | 生产插件 / 主题当前版本 | **VERIFIED（引用，含升级前状态）** | 引用审计 + 更新报告；**当前是否已被升级 NOT VERIFIED**（需面板复核） |
| 6 | WooCommerce 可用性证据 | **VERIFIED（引用）** | 引用更新报告回归 + `WOOCOMMERCE_API_CONNECTIVITY_AUDIT.md` |

**总体：P2 = PARTIAL**（版本与更新事实有报告级证据；**CVE/Advisory 逐项对应全缺，为本项最大缺口**）。

---

## 2. 生产 WordPress 当前版本与更新记录（引用）

`WORDPRESS_CORE_7_1_5_PRODUCTION_UPDATE_REPORT.md`（执行日期 2026-11-20，Round 5 P2）：

| 项 | 结果（原文） |
|---|---|
| WP Core 版本 | **7.1.4 → 7.1.5**（Hostinger 面板："您的网站已使用最新WordPress7.1.5版本"） |
| 更新方式 | 受控单次（点击"更新到7.1.5"，确认对话框"将WordPress升级到7.1.5"） |
| 自动更新策略 | 智能自动更新已启用（Hostinger 管理，未关闭） |
| 漏洞修复 | **18 个核心漏洞**（7.1.5 修复版本） |
| 生产回归 | 首页 `nuotaooutdoor.com/` 200 / `/shop/` 200 / `/wp-json/wp/v2/` 200 |

**版本时序差异（如实登记，不改动历史报告）**：

| 报告 | 生成阶段 | 记载的生产版本 |
|---|---|---|
| `WORDPRESS_CORE_SECURITY_UPDATE_REPORT.md` §1 | Round 5 预检查 | 7.1.4（"更新到7.1.5"按钮存在，18 漏洞） |
| `WORDPRESS_CORE_7_1_5_MAINTENANCE_PLAN.md` §1 | Round 5 计划 | 7.1.4（7.1.5 已入队列） |
| `WORDPRESS_21_VULNERABILITIES_SECURITY_AUDIT.md` §1.1 | Round 3 审计 | 7.1.4（可用更新 7.1.5） |
| **`WORDPRESS_CORE_7_1_5_PRODUCTION_UPDATE_REPORT.md` §1** | **Round 5 收尾** | **7.1.5（已更新完成）** |

→ 判定：**最终态 = 7.1.5**（以时间最晚、记录"已完成"的报告为准）。**当前（Round 6 时点）生产是否仍为 7.1.5 = NOT VERIFIED**（需 Hostinger 面板或 `/wp-json` 只读复核，本轮无权限）。

---

## 3. 报告所称漏洞 ↔ CVE/官方 Advisory 对应（NOT VERIFIED 汇总）

### 3.1 WordPress Core（报告称 18 个）

| 项 | 报告记载 | CVE/Advisory | 判定 |
|---|---|---|---|
| Core 漏洞数量 | 更新前 18 个（Hostinger/Patchstack 检测，`21_VULN_AUDIT` §1.1、`SECURITY_UPDATE` §1）；7.1.5 修复（`PROD_UPDATE` §1） | **无**——两份报告均只给数量，**无任何 CVE 编号 / Patchstack 链接 / 官方 Advisory 链接** | **NOT VERIFIED**（逐项 CVE 全缺） |
| 受影响版本 | 推断为 ≤7.1.4（报告未明示每项） | — | **NOT VERIFIED** |
| 修复版本 | 聚合：7.1.5（报告明示"7.1.5 修复版本"） | — | **VERIFIED（聚合级，引用）** |

### 3.2 插件（报告称 3 个"漏洞问题"标记）

| 插件 | 报告记载的当前版本（升级前） | 报告记载的 CVE | 报告记载的修复版本 | 判定 |
|---|---|---|---|---|
| Elementor | 4.3.6（`21_VULN_AUDIT` §1.2/§3 标🔴漏洞问题） | `WORDPRESS_PLUGIN_COMPATIBILITY_REPORT.md` §1 记为 **CVE-2026-104718**，并称"4.3.6 是修复版本，不升级" | 4.3.6（据 Plugin 兼容性报告） | **PARTIAL**：有 CVE 编号 + 修复版本断言（报告级）；但 **CVE-2026-104718 未经官方 Advisory 核验**（本轮 web 不可用）；且 `21_VULN_AUDIT` §3 同一 Elementor 4.3.6 的 CVE 栏写"待采集"，**两报告内部不一致** |
| ElementsKit Lite | 4.0.7（🔴漏洞） | **无**（`21_VULN_AUDIT` §3 "待采集"） | 无（目标 ≥4.2.0，来源为 Owner 指令非 Advisory） | **NOT VERIFIED**（无 CVE、无官方修复版本） |
| Jeg Kit for Elementor | 3.2.20（🔴漏洞） | **无**（同上"待采集"） | 无（目标 ≥3.3.1，来源为 Owner 指令） | **NOT VERIFIED** |

> ⚠️ 如实记录的两处矛盾/缺口：
> 1. **CVE 编号来源单一且未核验**：CVE-2026-104718 仅出现在 `WORDPRESS_PLUGIN_COMPATIBILITY_REPORT.md`，且本轮无法访问 WordPress.org / Patchstack 官方页面比对受影响版本区间与修复版本。
> 2. **"18 核心 + 3 插件 = 21"**：`21_VULN_AUDIT` 标题称 21 项，正文为 18 Core + 3 插件标记；`PROD_UPDATE` 只提"18 核心漏洞已修复"，**未声称修复了 3 个插件漏洞**（插件仅 Staging 验证、生产未升级）。→ **不得**表述为"21 项漏洞全部修复"。

---

## 4. 生产插件 / 主题当前版本（引用，升级前快照）

来源：`WORDPRESS_21_VULNERABILITIES_SECURITY_AUDIT.md` §1.2/§1.3 + `WORDPRESS_CORE_7_1_5_PRODUCTION_UPDATE_REPORT.md` §4。

| 组件 | 升级前生产版本 | 本轮处置 | 当前生产版本 |
|---|---|---|---|
| Elementor | 4.3.6 | 只核查，**不升级** | 4.3.6（据"未动"记载） |
| ElementsKit Lite | 4.0.7 | 仅 Staging 验证 4.2.0，**生产未升级**（待 Owner 授权） | 4.0.7（据"生产插件未修改"记载） |
| Jeg Kit | 3.2.20 | 仅 Staging 验证 3.3.1，**生产未升级**（待 Owner 授权） | 3.2.20（同上） |
| Hello Elementor（主题） | 3.5.1 | 未动 | 3.5.1 |
| SaleCraft Ecommerce（主题） | 1.1.9 | 未动 | 1.1.9 |
| 插件总数 | 18 个 | 未批量修改 | 18 个 |

- **判定**：升级前快照 **VERIFIED（引用）**；**Round 6 当前实况 = NOT VERIFIED**（需面板/`wp plugin list` 只读复核；历史报告明确"生产插件未修改"，故推定未变，但**推定≠实测**）。
- Staging 侧验证（引用 `WORDPRESS_PLUGIN_COMPATIBILITY_REPORT.md`）：ElementsKit 4.2.0 激活成功、Jeg Kit 3.3.1 安装成功、生产未动。

---

## 5. WooCommerce 可用性证据（引用）

| 证据 | 出处 | 结果 |
|---|---|---|
| 7.1.5 更新后 WooCommerce 回归 | `WORDPRESS_CORE_7_1_5_PRODUCTION_UPDATE_REPORT.md` §3 | 「WooCommerce 运行正常（REST 200，商品页 200）」；未顺便升级主题/插件 |
| WooCommerce REST 连通性 | `WOOCOMMERCE_API_CONNECTIVITY_AUDIT.md` §3.1/§3.2 | `orders/products/payment_gateways/settings/reports` 多端点 **HTTP 200**（consumer key 认证）；2026-11-19 一次 401 归类 **MONITORED**，当前连接 **VERIFIED** |
| 拓扑澄清 | 同上 §2 | WooCommerce B2C 站在 **Hostinger 独立托管**，非 Hetzner；AI OS 经公网 REST 访问 |

→ **判定：WooCommerce 可用 = VERIFIED（报告级，多来源一致）**。

---

## 6. 本轮只读命令与输出台账

| 命令/动作 | 执行环境 | 结果 |
|---|---|---|
| 读取 5 份 WordPress 相关报告 | 本地仓库 | ✅ 引用 |
| 读取 `WOOCOMMERCE_API_CONNECTIVITY_AUDIT.md` | 本地仓库 | ✅ 引用 |
| web 检索 WordPress 7.1.5 官方安全公告 / CVE-2026-104718 | web | ⛔ **失败（HTTP 402 余额错误）**→ CVE/Advisory 无法核验 |
| Hostinger 面板版本复核 / `wp core version` / `wp plugin list` | 生产 WP | ⛔ NOT VERIFIED（无权限） |
| Patchstack 详情页 CVE 采集 | web | ⛔ NOT VERIFIED（同上） |

---

## 7. 缺口汇总（需生产/官方来源，本轮本地无法验证）

1. **Core 18 项漏洞逐项 CVE / 官方 Advisory / 受影响版本 / 修复版本**——需 Patchstack 或 WordPress.org Security feed；本轮 web 不可用 + 无面板权限。
2. **CVE-2026-104718 官方核验**（Elementor 受影响版本区间、修复版本、严重性、在野利用状态）。
3. **ElementsKit / Jeg Kit 具体 CVE 与官方修复版本**（现为"待采集"）。
4. **Round 6 时点生产 Core/插件/主题实际版本**（确认 7.1.5 仍在、插件仍未升级）。

---

## 8. 生产影响确认

- **本轮生产影响：无。** 仅读取本地文档；未升级、未修改、未扫描、未触发任何生产变更。
- 历史报告记录的授权内变更：仅 Core 7.1.4→7.1.5 受控单次更新（Round 5 已授权并完成）。

## 9. 本项状态判定

**PARTIAL** —— 版本与更新事实、WooCommerce 可用性有报告级 VERIFIED 证据；**CVE/官方 Advisory 逐项对应为最大缺口（NOT VERIFIED）**，且本轮 web 检索不可用，无法补证。**不将"18 核心漏洞已修复"夸大为"21 项全修复"。**

---

*WordPress Core 与漏洞对应核对：2026-12-02，Round 6 只读证据闭环。CVE 缺口如实标注，未伪造、未升级。*
