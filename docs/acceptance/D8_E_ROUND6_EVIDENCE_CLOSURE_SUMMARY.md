# D8-E Round 6 只读证据闭环汇总（READ-ONLY EVIDENCE CLOSURE SUMMARY）

> **性质**：D8-E **Round 6 = APPROVED — READ-ONLY EVIDENCE CLOSURE**。本轮**纯只读证据整理**：收集、核对、整理已有可审计证据并产出结构化文档。**未连生产、未改配置、未部署、未提交。**
> **执行环境**：本地仓库 `E:\AI\nuotao-ai-os`（Windows 工作站）。**无生产服务器 / CMP Staging / Hetzner Console / Hostinger 面板 / GitHub CI / GA4 后台 / 1688 访问权限**。
> **证据方法**：(a) 引用现有报告（注明文件名 + 章节）；(b) 本地仓库只读检索（文档 + `.github/workflows` + `website-assets` 源码）；(c) 需实测但本地不可得者 → **如实标 NOT VERIFIED**。
> **铁律遵守**：不伪造/补写/臆测任何测试结果；缺证据即 NOT VERIFIED；**不把历史 PARTIAL 擅自升级为 PASS**；不读凭据明文；不访问 1688。
> **生成日期**：2026-12-02

---

## 0. 本轮重要限制（影响多条判定，必须先读）

1. **无生产/外部环境访问**：所有"实测/只读命令输出"类要求，凡现有报告未提供且本地无法获取者，一律 **NOT VERIFIED**，并注明需在生产/CMP 环境执行。
2. **web 检索工具本轮不可用**（模型供应商返回 HTTP 402 余额错误）：CVE / 官方 Advisory / WordPress.org / Patchstack **无法在线核验**，相关项 NOT VERIFIED。
3. **历史报告存在内部矛盾**（本轮如实登记，未改动历史报告）：
   - CMP Staging Complianz：Deployment 报告"待安装" vs Round5 总结"7.5.7 激活 ✅"。
   - WP Core 版本时序：三份报告记 7.1.4，最终更新报告记 7.1.5（取最终态）。
   - Elementor 4.3.6 的 CVE：审计报告"待采集" vs 插件兼容性报告"CVE-2026-104718 修复版本"。
   - 生产 Consent Owner：决策文档"Complianz" vs 生产实际"Code Snippet（class-tracking 插件已删除）"。

---

## 1. 交付物清单与状态判定

| # | 交付文件（均在 `docs/acceptance/`） | 任务项 | 状态判定 |
|---|---|---|---|
| 1 | `CMP_DOCKER_RESOURCE_AND_NETWORK_EVIDENCE.md` | P1-A | **PARTIAL** |
| 2 | `CMP_CONSENT_EIGHT_SCENARIO_EVIDENCE.md` | P1-B | **PARTIAL** |
| 3 | `CMP_CONSENT_OWNER_FINAL_DECISION.md` | P1-B | **PARTIAL + OWNER ACTION REQUIRED** |
| 4 | `WORDPRESS_CORE_CVE_RECONCILIATION.md` | P2 | **PARTIAL** |
| 5 | `WORDPRESS_CURRENT_VERSION_READONLY_AUDIT.md` | P2 | **PARTIAL** |
| 6 | `HISTORICAL_CREDENTIAL_CLOSURE_MATRIX.md` | P3 | **PARTIAL（状态保持：A/B/D 有据；C 保持 PARTIAL；E 保持 BLOCKED；F 保持 OWNER ACTION REQUIRED）** |
| 7 | `OWNER_SECURITY_ACTIONS_REQUIRED.md` | P3/跨项 | **登记完成（Owner 人工事项 9 项 + 补证 6 项）** |
| 8 | `D8_E_ROUND6_EVIDENCE_CLOSURE_SUMMARY.md`（本文件） | 汇总 | **完成** |

---

## 2. P1-A CMP Docker 资源与网络隔离证据（详见交付 #1）

