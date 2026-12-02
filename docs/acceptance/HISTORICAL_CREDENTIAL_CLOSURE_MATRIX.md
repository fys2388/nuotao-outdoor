# 历史凭据状态对账矩阵（D8-E Round 6 · P3）

> **性质**：READ-ONLY EVIDENCE CLOSURE。**不读取任何明文**（DB 密码 / JWT / Hetzner Token / Rescue 密码 / 1688 Cookie 一律不读、不打印、不推断）。**不轮换、不撤销、不改 SSH 密钥、不访问 1688**。
> **本轮执行环境**：本地仓库 `E:\AI\nuotao-ai-os`。**无生产服务器 / GitHub / Hetzner Console / 1688 访问权限**。
> **铁律**：保持 Round 5 原始状态标记（含 PARTIAL / BLOCKED / OWNER ACTION REQUIRED），**不擅自升级为 PASS**；缺证据标 NOT VERIFIED。
> **生成日期**：2026-12-02

---

## 1. 对账总表（Round 6 只读核对，保持原状态）

| # | 凭据 | Round 5 收尾状态（原始，不改动） | Round 6 核对 | 本轮判定 |
|---|---|---|---|---|
| A | **DB 密码（PGPASSWORD）** | ✅ PASS——两次轮换，旧凭据全部失效，GitHub Secret 已同步 | 引用 `HISTORICAL_SECRET_FINAL_CLOSURE.md` §1 | **PASS（报告级）**；GitHub Secret 同步状态本轮未复核 → 见 §2.A |
| B | **JWT Signing Secret** | ✅ **VERIFIED — NO ROTATION REQUIRED**（保留，不无理由轮换） | 引用 `JWT_SIGNING_SECRET_VERIFICATION_REPORT.md` §5 | **VERIFIED（继承）**；见 §2.B |
| C | **Hetzner API Token** | ⏳ **PARTIAL**——新 Token 创建+验证(200)+旧 4 Token 撤销完成；**待 Owner 存 Secret/密码管理器 + 最小权限复核** | 引用 `HETZNER_API_TOKEN_ROTATION_REPORT.md` + `D8_E_ROUND5_FINAL_ACCEPTANCE_REPORT.md` §一 | **保持 PARTIAL**（不升级 PASS）；见 §2.C |
| D | **Rescue 凭据** | ✅ **PASS（阶段）**——暴露证据确认、root 密码重置、日常 SSH 正常、`nuotao-deploy-2024` 未改（Owner 已接受阶段结果） | 引用 `HETZNER_RESCUE_CREDENTIALS_CLOSURE_REPORT.md` §四 | **保持 PASS（阶段）**；root 重置证据见 §2.D |
| E | **1688 Cookie** | ⛔ **BLOCKED**——OWNER ACTION REQUIRED，需 Owner 官方登录 + 安全渠道写入 Secret | 引用 `HISTORICAL_SECRET_FINAL_CLOSURE.md` §3 + `OWNER_PENDING_ACTIONS.md` Item#4 | **保持 BLOCKED**；本轮不访问不获取，见 §2.E |
| F | **Hetzner 2FA** | ⏳ **OWNER ACTION REQUIRED**——未启用，Owner 需在官方 Console 启用（Owner 2026-11-21 决定暂缓，知情选择） | 引用 `OWNER_PENDING_ACTIONS.md` 决定记录 | **保持 OWNER ACTION REQUIRED**；见 §2.F |

---

## 2. 逐项对账明细

### A. DB 密码 — PASS（报告级）

