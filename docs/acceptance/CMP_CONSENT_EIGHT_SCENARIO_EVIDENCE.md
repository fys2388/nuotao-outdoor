# CMP Consent 八项场景证据核对（D8-E Round 6 · P1-B）

> **性质**：READ-ONLY EVIDENCE CLOSURE。**未为了补报告而重新改变任何配置**；未重跑测试、未改动 CMP/Complianz/GA4/生产站点。
> **本轮执行环境**：本地仓库 `E:\AI\nuotao-ai-os`。**无 CMP Staging / 生产站点 / GA4 后台访问权限**。
> **铁律**：缺证据只标 **NOT VERIFIED**，**不伪造、不补写**历史测试结果；**不把历史 PARTIAL 擅自升级为 PASS**。
> **生成日期**：2026-12-02

---

## 1. 三套环境必须先分清（关键前提）

Round 6 八项场景要求核对，但历史证据分布在**三套不同环境**，混淆会导致误判：

| 环境 | 标识 | Complianz | 证据文件 | 证据强度 |
|---|---|---|---|---|
| **A. 本地 Docker 隔离环境** | `localhost:8080`，临时目录 `/tmp/cmp-staging/`，**模拟 Measurement ID**，无真实 GA4 Property | 已安装激活 | `CMP_STAGING_IMPLEMENTATION_REPORT.md`、`CMP_CONSENT_TEST_MATRIX.md` | 有实测表格，但**无 Network Request 原始证据** |
| **B. Hetzner CMP Staging（C 方案）** | 95.217.218.178，`cmp-staging-wp`/`cmp-staging-db`，独立网络，仅 SSH Tunnel | **待安装**（Deployment 报告）vs「7.5.7 激活 ✅」（Round5 总结）→ **自相矛盾** | `CMP_STAGING_DEPLOYMENT_REPORT.md` §1/§4、`D8_E_ROUND5_EXECUTION_SUMMARY.md` §2 | **冲突，未定论** |
| **C. 生产 B2C 站点** | `nuotaooutdoor.com`，GA4 `G-30GWC4FYMG` | **未装 Complianz**；Consent 由 **Code Snippet「Nuotao GA4 + Consent Mode v2」** 提供（含自建 banner） | `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2/§3 | 有生产 HTML 实测 |

> **重要发现（Round 6 核对）**：`CMP_CONSENT_OWNER_DECISION.md` 把 Consent Owner 定为 **Complianz**、把 `class-tracking.php` 定为"被驱动的加载器"；但 `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2.1 记载生产**实际改用 Code Snippet 注入**，原 `nuotao-social-enhancements` 插件（含 `class-tracking.php`）**上传失败并已删除**。→ **Owner 决策文档描述的"Complianz ↔ class-tracking.php"生产链路在生产上并不存在**。详见 `CMP_CONSENT_OWNER_FINAL_DECISION.md`。

---

## 2. 八项场景矩阵（逐项核对）

图例：**TESTED-PASS（有实测记录）** / **NOT TESTED** / **NOT VERIFIED（声称但无原始证据）**。
"环境"列标明证据来自 A/B/C 哪套环境。

