# Owner 安全人工事项清单（D8-E Round 6 · P3 + 跨项汇总；**Round 7 刷新**）

> **性质**：READ-ONLY EVIDENCE CLOSURE 产物。本清单**只登记需 Owner 在外部系统/控制台人工操作**的事项，DSH **不可代办、未代办**。
> **生成日期**：2026-12-02。**不重复罗列已被 Owner 明确"暂缓/晚点做"且知情的事项为阻塞项，但保留为开放项。**
> **🔄 Round 7 刷新（2026-12-03）**：Round 7 复核后**原 9 项 Owner 事项 + 6 项补证事项全部保留、状态不变**（均仍待 Owner，DSH 未代办）。Round 7 仅**细化**第 6 项（CMP Consent Owner 收敛）的收敛建议与前置条件（见 `CMP_CONSENT_ARCHITECTURE_RECONCILIATION.md` §3），并新增对 Round 7 两份 BLOCKED 产物的登记（见 §5）。**未删改任何历史条目，未代替 Owner 操作任何外部账户。**

---

## 1. 需 Owner 操作的安全事项（按紧急度）

| # | 事项 | 外部系统 | 现状 | 来源 | Round 6 判定 |
|---|---|---|---|---|---|
| 1 | **1688 Cookie 官方登录 + 安全渠道写入** | 1688 + GitHub Secret `ALI1688_LOGIN_COOKIE` + `Rotate 1688 LOGIN_COOKIE` workflow | ⛔ BLOCKED；机制已就绪（轮换 workflow 端到端验证、掩码、兜底闸门 PR#13） | `OWNER_PENDING_ACTIONS.md` Item#4；`HISTORICAL_SECRET_FINAL_CLOSURE.md` §3 | **OWNER ACTION REQUIRED（保持）** |
| 2 | **复核 Hetzner API Token 最小权限**（当前 Read & Write 是否必需；若无需写权限则降级 Read） | Hetzner Console → API tokens | ⏳ 待 Owner；报告仅记载"Read & Write"，未做最小权限复核 | `OWNER_PENDING_ACTIONS.md` Item#3；`HISTORICAL_CREDENTIAL_CLOSURE_MATRIX.md` §2.C | **OWNER ACTION REQUIRED（本轮 NOT VERIFIED）** |
| 3 | **（开放/已知情暂缓）新 API Token 存 GitHub Secret 或密码管理器** | GitHub Secret `HETZNER_API_TOKEN` / 密码管理器 | Owner 2026-11-21 决定**暂缓**（Token 不可回看，重取=作废在用 Token，风险>收益；服务器侧已 chmod 600 存储） | `OWNER_PENDING_ACTIONS.md` 决定记录 | **开放项（Owner 知情暂缓，非阻塞）** |
| 4 | **（开放/已知情暂缓）启用 Hetzner 账号 2FA** | Hetzner Console → 账号安全 | Owner 2026-11-21 决定**暂不启用**（邮件验证兜底；风险已知） | 同上 | **开放项（OWNER ACTION REQUIRED 保持）** |
| 5 | **生产插件升级授权**：ElementsKit 4.0.7→≥4.2.0、Jeg Kit 3.2.20→≥3.3.1（Staging 已验证兼容） | 生产 WP（Hostinger） | 待 Owner 新授权（不得未经授权改生产插件） | `WORDPRESS_PLUGIN_COMPATIBILITY_REPORT.md` §3/§4 | **OWNER ACTION REQUIRED** |
| 6 | **（开放）CMP Consent Owner 收敛路径二选一**：回归 Complianz（生产下线 Code Snippet banner）或修订决策（承认 Code Snippet 为实际 Owner） | 生产 WP / 决策文档 | 分歧已登记，本轮不代选 | `CMP_CONSENT_OWNER_FINAL_DECISION.md` §3 | **OWNER ACTION REQUIRED（决策）** |
| 7 | **（开放）Purge LiteSpeed Cache**，使真实访客看到 GA4 + Consent banner（AI1 账号无法访问 LiteSpeed 管理页） | 生产 WP LiteSpeed | 待 Owner 手动执行 | `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §3.5 | **OWNER ACTION REQUIRED（轻量）** |
| 8 | **（开放）新 root 密码服务器明文副本处置**：`/root/.hetzner/rescue_root_password_new` 是否保留 | 生产服务器 | 待 Owner 确认：不需要则安全转存后删除服务器明文副本；需要则保留 chmod 600 并记录用途 | `OWNER_PENDING_ACTIONS.md` 待确认事项 | **OWNER ACTION REQUIRED（开放）** |
| 9 | **（开放）确认接受"Consent Mode 下未同意用户不采集"的合规行为**（GA4 数据量会低于无 Consent 时期） | — | 待 Owner 确认 | `GA4_PRODUCTION_EFFECTIVENESS_VERIFICATION.md` §5 建议 | **OWNER ACTION REQUIRED（确认）** |

---

## 2. 已闭环 / 无需 Owner 再操作的项（对照，避免重复开工）

| 项 | 结论 | 依据 |
|---|---|---|
| DB 密码轮换 | ✅ PASS（旧凭据全失效） | `HISTORICAL_SECRET_FINAL_CLOSURE.md` §1 |
| JWT Signing Secret | ✅ **VERIFIED — NO ROTATION REQUIRED**（**不轮换**） | `JWT_SIGNING_SECRET_VERIFICATION_REPORT.md` §5 |
| Hetzner 旧 4 Token 撤销 | ✅ 完成 | `HETZNER_API_TOKEN_ROTATION_REPORT.md` |
| Rescue root 密码重置 + 日常 SSH 未受影响 | ✅ PASS（阶段，Owner 已接受） | `HETZNER_RESCUE_CREDENTIALS_CLOSURE_REPORT.md` §四 |
| WP Core 7.1.5 受控更新 | ✅ 完成（生产回归 200） | `WORDPRESS_CORE_7_1_5_PRODUCTION_UPDATE_REPORT.md` |

---

## 3. Round 6 新增 / 需授权的补证事项（非安全操作，属只读补证，需 Owner 授权访问）

| # | 补证项 | 需要的访问/命令 | 关联交付 |
|---|---|---|---|
| N1 | CMP 容器 CPU/MemoryReservation 实测、端口面、防火墙、宿主路由 | CMP 宿主机只读：`docker inspect` / `docker ps` / `ss -tlnp` / `iptables -L -n` | `CMP_DOCKER_RESOURCE_AND_NETWORK_EVIDENCE.md` |
| N2 | 八项 Consent 场景 Network Request 原始证据 + 真实 GA4 DebugView + 移动真机 | CMP Staging 浏览器 DevTools + GA4 后台 | `CMP_CONSENT_EIGHT_SCENARIO_EVIDENCE.md` |
| N3 | Staging Complianz 是否真激活（解决两报告矛盾） | Staging `wp plugin list` / 页面源码 | 同上 |
| N4 | Core 18 项漏洞逐项 CVE / Elementor CVE-2026-104718 官方核验 | Patchstack / WordPress.org Security（本轮 web 工具不可用） | `WORDPRESS_CORE_CVE_RECONCILIATION.md` |
| N5 | 生产 Core/插件/主题当前版本、购物车/Checkout 回归 | Hostinger 面板 / `wp-json` / 受控 Checkout 回归（需授权） | `WORDPRESS_CURRENT_VERSION_READONLY_AUDIT.md` |
| N6 | GitHub Secret 同步状态与 CI 运行复核 | `gh secret list` / `gh run list`（GitHub 只读） | 汇总报告 P4 |

---

## 5. Round 7 刷新记录（2026-12-03，不改历史条目）

### 5.1 仍待 Owner 人工处理的 8 项（逐项确认，状态不变）

Round 7 逐项复核，以下 8 项**全部仍待 Owner 人工操作，DSH 未代办、不得代办**：

| Round 7 # | 事项 | 对应 §1 条目 | Round 7 状态 |
|---|---|---|---|
| F7-1 | **1688 Cookie**：Owner 官方登录 + 安全渠道写入 Secret（DSH 不访问不获取） | §1 #1 | ⛔ **保持 BLOCKED**（轮换机制已就绪，待 Owner 官方登录写入；DSH 不访问 1688、不获取 Cookie） |
| F7-2 | **Hetzner API Token**：存储到安全渠道 + 最小权限复核（Read & Write 是否可降 Read） | §1 #2 + #3 | ⏳ **待 Owner**（最小权限复核 NOT VERIFIED；存 Secret 为 Owner 知情暂缓项） |
| F7-3 | **Hetzner 2FA**：Owner 在官方 Console 启用 | §1 #4 | ⏳ **待 Owner**（知情暂缓，保持开放） |
| F7-4 | **root 密码明文副本处置**：`/root/.hetzner/rescue_root_password_new` 是否保留 | §1 #8 | ⏳ **待 Owner 确认** |
| F7-5 | **生产插件升级授权**：ElementsKit Lite / Jeg Kit | §1 #5 | ⏳ **待 Owner 新授权**（不得未经授权改生产插件） |
| F7-6 | **CMP Consent Owner 收敛路径二选一** | §1 #6 | ⏳ **待 Owner 终审**（Round 7 细化两路径 + 前置条件，见 §5.3） |
| F7-7 | **Purge LiteSpeed Cache** | §1 #7 | ⏳ **待 Owner 手动执行** |
| F7-8 | **确认接受 Consent Mode 未同意不采集行为** | §1 #9 | ⏳ **待 Owner 确认** |

> **Round 7 边界**：以上 8 项 DSH **一律未执行、未连接任何外部系统、未代 Owner 操作任何账户**（未访问 1688、未登录 Hetzner Console、未改生产插件、未 Purge 缓存、未二选一 CMP 路径）。

### 5.2 Round 7 新增 BLOCKED 产物登记（需 Owner 授权才能解除）

| # | BLOCKED 项 | 阻塞原因 | 需 Owner 授权的访问 | 关联 Round 7 交付 |
|---|---|---|---|---|
| B7-1 | CMP Staging 八项场景补测（Network 证据 / New Session / Mobile / 默认 denied / Statistics Only / Reject / Withdraw / 重复 gtag） | 无 CMP Staging + GA4 后台访问 | CMP Staging 浏览器交互 + 真实 GA4 DebugView（§3 N2/N3） | `CMP_STAGING_ROUND7_TEST_EVIDENCE.md`（8/8 NOT VERIFIED） |
| B7-2 | CI Secret 运行态核验（最近 run / Secret Scanning / 日志 / Artifact / 运行时隔离） | 无 GitHub Actions 运行态访问 | GitHub 只读（`gh run list` / logs / Artifacts）（§3 N6） | `CI_SECRET_RUNTIME_VERIFICATION.md`（运行态 BLOCKED） |

### 5.3 第 6 项（CMP Consent Owner）收敛前置条件细化（不代选）

Round 7 在 `CMP_CONSENT_ARCHITECTURE_RECONCILIATION.md` §3 细化两条收敛路径的**共同前置条件**，供 Owner 决策时一并考虑（**仍不代 Owner 二选一**）：
1. 先裁定 Hetzner Staging Complianz 是否真激活（`wp plugin list` / 页面源码，解 §1 #6 关联矛盾）。
2. 补八项场景 Network 原始证据 + 重复 gtag/page_view 检测（同 B7-1）。
3. 路径 1（回归 Complianz）需生产变更新授权 + 法务文案；路径 2（修订决策承认 Code Snippet）需补齐 Snippet 的同意记录/撤回入口/政策链接并排查双 banner。

---

## 7. 本轮边界重申（Round 6 + Round 7 合并）

- 本清单为**登记**，DSH **未执行**表中任何 Owner 操作。
- 未读取任何凭据明文；未访问 1688；未改 SSH 密钥；未轮换/撤销任何 Token；未改生产配置。
- 第 3 节 N1–N6 属**只读补证**，执行仍需 Owner 授权相应访问（本轮无权限，均 NOT VERIFIED）。
- **Round 7 追加**：未代替 Owner 操作任何外部账户（未访问 1688 / 未登录 Hetzner Console / 未改生产插件 / 未 Purge 缓存 / 未二选一 CMP 路径 / 未连 Staging / 未访问 GA4 后台 / 未连 GitHub Actions）。Round 7 纯只读 + 文档产出。

---

*Owner 安全人工事项清单：2026-12-02 创建（Round 6），2026-12-03 Round 7 刷新。DSH 未代办任何 Owner 操作；历史条目保留未删改。*