| 核查项 | 判定 | 证据/缺口 |
|---|---|---|
| Memory Limit | **VERIFIED（引用）** | 每容器 384MiB、合计 768MiB < 授权 768MiB（Deployment §1） |
| CPU Limit/NanoCpus | **NOT VERIFIED** | 报告只有授权值≤1vCPU，无 `docker inspect` 实测 |
| MemoryReservation | **NOT VERIFIED** | 无任何记录 |
| 端口是否暴露公网 | **VERIFIED（引用）= 未暴露** | "不发布公网端口（仅 SSH Tunnel）"；缺 `docker ps`/`ss` 原文 |
| 与生产 PG/Redis/Worker 网络隔离 | **VERIFIED（引用）= 已隔离** | 独立 `cmp-staging_default` vs 生产 `nuotao-ai-os_default`；生产容器 Up 13 days healthy |
| 只访问自有 MySQL | **VERIFIED（引用）= 是** | 独立 `cmp_staging`/`cmp_user`；"绝不连生产 postgres" |
| SSH Tunnel 唯一管理入口 | **PARTIAL** | 设计如此；Deployment §4「SSH Tunnel 访问验证=待执行」 |
| 经宿主机路由访问生产的路径 | **NOT VERIFIED** | 无任何检测记录；需 `docker network inspect`+`iptables -t nat` |
| 隔离等级 | **如实降级** | **共享宿主机容器级隔离**（非基础设施级，共享内核，Infrastructure §2） |

**生产影响**：无（本轮未连生产；历史部署记录生产容器未受影响）。

---

## 3. P1-B CMP Consent 八项场景 + Consent Owner（详见交付 #2/#3）

### 3.1 八项场景（证据分三套环境：A 本地 Docker / B Hetzner Staging / C 生产）

| 场景 | 判定 | 说明 |
|---|---|---|
| First Visit / Default Denied | **PARTIAL** | 环境 A 有结论级 PASS，**无 Network 原始证据** |
| Accept All | **PARTIAL** | 脚本级 PASS；Implement §4.4 自述「无真实 GA4 Property，无法验证事件接收」 |
| Reject All | **PARTIAL** | 同上，无 Network 证据 |
| Statistics Only | **PARTIAL** | 环境 A S4 有结论；无 Network 证据 |
| Withdraw Consent | **PARTIAL** | 撤回入口有结论；撤回后请求停止无证据 |
| Reload / Persisted | **PARTIAL** | cookie 持久化有结论；重复 page_view 未记录 |
| New Session | **NOT TESTED** | 仅多标签（B3），无新会话独立用例 |
| Mobile Browser | **NOT TESTED** | 仅桌面移动视口（B5），非真机 |

- **GA4 授权前非必要请求**：**NOT VERIFIED**（全环境无 Network 原始记录；Implement §4.4 明确无法验证事件接收）。
- **重复 gtag/page_view**：**NOT TESTED**。
- **环境 B Complianz 状态**：两报告矛盾 → **NOT VERIFIED**。
- **环境 C 生产**：Consent Mode default denied 有 HTML 级证据；Realtime/DebugView 等真实访客，**未实测**（`GA4_REALTIME_VERIFICATION_RESULT.md` G1-G6 全 ⏸️）。

### 3.2 Consent Owner 关系（详见交付 #3）