| # | 场景 | 是否真实执行 | 浏览器与环境 | Consent 默认值 → 更新值 | Network Request 证据 | GA4 授权前是否发非必要请求 | 是否重复 gtag/page_view | 原始证据位置 | 判定 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | **First Visit / Default Denied** | ✅ 有实测记录 | 环境 A：本地 Docker，浏览器未记录（未注明 UA/设备） | denied×4（analytics/ad_storage/ad_user_data/ad_personalization）→ 未交互保持 denied | ❌ **无原始请求清单** | 矩阵 S1 称"脚本不加载"；但**无 Network 面板证据** | 未记录 | `CMP_CONSENT_TEST_MATRIX.md` §1 S1、§4 P1；`CMP_STAGING_IMPLEMENTATION_REPORT.md` §4.1 | **PARTIAL**（有结论、缺 Network 原始证据） |
| 2 | **Accept All** | ✅ 有实测记录 | 环境 A | denied×4 → granted×4 | ❌ 无请求清单；Implement 报告 §4.4 自述「隔离环境**无真实 GA4 Property，无法验证事件接收**」 | 不适用（授权后） | 未记录 | 矩阵 §1 S2、Implement §4.2/§4.4 | **PARTIAL**（脚本级 PASS，GA4 事件接收未验证） |
| 3 | **Reject All** | ✅ 有实测记录 | 环境 A | granted 场景重置 → necessary only（仅会话 cookie） | ❌ 无请求清单 | 矩阵称"无追踪"，**无 Network 证据** | 未记录 | 矩阵 §1 S3、§4 P1 | **PARTIAL** |
| 4 | **Statistics Only（Analytics Only）** | ✅ 有实测记录 | 环境 A | analytics_granted / marketing_denied → 仅 GA4 加载 | ❌ 无请求清单 | 不适用（已授 analytics） | 未记录 | 矩阵 §1 S4（+C1/C2 信号矩阵） | **PARTIAL** |
| 5 | **Withdraw Consent** | ✅ 有实测记录 | 环境 A | 撤回入口（页脚 Cookie Settings）→ 可改回 denied | ❌ 无请求清单 | 撤回后应停止采集，**未记录撤回后请求停止证据** | 未记录 | 矩阵 §1 S6；Implement §4.2「撤回入口存在于页脚」 | **PARTIAL** |
| 6 | **Reload / Persisted Consent** | ✅ 有实测记录 | 环境 A | cookie 持久化 → 无重复 banner，直接应用既有选择 | ❌ 无请求清单 | 未记录 | 刷新后**是否重复发 page_view/gtag 未记录** | 矩阵 §1 S7（B2 清除 cookie 重现 banner） | **PARTIAL** |
| 7 | **New Session（新会话/新标签）** | ⚠️ 部分 | 环境 A | 多标签页 cookie 共享正常（B3）；**新浏览器会话（cookie 保留下新开 session）无独立用例** | ❌ 无 | 未记录 | 未记录 | 矩阵 §3 B3（多标签） | **NOT TESTED**（新会话维度无独立实测） |
| 8 | **Mobile Browser** | ⚠️ 仅视口 | 环境 A：**桌面浏览器移动视口**（responsive 布局），**非真实移动设备/移动浏览器** | 同桌面 | ❌ 无 | 未记录 | 未记录 | 矩阵 §3 B5「移动端视口 banner 适配正常」 | **NOT TESTED**（真实移动浏览器未测） |

### 2.1 另两项历史声明的核对

| 项 | 声明出处 | 核对结果 |
|---|---|---|
| 「Round5 总结称 Complianz 7.5.7 激活 ✅ / cmplz cookie 脚本输出 ✅ / 前端 cmplz- banner 渲染 ✅」 | `D8_E_ROUND5_EXECUTION_SUMMARY.md` §2 | **NOT VERIFIED**——与同日 `CMP_STAGING_DEPLOYMENT_REPORT.md` §4「Complianz 插件安装=待执行」**直接冲突**；该总结未附 Network/console 原始证据，且自述「为 Complianz 标准功能」（即非本轮实测）。**不采信为 PASS，保持 NOT VERIFIED。** |
| 「生产 Consent Mode default denied 已确认」 | `GA4_REALTIME_VERIFICATION_RESULT.md` §1 | **与生产实测一致（环境 C）**：`GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §3.3 生产 HTML 捕获到 Consent default denied + banner。但 GA4 Realtime/DebugView **等待真实访客触发，未实测**（同报告 §3 全部 ⏸️）。 |

---

## 3. GA4 授权前非必要请求 / 重复 page_view 专项结论

- **环境 A（本地隔离）**：`CMP_STAGING_IMPLEMENTATION_REPORT.md` §4.4 明确「GA4 DebugView：隔离环境无真实 GA4 Property，无法验证事件接收」；`CMP_CONSENT_TEST_MATRIX.md` §4 P1 声称「同意前无任何请求发出」，但**未提供 Network Request 原始记录**（请求 URL/时间线/载荷）。→ **授权前不发非必要请求 = NOT VERIFIED（仅有结论，无原始证据）**。
- **重复 gtag / page_view**：**八项场景均无记录** → **NOT TESTED**。
- **环境 C（生产）**：`GA4_REALTIME_VERIFICATION_RESULT.md` G1–G6 全部「⏸️ 等待真实访客触发」，**未误标 PASS**；真实用户授权前/后请求证据**尚未采集**。

> 结论：**"GA4 在授权前不发送非必要请求""无重复 page_view"两项，在全部环境中均无原始 Network 证据**，本轮如实标注，不补写。

---

## 4. Consent Owner 关系核对（Complianz ↔ class-tracking.php）

| 项 | 证据 | 结果 |
|---|---|---|
| 决策文档定义 | `CMP_CONSENT_OWNER_DECISION.md`：Complianz=唯一 Consent Owner；`class-tracking.php`=只读 consent state 的加载器；fail-closed 模式 | ✅ 文档存在（决策层） |
| 生产实际链路 | `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2.1：GA4 由 **Code Snippet** 注入，`class-tracking.php` 所在插件**已删除** | ❌ 决策描述的链路**在生产不存在** |
| 本地仓库源码核对（只读） | `website-assets/nuotao-social-enhancements/includes/class-tracking.php` L39-44 `should_inject()` 仅检查 `is_excluded_user()`，**无任何 `cmplz_*`/consent 判断**；L115-141 `inject_ga4()` 无 `gtag('consent',...)` | ❌ 该插件源码**未实现**决策要求"读取 Complianz cookie 才注入"的模式 |
| Complianz 实际部署 | 环境 B 状态矛盾（待安装 vs 7.5.7 激活）；环境 C 未装 Complianz | ⚠️ 未定论 |

