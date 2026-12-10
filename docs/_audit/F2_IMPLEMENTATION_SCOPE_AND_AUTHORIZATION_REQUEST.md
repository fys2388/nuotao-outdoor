# F-2 — Listing Gate 实施范围与授权申请

> 状态：**SCOPE PREPARATION / APPLICATION PREPARATION ONLY**（范围申请，非实施授权）
> 分支：p0-2-5c-listing-gate-audit（纯文档提交）
> 基线：9e5db93（F-2 范围草案）/ 2dda4f6（K2 设计审查 CLOSED）/ f14d24f（P0-2.5C R1-3 CLOSED）
> 上游：P0-2.5C Listing Gate 审计（CLOSED）+ K2 双路径设计审查（CLOSED / ACCEPTED — DESIGN ONLY）
> 本文件只交**缺陷→需求映射、修改范围、实施步骤、验收标准**，不含代码改动，不自行实施，不自行宣布 F-2 获得授权。

---

## 1. 授权级别

- AUTHORIZED — SCOPE PREPARATION ONLY / NON-PRODUCTION / READ-ONLY SOURCE REVIEW
- 本授权不包含代码实施。
- F-2 实施必须等待 Owner 单独明确批准。

---

## 2. 缺陷与需求映射

### 2.1 缺陷清单（来源：K2 设计审查 CLOSED 项）

| 缺陷 ID | 来源 | 级别 | 状态 | 说明 |
|---|---|---|---|---|
| DEF-1 | K2 §6 风险清单 | P2 OPEN | 后续实施需处理 | `unapproved_candidate` 输入缺失：`_generate_listing_data` 不填充 `candidate_status`，dict 路径 `:409-414` 仅当 payload 携带该字段才判，实际不触发 |
| DEF-2 | K2 §6 风险清单 | P2 OPEN | 待后续测试 | Resume 重评缺少测试护栏 |
| DEF-3 | K2 §6 风险清单 | P2 OPEN | 待后续测试 | K2 路径差异缺少测试护栏 |

### 2.2 缺陷→需求映射

| 缺陷 | 需求 | 对应待办 | 优先级 |
|---|---|---|---|
| DEF-1 | REQ-1：`_generate_listing_data` 补齐 `candidate_status` 输入，消除 dict 路径 `unapproved_candidate` 输入缺失 | 待办 A | 高（HARD_BLOCK 实际失效） |
| DEF-2 | REQ-2：补齐 Resume 重评测试护栏（T8-T10） | 待办 B | 中 |
| DEF-3 | REQ-3：补齐 K2 路径差异测试护栏（T1-T7 + T10） | 待办 B | 中 |
| — | REQ-4：dict 路径更严行为文档化（`cjk_without_localization` 统一 HARD_BLOCK） | 待办 C | 低（零风险） |

---

## 3. K2 设计决策映射

### 3.1 K2 终审批准的设计边界

| 检查类型 | 设计要求 | F-2 对应实施 |
|---|---|---|
| HARD_BLOCK | 两条路径均必须执行不可绕过的硬阻断检查 | REQ-1（补齐 `candidate_status`，使 `unapproved_candidate` HARD_BLOCK 在 dict 路径实际生效） |
| REVIEW 文案质量 | 根据实际审批信号和调用职责决定检查位置 | 不改（dict 路径无审批信号是**设计选择**，F-2 不补） |
| 缺少审批信号 | **不得默认为 approved**，须明确表达 unknown/unavailable | 验收标准（实施时检查 dict 路径无静默 approved） |
| Listing Approved | 独立人工审批保护，不得被 force 绕过 | 验收标准（T8 覆盖，实施时不改 `listing_publish.py:414` 独立保护） |
| Resume | 重新执行当前阶段时重新评估 Gate | T9（断言实际重新调用 Gate，非仅阶段重启） |
| Candidate 状态 | 必须明确传递和校验，不能依赖缺失字段默认放行 | REQ-1（补齐 `candidate_status` 输入） |

### 3.2 ChatGPT 关键原则（实施必须遵循）