| 项 | 证据（引用，无明文） | 判定 |
|---|---|---|
| 旧凭据失效 | `HISTORICAL_SECRET_FINAL_CLOSURE.md` §1：Round 3 `Nuotao_AxRG...` 已失效 + Round 4 `Db_2...` 生效；泄露值 `s2o7bdFw...` 已失效；新密码 ✅ CONNECT OK、所有旧密码 ❌ 认证失败 | ✅ VERIFIED（引用） |
| 服务器 .env | 已更新（脱敏，无明文残留） | ✅ VERIFIED（引用） |
| **GitHub Secret 同步** | §1 仅一句「已同步」，**无 GitHub Secret 列表/时间戳证据** | ⚠️ **报告级 VERIFIED，本轮未独立复核**（需 `gh secret list` + 更新时间，本轮无 GitHub 权限 → 该子项 **NOT VERIFIED（本轮）**） |

### B. JWT Signing Secret — VERIFIED（继承，不轮换）

| 项 | 证据（引用） | 判定 |
|---|---|---|
| 4 项验证（非法签名/过期/伪造 Admin 拒绝 + Refresh 不当 Access 被拒 + 缺失 Secret fail-closed + 86 字符随机） | `JWT_SIGNING_SECRET_VERIFICATION_REPORT.md` §1/§2 全 PASS | ✅ VERIFIED（引用） |
| 认证路径 type 校验 / fail-closed | 同报告 §3/§4（security.py L23-34、auth.py L63/L172） | ✅ VERIFIED（引用） |
| 轮换结论 | **VERIFIED — NO ROTATION REQUIRED**（未泄露、历史 token 已过期、伪造路径已修复 3ae73d1） | ✅ **继承，不无理由轮换**（符合 Round 6 指令 B） |

### C. Hetzner API Token — 保持 PARTIAL

| 项 | 证据（引用，无明文） | 判定 |
|---|---|---|
| 新 Token 创建+验证 | `HETZNER_API_TOKEN_ROTATION_REPORT.md`：`nuotao-agent-2026-rotated`，Read&Write，64 字符；`GET /v1/servers` → HTTP 200，server_count=1 | ✅ VERIFIED（引用） |
| 旧 4 Token 撤销 | `nuotao-unban-agent`/`rescue-fix`/`rescue-fix-write`/`server-fix-2026` 全部已删除 | ✅ VERIFIED（引用） |
| 安全存储（服务器侧） | `/root/.hetzner/api_token_new` chmod 600，明文未进聊天/Git | ✅ VERIFIED（引用） |
| **新 Token 是否存入 GitHub Secret / 密码管理器** | Owner 2026-11-21 决定**暂缓**（`OWNER_PENDING_ACTIONS.md`：Token 不可回看，重取=作废在用 Token，风险>收益） | ⏳ **OWNER 决定暂缓（知情选择，非遗漏）** |
| **当前权限范围 / 是否存在不必要 Read&Write** | 报告仅记载"Read & Write"，**未做最小权限复核** | ⏳ **OWNER ACTION REQUIRED（Item#3 待 Owner）** → 本轮 **NOT VERIFIED**（是否可降级为 Read 需结合业务写场景判定，Owner 决策） |

> **Round 6 指令 C 要求**："新 Token 是否安全存储、旧 Token 是否全撤销、当前权限范围、是否存在不必要 Read&Write"。核对结果：前两项 VERIFIED（引用）；**后两项（权限范围/Read&Write 必要性）= NOT VERIFIED 且属 Owner 待办**。**不将 PARTIAL 升级为 PASS。**

### D. Rescue 凭据 — 保持 PASS（阶段）

| 项 | 证据（引用，无明文） | 判定 |
|---|---|---|
| 暴露证据 | 活动日志：约 14 天前 Rescue enabled/disabled + 2 次 reboot | ✅ VERIFIED（引用） |
| 当前 Rescue 系统 | 未启用（无活跃 Rescue 密码） | ✅ VERIFIED（引用） |
| root 密码重置 | Hetzner Console "Reset Root Password"，旧密码失效；新密码存 `/root/.hetzner/rescue_root_password_new` chmod 600，未进聊天/Git/报告 | ✅ VERIFIED（引用） |
| 日常 SSH 未受影响 | `ssh -i id_ed25519_nuotao_new` 登录成功（whoami=root）；`PasswordAuthentication no`；`nuotao-deploy-2024` authorized_keys grep count=1（未修改） | ✅ VERIFIED（引用） |
| 不改 SSH 密钥（Round 6 指令 D） | 本轮未触碰任何 SSH 密钥 | ✅ 合规 |

