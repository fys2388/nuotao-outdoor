# F-2 — 管线/工作流统一实施 · 范围准备草案

> 状态：**SCOPE PREPARATION ONLY**（范围草案，非实施授权）
> 分支：p0-2-5c-listing-gate-audit（纯文档提交）
> 基线：2dda4f6（K2 设计审查 CLOSED / ACCEPTED）
> 上游：P0-2.5C Listing Gate 审计（CLOSED）+ K2 双路径设计审查（CLOSED）
> 本文件只交**实施范围与工作量估计**，不含代码改动，不自行实施，不自行宣布 F-2 关闭。

---

## 1. F-2 任务定位

### 1.1 F-2 是什么

F-2 是 P0-2.5C Listing Gate 审计与 K2 设计审查遗留的**实施阶段**，目标：把两条 Gate 路径的"设计选择"固化为"真实代码 + 测试护栏"，消除 `candidate_status` 输入缺失缺陷，补齐管线侧测试护栏。

### 1.2 F-2 不是什么

- **不是** CI 机密 F2（那是 E-16/D8-E 遗留，已于 F2_PRODUCTION_SECRET_REMEDIATION_REPORT.md 完成，与本 F-2 无关）。
- **不是** 统一两条 Gate 路径判定逻辑（K2 方向一"统一规则"，已判为超出 F-2 边界——见 K2 §4.1）。
- **不是** 业务语义改动（两条路径的判定差异是**设计选择**，F-2 不改语义）。

### 1.3 授权状态

| 项目 | 状态 |
|---|---|
| F-2 范围准备（本文件） | AUTHORIZED — SCOPE PREPARATION ONLY |
| F-2 实施代码改动 | **NOT AUTHORIZED**（需 ChatGPT 另行授权） |
| F-2 新增测试 | **NOT AUTHORIZED**（需 ChatGPT 另行授权） |
| K2 代码修复 | NOT AUTHORIZED |
| F-2 合并 main / 生产部署 | NOT AUTHORIZED |

---

## 2. F-2 待办清单（来源：K2 设计审查 CLOSED 项）

### 2.1 待办 A：`candidate_status` 输入补齐（P2 缺陷修复）

**缺陷登记**：K2 §6 风险清单 — `unapproved_candidate` 在 dict 路径实际不生效（输入缺失）

**现状（VERIFIED）**：
- dict 路径 Gate `:409-414` 仅当 payload 携带 `candidate_status` 字段时才判 `unapproved_candidate`（HARD_BLOCK）。
- `_generate_listing_data`（`product_pipeline_service.py`）**不填充** `candidate_status` 字段。
- 后果：管线 auto_list 推送 `candidate_status="candidate"` 的商品，dict 路径**不拦**。

**F-2 待办 A 范围**：
- 在 `_generate_listing_data` 产物中补齐 `candidate_status` 字段。
- 数据来源：产品工作流 `v3_gate` 阶段（`V1-V12` 一票否决 + Nuotao Score）已生成候选状态，需串联到 `listing_data`。
- 预估改动：1 个函数（`_generate_listing_data`）+ 1 处数据串联（v3_gate → listing_data）。
- 预估工作量：1-2 小时（含联调）。
- 风险：改动 `_generate_listing_data` 产物会影响下游 4 个调用方（pipeline confirm_and_list / auto_list / legacy single / batch），需回归测试。

### 2.2 待办 B：测试护栏补齐（P2）

**缺陷登记**：K2 §6 — 测试护栏缺失（Resume 重评 + K2 路径差异）

**现状（VERIFIED，K2 §5 T1-T10 已设计未编写）**：

| # | 测试场景 | 目的 |
|---|---|---|
| T1 | ORM 路径 `unapproved_candidate` 阻断 | 验证 ORM 硬阻断 |
| T2 | dict 路径 `unapproved_candidate` 阻断（补 candidate_status 后） | 验证 dict 硬阻断 |
| T3 | dict 路径无 candidate_status 字段静默 | 文档化当前行为（补齐前） |
| T4 | dict 路径 CJK 文案 → `cjk_without_localization` | 验证 dict 更严行为 |
| T5 | ORM 路径 CJK 已批准 → `cjk_in_approved_copy` | 验证 ORM REVIEW 级 |
| T6 | ORM 路径 unapproved_copy | 验证文案审批检查 |
| T7 | ORM 路径 thin_copy | 验证文案完整度检查 |
| T8 | HARD_BLOCK 不可被 force 绕过 | 验证 Listing Approved 独立保护 |
| T9 | Resume 重评 Gate | 验证工作流重评行为 |
| T10 | K2 路径差异对照 | 验证相同输入两路径对照 |