1. **缺少审批信号不得默认为 approved**：dict 路径 `:319-321` 注释明示"无审批信号"是设计选择，但实施时必须确保"缺少信号"明确表达为 unknown/unavailable，**不能静默转换成安全通过**。
2. **不能因字段缺失认定所有调用方都缺 candidate 状态**：其他调用方（legacy single `:78`、batch `:99`）可能传入 `candidate_status`，必须在实施前**分别验证**每个调用方的实际输入。

---

## 4. 调用方兼容性分析（ChatGPT 要求分别验证）

| 调用方 | 位置 | 当前输入是否含 `candidate_status` | 兼容性影响 | 验证需求 |
|---|---|---|---|---|
| S10 `_stage_listing_gate` | `product_factory_orchestrator.py:1401` | **否**（`_generate_listing_data` 不填充） | 补齐后 S10 输入含 `candidate_status`，`unapproved_candidate` 检查生效 | **VERIFIED 需补齐**（实施前需串联 v3_gate → listing_data） |
| `list_to_woocommerce` | `product_listing_service.py:472` | **不确定**（上游 4 个调用方传入的 dict 可能含/不含） | 补齐 `_generate_listing_data` 后，pipeline confirm_and_list/auto_list 的 listing_data 含 `candidate_status`；legacy single/batch 传入 `product.model_dump()` 可能含（ORM 行有 `candidate_status` 字段） | **NOT VERIFIED 需分别验证**（legacy single/batch 实际输入） |
| legacy single | `product_listing.py:78` | 需验证（`product.model_dump()` 可能含 ORM `candidate_status`） | 若含，补齐后无行为变化（已判）；若不含，补齐后仍不判（输入缺失） | **实施前需验证** |
| batch | `product_listing.py:99` → `:859` | 需验证（同上） | 同上 | **实施前需验证** |
| pipeline confirm_and_list | `product_pipeline_service.py:1796` | **是**（`_generate_listing_data` 产物，补齐后含） | 补齐后 `unapproved_candidate` 检查生效 | **VERIFIED 需补齐** |
| pipeline auto_list | `product_pipeline_service.py:2129` | **是**（同上） | 补齐后 `unapproved_candidate` 检查生效 | **VERIFIED 需补齐** |

### 4.1 兼容性结论

- **S10 / pipeline confirm_and_list / auto_list**：补齐 `_generate_listing_data` 后输入含 `candidate_status`，`unapproved_candidate` 检查生效——这是**F-2 主要目标**。
- **legacy single / batch**：传入 `product.model_dump()`，ORM `Product` 行含 `candidate_status` 字段，`model_dump()` **可能**含该字段——**实施前需分别验证**（ChatGPT 要求）。
- **兼容性风险**：补齐后，若 pipeline 推送 `candidate_status="candidate"` 的商品，dict 路径将判 `unapproved_candidate` HARD_BLOCK（422/`success=False`），**改变当前管线自动上架行为**（当前不拦）。这是 F-2 的预期效果，但需回归测试确认。

---

## 5. 预计修改文件清单

| 文件 | 改动类型 | 改动范围 | 风险 |
|---|---|---|---|
| `backend/app/services/product_pipeline_service.py` | 业务源码（`_generate_listing_data`） | 补齐 `candidate_status` 字段（串联 v3_gate → listing_data） | **中**（影响 4 个调用方） |
| `backend/tests/test_listing_gate_k2_guardrails.py` | 新增测试 | T1-T10 测试（约 10 个测试函数） | **低**（仅测试） |
| `backend/app/services/listing_gate.py` | docstring（`evaluate_gate_from_dict`） | 文档化 dict 路径 CJK 更严行为（设计选择） | **无** |

**总计**：3 文件（1 业务源码 + 1 新增测试 + 1 docstring）。

---

## 6. T1-T10 测试实施计划