→ **详细判定与收敛建议见 `CMP_CONSENT_OWNER_FINAL_DECISION.md`。**

---

## 5. 本轮只读命令与输出台账

| 命令/动作 | 执行环境 | 结果 |
|---|---|---|
| 读取 `CMP_CONSENT_TEST_MATRIX.md` | 本地仓库 | ✅ 引用（§1/§3/§4） |
| 读取 `CMP_STAGING_IMPLEMENTATION_REPORT.md` | 本地仓库 | ✅ 引用（§2/§4，含 §4.4 DebugView 限制自述） |
| 读取 `CMP_STAGING_DEPLOYMENT_REPORT.md` / `D8_E_ROUND5_EXECUTION_SUMMARY.md` | 本地仓库 | ✅ 引用（发现环境 B 矛盾） |
| 读取 `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` / `GA4_REALTIME_VERIFICATION_RESULT.md` | 本地仓库 | ✅ 引用（环境 C 链路 + Realtime 未触发） |
| grep `class-tracking.php`（consent/cmplz/gtag） | 本地仓库 | ✅ 无 consent 判断（7 处 gtag 均无 consent 门控） |
| 打开 CMP Staging 浏览器实测 Network 面板 | CMP Staging | ⛔ NOT VERIFIED（本轮无访问权限） |
| GA4 DebugView / Realtime 核对 | GA4 后台 | ⛔ NOT VERIFIED（无权限，且按红线需真实访客） |

---

## 6. 缺口汇总（需实测环境获取，本轮本地无法验证）

1. 全部八项场景的 **Network Request 原始证据**（授权前无非必要请求、无重复 page_view）——需在 CMP Staging 用真实浏览器 DevTools Network + 真实 GA4 Property/DebugView 采集。
2. **New Session / Mobile Browser（真实设备）** 两场景从未实测。
3. 环境 B（Hetzner Staging）**Complianz 是否真的激活**需现场 `wp plugin list` / `docker ps` + 页面源码核验，解决两报告矛盾。
4. 生产 GA4 授权前/后请求需 `GA4_REALTIME_VERIFICATION_RESULT.md` 触发条件（真实访客）满足后采集。

---

## 7. 本项状态判定

**PARTIAL** —— 隔离环境（A）有 6/8 场景的**结论级**实测记录（First Visit/Accept/Reject/Statistics Only/Withdraw/Reload），但**全部缺 Network Request 原始证据**；New Session、Mobile Browser **NOT TESTED**；Staging（B）Complianz 状态**自相矛盾 NOT VERIFIED**；生产（C）Consent Mode default denied 有 HTML 级证据但 Realtime 影响未实测。**无一项从 PARTIAL 升级为 PASS。**

---

*CMP Consent 八项场景证据核对：2026-12-02，Round 6 只读证据闭环。未改配置、未重跑、未伪造。*