**F-2 待办 B 范围**：
- 实施 T1-T10 测试（建议文件：`tests/test_listing_gate_k2_guardrails.py`）。
- 预估改动：1 个新测试文件（约 10 个测试函数）。
- 预估工作量：3-4 小时（含 fixture 准备 + Testcontainers 集成）。
- 依赖：待办 A 完成后 T2/T3 才可准确断言。

### 2.3 待办 C：dict 路径更严行为文档化（P2，VERIFIED 设计选择）

**现状**：K2 §6 — `cjk_without_localization` dict 路径更严（统一 HARD_BLOCK），VERIFIED（设计选择）。

**F-2 待办 C 范围**：
- 在 `evaluate_gate_from_dict` docstring 明示：dict 路径 CJK 文案**统一 HARD_BLOCK**（不区分已批准/未批准），是**有意设计选择**（管线侧无审批信号，fail-closed）。
- 预估改动：docstring 注释（1 处）。
- 预估工作量：10 分钟。

---

## 3. F-2 范围边界（明确不做）

| 不做项 | 理由 |
|---|---|
| 统一两条 Gate 路径判定逻辑（K2 方向一） | K2 §4.1 已判超边界——改动面大，影响管线 auto_list 自动上架行为 |
| 改动 `unapproved_copy` / `thin_copy` / `cjk_in_approved_copy` 判定 | B 类差异是**设计选择**（dict 无审批信号），F-2 不改语义 |
| 改动 Listing Approved gate 独立保护 | 已 VERIFIED 独立执行 `listing_publish.py:414`，`force` 不可绕过，无需改 |
| 改动 0076 migration | 未提交用户修改，严格保护 |
| F-2 合并 main / 生产部署 | 需 ChatGPT 另行授权 |
| E-22-C / P0-4 / 139 | 保持 DEFERRED，F-2 不涉及 |

---

## 4. 工作量汇总

| 待办 | 改动范围 | 预估工时 | 风险 |
|---|---|---|---|
| A：candidate_status 输入补齐 | 1 函数 + 1 数据串联 | 1-2h | 中（影响 4 个调用方） |
| B：测试护栏 T1-T10 | 1 新测试文件（约 10 函数） | 3-4h | 低（仅测试） |
| C：dict docstring 文档化 | 1 处 docstring | 10min | 无 |
| **合计** | — | **约 5-7h** | — |

---

## 5. 实施前置条件（需 ChatGPT 授权）

1. **F-2 实施授权**：授权改动 `_generate_listing_data`（待办 A）+ 新增测试（待办 B）+ docstring（待办 C）。
2. **分支策略确认**：F-2 实施分支从哪个基线拉（建议 `2dda4f6`）。
3. **回归测试策略**：待办 A 影响 4 个调用方，是否要求跑全量管线回归测试？
4. **测试环境**：T1-T10 是否使用 Testcontainers 集成测试（含 PostgreSQL）？

---

## 6. F-2 范围准备结论

- F-2 共 3 项待办（A/B/C），合计约 5-7 小时，改动范围可控（1 函数 + 1 测试文件 + 1 docstring）。
- 待办 A 是**P2 缺陷修复**（candidate_status 输入缺失），待办 B 是**测试护栏**（K2 遗留），待办 C 是**文档化**（零风险）。
- 待办 A 影响面最大（4 个调用方），建议实施时优先级：**C（零风险）→ B（仅测试）→ A（需回归）**。
- F-2 不改业务语义、不改 Listing Approved 独立保护、不动 0076、不合并 main。
- F-2 范围准备完成，**交 ChatGPT 审查并决定是否授权 F-2 实施**。

---

## 7. 安全约束遵循

- 全程只读业务源码，未改任何业务代码/测试/Gate 规则/Migration/审批机制。
- 未合并 main、未部署、未连生产、未碰 0076 未提交修改。
- 本文件只交范围草案，不含代码改动，不自行实施，不自行宣布 F-2 关闭。
- F-2 实施决策权在 ChatGPT。