| # | 测试场景 | 测试函数建议 | 断言 | 覆盖路径 | 对应缺陷 |
|---|---|---|---|---|---|
| T1 | 相同输入（含 candidate_status="candidate"）ORM 路径 | `test_orm_gate_blocks_unapproved_candidate` | `status=="blocked"`, `unapproved_candidate in codes` | ORM | — |
| T2 | 相同输入（含 candidate_status="candidate"）dict 路径 | `test_dict_gate_blocks_unapproved_candidate` | `status=="blocked"`, `unapproved_candidate in codes` | dict | DEF-1 |
| T3 | dict 路径无 candidate_status 字段 | `test_dict_gate_silent_without_candidate_status` | `unapproved_candidate not in codes`（当前行为，非缺陷） | dict | DEF-1（补齐前） |
| T4 | dict 路径 CJK 文案 → `cjk_without_localization`（HARD_BLOCK） | `test_dict_gate_cjk_blocks` | `status=="blocked"`, `cjk_without_localization in codes` | dict | DEF-3 |
| T5 | ORM 路径 CJK + 已批准文案 → `cjk_in_approved_copy`（REVIEW） | `test_orm_gate_cjk_approved_review` | `status=="needs_review"`, `cjk_in_approved_copy in codes` | ORM | DEF-3 |
| T6 | ORM 路径 unapproved_copy | `test_orm_gate_unapproved_copy` | `status=="needs_review"`, `unapproved_copy in codes` | ORM | DEF-3 |
| T7 | ORM 路径 thin_copy | `test_orm_gate_thin_copy` | `status=="needs_review"`, `thin_copy in codes` | ORM | DEF-3 |
| T8 | HARD_BLOCK 不可被 force 绕过 | `test_hard_block_not_forceable` | `blocked` 状态 + `force=True` 仍 422 | 两路径 | DEF-2 |
| T9 | Resume 重评 Gate | `test_resume_reevaluates_gate` | resume 后 S10 重执行 → Gate 基于最新 meta 重评（断言实际重新调用 Gate） | S10 | DEF-2 |
| T10 | K2 路径差异对照 | `test_k2_path_difference` | 相同输入（含 candidate_status + CJK + 已批准）两路径对照 | 两路径 | DEF-3 |

### 6.1 测试实施特别保证（ChatGPT 要求）

- 两条路径相同输入对照，明确预期差异。
- HARD_BLOCK 不可被 force 绕过。
- Listing Approved 是独立保护条件。
- dict 缺少审批信号时**不能被默认判为 approved**。
- `candidate_status` 缺失和有效状态均有测试（T2 + T3）。
- Resume 重评**断言实际重新调用 Gate**，非仅阶段重启。
- 测试不能只验证函数返回值，还应验证关键发布决策不会被不同入口意外绕过。

### 6.2 测试环境

- 建议使用 Testcontainers 集成测试（含 PostgreSQL）。
- fixture 准备：预置合规 `listing_data`（含 `candidate_status`）+ 预置不合规 `listing_data`（缺 `candidate_status`）。

---

## 7. 数据与迁移影响分析

| 影响项 | 说明 | 风险 |
|---|---|---|
| 数据库 schema | **无改动**（`candidate_status` 是 ORM `Product` 行已有字段，`_generate_listing_data` 串联到 listing_data dict，不改 schema） | 无 |
| 数据迁移 | **无**（不改已有数据，仅改新生成的 listing_data） | 无 |
| Listing Data 兼容性 | 补齐后新生成的 listing_data 含 `candidate_status`，旧 listing_data 不含（输入缺失，dict 路径静默不判，非缺陷） | 低 |
| 0076 migration | **严格保护**，F-2 不触碰 | 无 |

---

## 8. 回归风险

| 风险项 | 说明 | 缓解措施 |
|---|---|---|
| `candidate_status` 补齐改变管线自动上架行为 | 补齐后 pipeline auto_list 推送 `candidate_status="candidate"` 的商品将判 HARD_BLOCK（422/`success=False`），**改变当前不拦行为** | 这是 F-2 预期效果（消除 HARD_BLOCK 失效）；需回归测试确认 pipeline 现有测试仍通过 |
| `_generate_listing_data` 改动影响 4 个调用方 | S10 / list_to_woocommerce / pipeline confirm_and_list / auto_list | 需跑 pipeline 全量回归测试 + 新增 T1-T10 |
| legacy single / batch 兼容性 | 传入 `product.model_dump()` 可能含 `candidate_status`（ORM 字段），需验证 | 实施前分别验证（ChatGPT 要求），T1/T2 覆盖 |
| 新增测试影响 CI | 新增测试文件（约 10 个测试函数）影响 CI 时长 | 测试用 Testcontainers，预估 +3-5 分钟 CI 时长 |

