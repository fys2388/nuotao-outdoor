# WordPress 当前版本只读审计（D8-E Round 6 · P2）

> **性质**：READ-ONLY。**未升级 Core/插件/主题、未修改生产 WordPress、未执行漏洞利用或破坏性扫描**。
> **本轮执行环境**：本地仓库 `E:\AI\nuotao-ai-os`。**无生产站点 / Hostinger 面板访问权限**，因此本审计 = **现有报告证据的只读对账**，并明确区分"报告级 VERIFIED"与"当前实况 NOT VERIFIED"。
> **生成日期**：2026-12-02

---

## 1. 生产 WordPress Core 版本（对账）

| 时点 | 版本 | 来源报告 | 证据形态 |
|---|---|---|---|
| Round 3 审计（2026-11-20） | 7.1.4（18 核心漏洞；7.1.5 可用） | `WORDPRESS_21_VULNERABILITIES_SECURITY_AUDIT.md` §1.1 | Hostinger 面板实测 |
| Round 5 预检查（2026-11-20） | 7.1.4（更新按钮存在） | `WORDPRESS_CORE_SECURITY_UPDATE_REPORT.md` §1 | Hostinger 面板实测 |
| Round 5 计划（2026-11-20） | 7.1.4（7.1.5 入队） | `WORDPRESS_CORE_7_1_5_MAINTENANCE_PLAN.md` §1 | 面板实测 |
| **Round 5 收尾（2026-11-20）** | **7.1.5（更新完成）** | `WORDPRESS_CORE_7_1_5_PRODUCTION_UPDATE_REPORT.md` §1 | 面板确认文案"您的网站已使用最新WordPress7.1.5版本" |

**审计判定**：
- 更新事实 = **VERIFIED（引用）**：受控单次更新、确认对话框、面板成功文案、回滚方案（Hostinger 备份）就绪。
- **Round 6 当前版本 = NOT VERIFIED**（需生产只读复核）。建议只读方式：Hostinger 面板 WordPress 版本显示，或 `curl -s https://nuotaooutdoor.com/wp-json/ | grep version`（注意 `/wp-json` 暴露版本信息属正常只读探测，非破坏性）。

---

## 2. 自动更新策略（对账）

| 项 | 记载 | 来源 |
|---|---|---|
| Hostinger Smart Auto Updates | **已启用**（管理 Core/插件/主题） | `SECURITY_UPDATE` §1、`MAINTENANCE_PLAN` §1 |
| 原生 WP 自动更新 | 受 Hostinger 管理方式影响 | `MAINTENANCE_PLAN` §1 |
| 更新日志 | 2026-11-15 自动更新 4 插件 | `SECURITY_UPDATE` §2、`21_VULN_AUDIT` §1.4 |

**审计判定**：**VERIFIED（引用）**——自动更新机制未关闭（符合 Owner"不关闭正常安全更新机制"要求）。⚠️ 风险提示（如实）：自动更新开启 + 手动受控更新并存，存在 Owner 在 `MAINTENANCE_PLAN` §5 提到的"同时触发手动 + 自动更新"冲突可能，需在维护窗口避免。

---

## 3. PHP / 备份 / 回滚能力（对账）

| 项 | 记载 | 来源 | 判定 |
|---|---|---|---|
| PHP | 8.3（满足 WP 7.1.5）；面板提示"PHP 版本已过时，请更新" | `SECURITY_UPDATE` §1/§3 | **VERIFIED（引用）** + ⚠️ 面板过时提示未处置（登记为观察项） |
| 数据库备份 | Hostinger 每日备份，可恢复 | `MAINTENANCE_PLAN` §2 | **VERIFIED（引用）** |
| 文件备份 | Hostinger 文件管理器备份，可恢复 | 同上 | **VERIFIED（引用）** |
| 恢复可行性验证 | 计划：执行前下载最新备份→验证完整性（`MAINTENANCE_PLAN` §2）；更新报告未记载"更新前恢复演练"是否实际执行 | `MAINTENANCE_PLAN` §2 vs `PROD_UPDATE` | **NOT VERIFIED**（更新前是否真做了恢复演练无实测记录） |
| 回滚方案 | Hostinger 备份恢复 DB+文件；异常回滚 7.1.4 | `PROD_UPDATE` §5 | **VERIFIED（引用，方案级）** |

---

## 4. 生产回归证据（对账，7.1.5 更新后）

| 端点 | 结果 | 来源 |
|---|---|---|
| 首页 `nuotaooutdoor.com/` | 200 | `PROD_UPDATE` §2 |
| 商品页 `/shop/` | 200 | `PROD_UPDATE` §2 |
| WP REST `/wp-json/wp/v2/` | 200 | `PROD_UPDATE` §2 |

**缺口（如实）**：Owner 在 `MAINTENANCE_PLAN` §4 要求的 **购物车 / Checkout 回归**，在 `PROD_UPDATE` 中**未记录实测**（仅首页/商品/REST）。→ **购物车 + Checkout 回归 = NOT VERIFIED**。

---

## 5. 插件 / 主题当前版本（对账）

见 `WORDPRESS_CORE_CVE_RECONCILIATION.md` §4。摘要：

| 组件 | 升级前生产版本 | 生产是否被升级 | 当前实况 |
|---|---|---|---|
| Elementor | 4.3.6 | 否（只核查） | 报告级 4.3.6；**当前 NOT VERIFIED** |
| ElementsKit Lite | 4.0.7 | 否（仅 Staging 验证） | 报告级 4.0.7；**当前 NOT VERIFIED** |
| Jeg Kit | 3.2.20 | 否（仅 Staging 验证） | 报告级 3.2.20；**当前 NOT VERIFIED** |
| Hello Elementor / SaleCraft（主题） | 3.5.1 / 1.1.9 | 否 | 报告级；**当前 NOT VERIFIED** |

---

## 6. 本轮只读动作台账

| 动作 | 环境 | 结果 |
|---|---|---|
| 读取并交叉对账 4 份 WP 报告的版本/回归/备份记载 | 本地仓库 | ✅ |
| 生产版本只读探测（面板 / `wp-json`） | 生产 WP | ⛔ NOT VERIFIED（无权限） |
| 购物车/Checkout 回归复核 | 生产 WP | ⛔ NOT VERIFIED（无权限，且属功能性回归需授权） |

---

## 7. 生产影响确认

**本轮生产影响：无。** 纯文档只读对账，未连接生产、未变更任何配置或版本。

## 8. 本项状态判定

**PARTIAL** —— Core 版本演进（7.1.4→7.1.5）、自动更新策略、备份/回滚方案、首页/商品/REST 回归均有报告级 VERIFIED 证据；**Round 6 当前实况版本、更新前恢复演练、购物车/Checkout 回归为 NOT VERIFIED**（需生产只读/授权实测）。

---

*WordPress 当前版本只读审计：2026-12-02，Round 6 只读证据闭环。未连接生产、未变更任何配置。*