- 决策文档：**Complianz=唯一 Owner，class-tracking.php=被驱动加载器**（决策层一致）。
- 生产实际：GA4 由 **Code Snippet「Nuotao GA4 + Consent Mode v2」** 注入；`class-tracking.php` 所在插件**已删除**（`GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §2.1）。
- 仓库源码核对：`class-tracking.php` 的 `should_inject()` 仅查 `is_excluded_user()`，**无 cmplz/consent 门控**。
- **判定：决策与生产实现不一致 → PARTIAL + OWNER ACTION REQUIRED**（回归 Complianz 或修订决策，二选一交 Owner）。**合规底线（default denied）生产成立**。

---

## 4. P2 WordPress Core 与漏洞对应（详见交付 #4/#5）

| 核查项 | 判定 |
|---|---|
| 生产当前版本 | **VERIFIED（引用）= 7.1.5**（最终更新报告；三份早期报告为 7.1.4）；**Round6 当前实况 NOT VERIFIED** |
| 7.1.4→7.1.5 更新记录 | **VERIFIED（引用）**（受控单次 + 面板确认文案 + 回滚就绪） |
| 报告所称漏洞的 CVE/官方 Advisory | **NOT VERIFIED**（报告只给数量"18 核心/3 插件"，无编号；本轮 web 不可用） |
| 每项受影响版本/修复版本 | **NOT VERIFIED**（仅聚合"7.1.5 修复"、Elementor"4.3.6=CVE-2026-104718 修复版"两条报告级断言，且未官方核验） |
| 生产插件/主题当前版本 | **VERIFIED（升级前快照）**；当前实况 **NOT VERIFIED**（生产插件未升级有记载，推定未变但非实测） |
| WooCommerce 可用性 | **VERIFIED（引用）**（7.1.5 后 REST/商品页 200 + WC API 连通性多端点 200） |

- **不夸大**：仅"18 核心漏洞已修复"，**不表述为"21 项全修复"**（3 插件仅 Staging 验证，生产未升级）。
- 缺口：Core 18 项逐项 CVE、CVE-2026-104718 官方核验、ElementsKit/JegKit CVE、购物车/Checkout 回归、更新前恢复演练 → 均 NOT VERIFIED。

---

## 5. P3 历史凭据状态对账（详见交付 #6/#7）——保持原状态

| 凭据 | Round 5 原状态（保持） | Round 6 核对 |
|---|---|---|
| A DB 密码 | ✅ PASS | **PASS（报告级）**；GitHub Secret 同步本轮未独立复核（子项 NOT VERIFIED） |
| B JWT | ✅ **VERIFIED — NO ROTATION REQUIRED** | **继承，不无理由轮换** |
| C Hetzner API | ⏳ **PARTIAL** | **保持 PARTIAL**（新 Token 验证+旧 4 撤销 VERIFIED；**权限范围/Read&Write 必要性 = NOT VERIFIED，Owner 待办**；存 Secret=Owner 知情暂缓） |
| D Rescue | ✅ PASS（阶段） | **保持 PASS（阶段）**（root 重置证据齐；未改 SSH 密钥） |
| E 1688 Cookie | ⛔ BLOCKED | **保持 BLOCKED**（本轮不访问不获取；轮换机制已就绪待 Owner） |
| F Hetzner 2FA | ⏳ OWNER ACTION REQUIRED | **保持**（Owner 2026-11-21 知情暂缓） |

**未读任何明文；未轮换/撤销；未改 SSH 密钥；未访问 1688。**

---

## 6. P4 GitHub CI Secret 运营审计状态（继承 + 本轮复核范围）

**原审计基线（继承，不重复修改 Workflow）**：
- `CI_SECRET_MANAGEMENT_OPERATIONAL_AUDIT.md`（D8-E P3）：CI_TEST_* 7 项测试密钥均为虚构值；ci-check/deploy 已迁移 `${{ secrets.CI_TEST_* }}`；`.gitleaks.toml` 严格（仅 allowlist 1688 URL）；无 `.gitleaksignore`；Secret Scanning 连续通过。**结论 PASS**。
- `CI_SECRET_OPS_AUDIT_ROUND2.md`（D8-E 第二轮 P3）：commit 893db1c 四 Gate 全绿；`gh secret list` 27 项生产 + 7 项 CI_TEST_*；Gitleaks 连续通过；SSH S4+fail2ban 有效。**结论 P3 PASS**。

**本轮只读复核范围（本地仓库静态核对）**：

| 复核项 | 方法 | 结果 |
|---|---|---|
| CI_TEST_* Secret 引用是否仍有效 | grep `.github/workflows` | ✅ **引用仍存在且一致**：`ci-check.yml`(L20-22/75-77)、`ci-required-gate.yml`(L59-61/116-118)、`deploy.yml`(L31-38) 均引用 `CI_TEST_JWT_KEY/PII_HMAC_KEY/PII_ENC_KEY/WC_KEY/WC_SECRET/WP_USER/WP_PASS` |
| CI 测试密钥与生产凭证是否隔离 | 读 `deploy.yml` L20-38 | ✅ **隔离成立**：`ci-gate` job 注释明示"throwaway test key…NEVER used in production (server .env holds the real value)"，仅 job 级 env 作用域 |
| 历史 F2 硬编码机密是否残留 | grep `deploy.yml`（`ci-test-`/`AAECAwQF`/泄露指纹 `s2o7bdFw`/`em7kVxfLinCJ`/`xd2lNU9`/`FlAQ38lz`/`Nuotao_AxRG`/`Db_2`） | ✅ **0 命中**；`hotfix-env` L171-175 注释「F2: no hardcoded credentials; DB_PW and LOGIN_COOKIE are read from the server's backend/.env」→ F2 已按原审计处置 |
| Secret Scanning/Gitleaks 最近运行状态 | 需 GitHub（`gh run list`） | ⛔ **NOT VERIFIED（本轮无 GitHub 访问）** |
| 日志/Artifact 是否凭证泄漏 | 需 GitHub run logs/Artifacts | ⛔ **NOT VERIFIED（本轮无访问）**；静态层面 workflow 仅 `${{ secrets.* }}` 引用 + 注释无明文 |

**P4 判定：继承 PASS（静态/基线层面无新问题）；运行态（最近 run、logs/artifact 扫描）本轮 NOT VERIFIED，需 GitHub 只读复核。未重复修改任何 Workflow。**

---

## 7. 生产影响确认（全轮）

- **本轮生产影响：无。** 全程仅读取本地仓库文档/源码/`.github` 配置；**未连生产、未执行生产命令、未改配置、未部署、未跑扫描、未轮换凭据、未访问 1688**。
- 被引用历史报告所记载的授权内生产变更（非本轮）：DB 轮换、JWT 修复 3ae73d1、CMP Staging 部署、WP Core 7.1.5 受控更新、Hetzner Token 撤销/创建、Rescue root 重置。

---

## 8. NOT VERIFIED 清单（需生产/CMP/GitHub/官方来源，本轮本地无法验证）

| # | NOT VERIFIED 项 | 需要的访问/命令 |
|---|---|---|
| 1 | CMP 容器 CPU Limit/NanoCpus 实测 | `docker inspect ... NanoCpus/CpuQuota` |
| 2 | CMP MemoryReservation | `docker inspect ... MemoryReservation` |
| 3 | CMP 端口面原文（公网未暴露的实测） | `docker ps`（Ports）/ `ss -tlnp` |
| 4 | SSH Tunnel 是否唯一管理入口 | `ss -tlnp` + 防火墙规则只读 |
| 5 | 经宿主机路由访问生产的路径 | `docker network inspect`×2 + `iptables -t nat -L -n` |
| 6 | 八项 Consent 场景 Network Request 原始证据 | CMP Staging 浏览器 DevTools Network + 真实 GA4 DebugView |
| 7 | GA4 授权前非必要请求 / 重复 page_view | 同上（真实 GA4 Property） |
| 8 | New Session / Mobile Browser（真机）两场景 | CMP Staging 真机/新会话实测 |
| 9 | Hetzner Staging Complianz 是否真激活（矛盾裁定） | Staging `wp plugin list` / 页面源码 |
| 10 | 生产 GA4 Realtime/DebugView（等待真实访客） | GA4 后台 + Purge LiteSpeed + 真实访客 |
| 11 | Core 18 项逐项 CVE / 官方 Advisory | Patchstack / WordPress.org（本轮 web 工具不可用） |
| 12 | CVE-2026-104718 官方核验 | 同上 |
| 13 | ElementsKit/JegKit 具体 CVE 与官方修复版本 | 同上 |
| 14 | Round 6 生产 Core/插件/主题当前版本 | Hostinger 面板 / `wp-json` / `wp plugin list` |
| 15 | 购物车 / Checkout 回归 | 受控功能性回归（需授权） |
| 16 | 更新前恢复演练是否实际执行 | 历史操作记录（报告未记载） |
| 17 | DB 凭据 GitHub Secret 同步状态 | `gh secret list`（时间戳） |
| 18 | Hetzner 当前 Token 权限范围 / Read&Write 必要性 | Hetzner Console（Owner 待办） |
| 19 | Secret Scanning / Gitleaks 最近运行状态 | `gh run list` |
| 20 | CI 日志 / Artifact 凭证泄漏扫描 | GitHub run logs / Artifacts |

---

## 9. Owner 人工事项清单（详见交付 #7）

需 Owner 在外部系统操作：①1688 Cookie 官方登录+安全渠道写入（保持 BLOCKED）；②Hetzner Token 最小权限复核（Read&Write 是否降级 Read）；③生产插件升级授权（ElementsKit/JegKit）；④CMP Consent Owner 收敛路径二选一；⑤Purge LiteSpeed Cache；⑥root 密码明文副本处置；⑦确认接受 Consent Mode 未同意不采集行为。**开放/知情暂缓项**：新 Token 存 Secret、启用 2FA。

---

## 10. 本轮是否能宣布 D8-E 关闭 —— **不能**

**判断：D8-E 本轮（Round 6）不可宣布关闭，需 Owner 终审。** 理由：

1. **CMP 未闭环**：八项场景仅隔离环境结论级 PASS 且**全部缺 Network 原始证据**；New Session/Mobile 未测；Staging Complianz 状态矛盾；Consent Owner 与生产实现不一致（需 Owner 二选一）。→ Round5 Owner 验收条件①「CMP 真正部署并通过八项实测」**未满足**。
2. **WordPress 漏洞台账未闭环**：CVE/官方 Advisory 逐项对应全缺（本轮 web 不可用）；插件生产升级待授权；购物车/Checkout 回归未记录。
3. **凭据未全闭环**：Hetzner Token 保持 PARTIAL（最小权限待 Owner）；1688 保持 BLOCKED；2FA 保持 OWNER ACTION REQUIRED。→ Round5 验收条件③「所有有效历史机密完成轮换/吊销/独立验证」**部分未满足**。
4. **CI 运行态未复核**（本轮无 GitHub 访问），仅静态继承 PASS。

**按 Round5 Owner 指令「三个结果完成后才讨论 D9」与 Round6 性质（只读证据整理，非验收）**：本轮**只产出证据文档供 Owner 终审**，**不自行宣布 D8-E 通过或关闭**。D8-E 关闭与否、以及 CMP Consent Owner 路径、插件升级授权、Hetzner 最小权限、1688/2FA 处置，**均由 Owner 终审决定**。

---

## 11. 后续所需授权（供 Owner 决定下一轮范围）

| 授权类型 | 用途 |
|---|---|
| CMP Staging 只读访问（SSH Tunnel / 浏览器） | 补 CPU/内存参数、端口面、Network 证据、Complianz 状态 |
| 真实 GA4 Property/DebugView 访问（或真实访客触发） | 补 Consent 授权前/后请求证据 |
| Patchstack / WordPress.org 访问（或恢复 web 工具） | 补 CVE/Advisory 对应 |
| Hostinger 面板只读 | 补 WP/插件/主题当前版本 |
| GitHub 只读（`gh run list` / logs） | 补 CI 运行态与 artifact 泄漏扫描 |
| 生产插件升级授权（新授权） | ElementsKit/JegKit 生产升级 |

---

*D8-E Round 6 只读证据闭环汇总：2026-12-02。纯只读、零生产影响、零伪造；NOT VERIFIED 与 Owner 事项如实登记。D8-E 是否关闭交 Owner 终审。*