---

## 9. 实施步骤（非生产）

1. **实施前验证**（只读，不改代码）：
   - 验证 legacy single / batch 实际输入是否含 `candidate_status`（ChatGPT 要求）。
   - 验证 pipeline 现有测试基线（确认补齐前全部通过）。
2. **待办 C（零风险）**：docstring 文档化 dict 路径 CJK 更严行为。
3. **待办 B（仅测试）**：实施 T1-T10 测试（先 T3 断言当前行为，后 T2 断言补齐后行为）。
4. **待办 A（需回归）**：补齐 `_generate_listing_data` `candidate_status` 输入。
5. **回归测试**：跑 pipeline 全量回归 + T1-T10。
6. **提交 PR**：Conventional Commits `fix(pipeline): 补齐 candidate_status 输入 + 测试护栏`。
7. **等待 Owner 终审**。

---

## 10. 验收标准

- [ ] T1-T10 全部通过。
- [ ] pipeline 现有测试基线全部通过（补齐不破坏现有行为）。
- [ ] legacy single / batch 兼容性已分别验证（ChatGPT 要求）。
- [ ] docstring 文档化完成（dict 路径 CJK 更严行为）。
- [ ] 实施前验证：dict 路径无"缺少审批信号默认 approved"（ChatGPT 原则）。
- [ ] 纯文档 + 代码 + 测试提交，未改 Gate 语义/审批机制/Migration。
- [ ] 未合并 main、未部署、未连生产、未碰 0076。
- [ ] 等待 Owner 单独批准 F-2 实施后才合并。

---

## 11. 权限需求

| 权限 | 需求 |
|---|---|
| F-2 实施授权 | **需 Owner 单独明确批准**（本申请不自行授权） |
| 合并 main | 需 Owner 另行授权 |
| 生产部署 | 需 Owner 另行授权（F-2 本身不含部署） |
| 数据库迁移 | **无**（F-2 不涉及） |
| 0076 修改 | **严格保护**（F-2 不触碰） |

---

## 12. 不在本次范围内的事项

| 不做项 | 理由 |
|---|---|
| 统一两条 Gate 路径判定逻辑（K2 方向一） | K2 §4.1 已判超边界——改动面大，影响管线 auto_list 自动上架行为 |
| 补齐 dict 路径 `unapproved_copy` / `thin_copy` / `cjk_in_approved_copy` | B 类差异是**设计选择**（dict 无审批信号），F-2 不改语义 |
| 改动 Listing Approved gate 独立保护 | 已 VERIFIED 独立执行 `listing_publish.py:414`，`force` 不可绕过，无需改 |
| 改动 AgentApproval / ListingJob 状态机 | 严格保护，F-2 不涉及 |
| 改动 0076 migration | 未提交用户修改，严格保护 |
| E-22-C / P0-4 B/C/D / 139 | 保持 DEFERRED，F-2 不涉及 |
| P0-3 排期 | F-2 申请交付后，结合原始任务定义再作排期裁决（ChatGPT 要求） |
| F-2 合并 main / 生产部署 | 需 ChatGPT 另行授权 |

---

## 13. 未验证依赖和风险

| 未验证项 | 说明 | 处理 |
|---|---|---|
| legacy single / batch 实际输入 | 传入 `product.model_dump()` 可能含/不含 `candidate_status`，未分别验证 | 实施前分别验证（ChatGPT 要求） |
| pipeline 现有测试基线 | 未跑 pipeline 全量回归（本轮只读） | 实施前跑基线 |
| Listing Data 真实来源字段生成情况 | NOT VERIFIED（P0-2.5C W2 遗留） | 保留原限制，F-2 不涉及 |
| AgentApproval 自动创建路径 | NOT VERIFIED（P0-2.5C W3 遗留） | 保留原限制，F-2 不涉及 |

---

## 14. 最终要求

- 完成后提交 Owner 终审。
- 不得自行宣布 F-2 获得授权。
- F-2 实施必须等待 Owner 单独明确批准。
- 范围准备完成，交 ChatGPT 审查并决定是否授权 F-2 实施。