### E. 1688 Cookie — 保持 BLOCKED（不访问不获取）

| 项 | 证据 | 判定 |
|---|---|---|
| 状态 | ⛔ BLOCKED，OWNER ACTION REQUIRED | ✅ 保持 |
| 旧 Cookie 失效证据 | `OWNER_PENDING_ACTIONS.md` Item#4：`verify-1688-cookie.yml` 用非硬编码商品实测，抓回 `1688 Product` 占位名（登录墙外壳）→ Cookie 过期 | ✅ VERIFIED（引用） |
| 轮换机制 | `rotate-1688-cookie.yml` 已建成并端到端验证（Secret→原子写 .env→重启→诊断；全程 `::add-mask::` 掩码，日志只回长度与有效/失效判定）；兜底假数据闸门（PR #13） | ✅ VERIFIED（引用） |
| 本轮动作 | **不访问 1688、不获取、不请求 Cookie**（符合 Round 6 指令 E） | ✅ 合规 |
| 待 Owner | 官方登录 → 粘入 Secret `ALI1688_LOGIN_COOKIE` → 触发轮换 workflow → 看诊断 `LOGIN_COOKIE VALID` | ⏳ OWNER ACTION REQUIRED |

### F. Hetzner 2FA — 保持 OWNER ACTION REQUIRED

| 项 | 证据 | 判定 |
|---|---|---|
| 状态 | 未启用（Console 提示 2FA not enabled） | ✅ 引用 `HETZNER_API_TOKEN_ROTATION_REPORT.md` 发现与建议 |
| Owner 决定（2026-11-21） | **暂不启用**（有邮件验证兜底，知情折中）；风险已知：2FA 强于邮件验证；建议确保邮箱密码强度 + 邮箱侧验证作为补偿；可日后随时启用 | ✅ 引用 `OWNER_PENDING_ACTIONS.md` 决定记录 |
| 本轮判定 | **保持 OWNER ACTION REQUIRED**（Owner 可随时启用，非 DSH 可代办） | ⏳ 保持 |

---

## 3. 本轮只读动作台账

| 动作 | 环境 | 结果 |
|---|---|---|
| 读取 6 份凭据相关报告 + `OWNER_PENDING_ACTIONS.md` + Round5 验收报告 | 本地仓库 | ✅ 引用 |
| 读取任何凭据明文 / Token / 密码 / Cookie | — | ⛔ **未执行（红线）** |
| `gh secret list`（复核 GitHub Secret 同步与时间戳） | GitHub | ⛔ NOT VERIFIED（无权限） |
| Hetzner Console 复核 Token 列表 / 权限 / 2FA | Hetzner | ⛔ NOT VERIFIED（无权限） |
| 1688 访问 / Cookie 获取 | — | ⛔ **未执行（红线，保持 BLOCKED）** |

---

## 4. 生产影响确认

**本轮生产影响：无。** 未轮换、未撤销、未改密钥、未访问外部凭据系统；仅读取本地报告。

## 5. 本项状态判定

**PARTIAL（对账完成，状态保持）** —— A/B/D 有报告级 VERIFIED（B 明确 NO ROTATION REQUIRED）；C 保持 **PARTIAL**（权限范围/最小权限待 Owner）；E 保持 **BLOCKED**；F 保持 **OWNER ACTION REQUIRED**；A 的"GitHub Secret 同步"本轮未独立复核。**无一项被擅自升级或降级。**

---

*历史凭据状态对账矩阵：2026-12-02，Round 6 只读证据闭环。不读明文、不轮换、状态保持原判。*
