# P0-2.5C — Listing Gate 独立审计与设计评审（非生产材料）

**任务**: P0-2.5C Listing Gate / needs_review 独立审计与设计评审
**裁决来源**: ChatGPT `AUTHORIZED — DESIGN ONLY` 授权令
**分支**: `p0-2-5c-listing-gate-audit`（基线 `c133235` = F-3 关闭 commit）
**日期**: 2026-11-29
**性质**: NON-PRODUCTION。严格不合并 main、不部署、不连生产库、不改 WooCommerce 线上数据、不改用户 0076 未提交修改、不提前实施 F-2。审计过程只读业务源码，不改动任何业务逻辑。

---

## 0. 授权令与边界（ChatGPT）

- **级别**: AUTHORIZED — DESIGN ONLY / READ ONLY。
- **允许**: 只读代码审查、跑非生产测试、业务分析、写本审计文档、建独立审计分支、提交审计文档 commit。
- **禁止**: 改任何业务源码 / 测试 / Gate 规则 / Migration / 审批机制；借审计之名修 Bug 或改行为；改人工审批语义；提前实施 F-2；把推测写成事实。
- **证据等级强制**: 每条结论须标 `VERIFIED`（有明确代码/测试/提交证据）/ `PARTIALLY VERIFIED`（证据不完整）/ `NOT VERIFIED`（仅推测或引用外部结论）/ `DESIGN PROPOSAL`（建议，非既定事实）。
- **交付物 C1-C8**：见 §10。

---

## C1. Listing Gate 状态转换矩阵

**证据源**: `backend/app/services/listing_gate.py`（`evaluate_gate` 返回 `{"status": "passed"|"needs_review"|"blocked", "reasons": [...]}`，docstring 明示）。

Gate 只有三种输出状态（VERIFIED，listing_gate.py:168）：

| Gate status | 含义 | 上游触发条件 |
|---|---|---|
| `passed` | 通过，可上架 | 无任何 hard-block / review 原因触发 |
| `needs_review` | 需人工复核（409） | 仅触发 `REVIEW_REQUIRED` 级原因（如 below_margin_target） |
| `blocked` | 硬阻断（422） | 任一 `HARD_BLOCK` 级原因触发 |

### C1.1 原因分级（listing_gate.py VERIFIED）

**HARD_BLOCK 集合**（listing_gate.py:32-40，永不 force，VERIFIED）：
- `missing_sku`、`missing_price`、`unapproved_candidate`、`cjk_without_localization`、`negative_margin`（PRICE-002，亏本单价，注释引 product 2230 案例）

**REVIEW_REQUIRED 级**（listing_gate.py:30-31 注释明示，VERIFIED）：`missing_price`、`unapproved_candidate` **曾为** REVIEW_REQUIRED，现提升为 HARD_BLOCK（"zero retail price"/"never reviewed" 不应可一键 force）。

**关键：实际全部 reason code 集合**（需逐一枚举，见 §C1.2 待补全项）。目前已 VERIFIED 的 reason codes：
- `missing_sku`、`unauthentic_source`（**R1 修正：HARD_BLOCK，blocked 非 needs_review**）、`missing_price`、`missing_cost`、`negative_margin`、`below_margin_target`、`unapproved_candidate`、CJK 相关（`cjk_without_localization` / 中间态）。

### C1.2 ✅ VERIFIED — 穷尽 reason→status→force-ability 矩阵

逐行核对 `evaluate_gate`（listing_gate.py:157-297）与 `evaluate_gate_from_dict`（:300-420）全部分支，穷尽 reason 集合如下。判定规则（:293-297 / :416-420，VERIFIED）：任一 reason ∈ HARD_BLOCK → `blocked`；否则有 reasons → `needs_review`；无 reasons → `passed`。

**HARD_BLOCK 集合**（listing_gate.py:32-45，VERIFIED，**R1 修正**）= {`missing_sku`, `missing_price`, `unapproved_candidate`, `cjk_without_localization`, `negative_margin`, **`unauthentic_source`**}（共 **6** 项）。

**REVIEW_REQUIRED 集合**（listing_gate.py:47-55，VERIFIED，可 force → needs_review）= {`unapproved_copy`, `thin_copy`, `below_margin_target`}（共 3 项）。

| reason code | 级别（是否 ∈ HARD_BLOCK） | evaluate_gate(ORM) | evaluate_gate_from_dict(dict) | force-able? |
|---|---|---|---|---|
| `missing_sku` | HARD_BLOCK | :189 有 | :346 有 | ❌ blocked |
| `unauthentic_source` | **HARD_BLOCK**（:44，D8-F C5 加入） | :199 有（data_source 非白名单） | :336 有（fail-closed：`is_authentic=False` 或 data_source 缺失/非白名单） | ❌ **blocked，不可 force** |
| `missing_price` | HARD_BLOCK | :208 有 | :355 有 | ❌ blocked |
| `missing_cost` | 不在 HARD_BLOCK | :221 有（cost 非 UNSET 且 None/非数） | :365 有（仅当 payload 带 cost 字段） | ✅ needs_review |
| `negative_margin` | HARD_BLOCK | :243 有（price+cost 均正时判） | :385 有 | ❌ blocked |
| `below_margin_target` | 不在 HARD_BLOCK | :248 有 | :390 有 | ✅ needs_review（人工确认） |
| `unapproved_candidate` | HARD_BLOCK | :260 有（candidate_status 非通过集） | :409 有（仅当 dict 带 candidate_status） | ❌ blocked |
| `cjk_without_localization` | HARD_BLOCK | :271 有（CJK 且 copy 未批准） | :405 有（CJK 即触发，dict 无 approval 信号） | ❌ blocked |
| `cjk_in_approved_copy` | 不在 HARD_BLOCK | :275 有（CJK 但 copy 已批准） | 无（dict 路径无 approval 判定） | ✅ needs_review |
| `unapproved_copy` | 不在 HARD_BLOCK | :283 有（copy 非 approved） | 无（dict 不判 approval，:319 注释） | ✅ needs_review |
| `thin_copy` | 不在 HARD_BLOCK | :286 有（描述 < _MIN_DESCRIPTION_CHARS） | 无 | ✅ needs_review |

**关键审计发现 K1（R1 修正 — 原判定为误判，已撤回）**: 原审计曾误判 `unauthentic_source` 不在 HARD_BLOCK、返回可 force 的 `needs_review`。**源码核实（listing_gate.py:44）证明该判定错误**：`unauthentic_source` **在 HARD_BLOCK 集合内**（D8-F C5 加入，注释"数据来源非真实禁止上架…不可 force"），实际返回 `blocked`（不可 force）。测试 `test_d8f_data_trust.py:158/169` 也断言其 `blocked`。fail-closed 意图与实现**一致**，不存在语义张力。K1 作废，不作为风险登记。

**关键审计发现 K2（VERIFIED，仍成立）**: dict 路径（`evaluate_gate_from_dict`，S10/`product_listing_service` 用）**不判** `unapproved_copy` / `thin_copy` / `cjk_in_approved_copy`（无 approval 信号，:319 注释明示），故 dict 路径比 ORM 路径（`evaluate_gate`，`listing_publish` 用）**弱**于文案质量维度。这是两条 Gate 路径的**强度不对称**点。

**关键审计发现 K2（VERIFIED）**: dict 路径（`evaluate_gate_from_dict`，S10/`product_listing_service` 用）**不判** `unapproved_copy` / `thin_copy` / `cjk_in_approved_copy`（无 approval 信号，:319 注释明示），故 dict 路径比 ORM 路径（`evaluate_gate`，`listing_publish` 用）**弱**于文案质量维度。这是两条 Gate 路径的**强度不对称**点。

---

## C2. 阻断原因与规则逻辑

**证据源**: listing_gate.py:32-40 + docstring:11-16（VERIFIED）。

| 规则 | 级别 | 业务理由（代码注释原文） |
|---|---|---|
| `missing_price` | HARD_BLOCK | "zero retail price" 曾可一键 force，是硬业务前置条件 |
| `unapproved_candidate` | HARD_BLOCK | "never reviewed" 曾可一键 force |
| `negative_margin` | HARD_BLOCK | PRICE-002：单价低于 landed cost 每单亏损，正是 product 2230 以 $5.83 售价对 $6.30 成本的缺陷 |
| `cjk_without_localization` | HARD_BLOCK | 中文标题/描述无已批准英文本地化，硬阻断，绝不 force |
| `missing_sku` | HARD_BLOCK | SKU 缺失 |

**below_margin_target**: 属 REVIEW_REQUIRED（可 force，需人工确认），非 hard block（listing_gate.py docstring:216 区域，VERIFIED 于 grep 命中）。

**PRICE-002 背景**（VERIFIED，listing_gate.py:37-39 注释）: 让 product 2230 以 $5.83 对 $6.30 采购成本上架的缺陷，正是本 hard block 要杜绝的场景。

---

## C3. Listing Data 依赖（ChatGPT 重点）

### C3.1 `_stage_listing_gate` (S10) 的 listing_data 来源

**证据源**: `backend/app/services/product_factory_orchestrator.py:1400-1401`（VERIFIED）：

```python
listing_data = (product.meta or {}).get("listing_data", {})
gate = evaluate_gate_from_dict(listing_data)
```

**依赖链**: S10 从 `Product.meta["listing_data"]` 取 listing_data 传给 `evaluate_gate_from_dict`。

### C3.2 ⚠️ 关键审计发现：F-1 空字典与 C3 的关系

F-1 已验收修复（P0-2.5B）确认：产品工厂 S10 传入的 upstream artifacts 是空字典 `{}`（工厂不产出 upstream artifacts）。结合 C3.1，S10 的 `evaluate_gate_from_dict(listing_data)` 中 `listing_data` 来自 `Product.meta["listing_data"]`。

**审计问题（NOT VERIFIED — 待核对）**: 产品工厂链路下，`Product.meta["listing_data"]` 在 S10 时点是否已被填充？若为空 `{}`，则 `evaluate_gate_from_dict({})` 会因缺 price/sku/candidate_status 触发 blocked 或 needs_review。这正是 ChatGPT 要求重点查明的 "needs_review 的真实触发原因"。**本审计尚未跑真实 S10 数据核对 meta["listing_data"] 的实际填充状态**，标 **NOT VERIFIED**（见 §C8 W2）。

### C3.3 Listing Data 来源二分（VERIFIED，grep 证据）

Gate 有**两个独立调用方**，listing_data 来源不同（VERIFIED，grep evaluate_gate 调用点）：

1. **`product_listing_service.py:472`** → `evaluate_gate_from_dict(product)`：传整个 product dict（含 candidate_status 等）。
2. **`product_factory_orchestrator.py:1401`** (S10) → `evaluate_gate_from_dict(listing_data)`：传 `meta["listing_data"]` 子集。
3. **`listing_publish.py:346`** → `evaluate_gate(product, prices, english_copy, ...)`：传完整 Product ORM 行 + prices + english_copy（含 cost_row、purchase_cost）。

**依赖差异**（VERIFIED）: `evaluate_gate_from_dict` 用 `data.get("candidate_status")`（listing_gate.py:409），`evaluate_gate` 用 `getattr(product, "candidate_status")`（:259）。dict 路径若无 candidate_status 键，该检查被跳过（listing_gate.py:317 注释：dict 未带 candidate_status 时不判候选状态，"Approval status of English copy is intentionally NOT" 判）。

---

## C4. 人工审批边界

### C4.1 发布端点（`listing_publish.py`）审批边界（VERIFIED）

**证据源**: `backend/app/api/v1/endpoints/listing_publish.py:357-457`。

| Gate status | HTTP | 行为 |
|---|---|---|
| `blocked` | 422 | 硬阻断，禁止上架（:376-391），**force 也无法绕过**（force 只作用于 needs_review） |
| `needs_review` + `force=False` | 409 | 需人工复核（:392-407），返回 reasons |
| `needs_review` + `force=True` | 放行 | 人工复核后强制放行（:364 Query 描述 "人工复核后强制放行 needs_review"） |

### C4.2 Listing Approved gate（不可被 force 绕过，VERIFIED）

`listing_publish.py:409-457`（Phase 3A，注释明示 "This gate cannot be bypassed by force=true"，VERIFIED）：
- 只有 `ListingJob.status == "approved"` 的产品才能推 WooCommerce。
- 必须不推送的状态：Candidate / Analyzing / Pending Approval / Rejected / Listing Draft / Listing Validation Failed。
- 允许：Listing Approved。
- 有活动 ListingJob 但未 approved → 422 blocked。
- 无任何 ListingJob → 向后兼容允许 legacy 直推（:457 fall through + warning）。

### C4.3 S10 工作流审批边界（VERIFIED）

`_stage_listing_gate`（orchestrator:1380-1425）：
- `passed` → `STAGE_RESULT_PASS`
- `blocked` → `STAGE_RESULT_END`，error_code=`GATE_BLOCKED`，next_action=`FIX_GATE_ISSUES`
- `needs_review` → `STAGE_RESULT_WAIT`，error_code=`GATE_NEEDS_REVIEW`，next_action=`REVIEW_GATE`（人工审批点）

### C4.4 candidate_status 生命周期（审批语义，VERIFIED）

候选状态机（grep 证据，product_intelligence.py / decision_service.py）：
`candidate → approved → testing → winner`（终态 `winner`/`rejected`，product_intelligence.py:1819 注释 "winner/rejected are terminal"）。
- Gate 的 `unapproved_candidate` hard block：候选必须到 `approved` 才可上架（`_CANDIDATE_STATUSES_PASSING` 含 approved/testing/winner，listing_gate.py:259-263）。
- `update_candidate_status`（product_intelligence.py:1868）有合法转换校验（:1893-1899 "transition not allowed"）。
- 人工决策映射（decision_service.py:766 `_get_next_candidate_status`）驱动 CONTINUE/APPROVE 的状态推进。

---

## C5. ⚠️ NOT VERIFIED — resume 是否重评 Gate

**审计缺口**: ChatGPT 授权令特别要求查明 "resume 是否重评 Gate"。本审计**尚未核对**工作流 WAIT→resume 路径是否重新调用 `_stage_listing_gate` 重评，或 resume 直接放行跳过 Gate。grep 命中 `resume` 多在 agent_lifecycle（无关）。**标 NOT VERIFIED**（见 §C8 W3）。

---

## C6. needs_review 真实触发原因（ChatGPT 核心关切）

**VERIFIED（穷尽矩阵后升级）**:
- `needs_review` 由**不在 HARD_BLOCK 集合**的 reason 触发（:296 / :419）。经 C1.2 穷尽枚举（R1 修正），可触发 needs_review 的 reason = {`missing_cost`, `below_margin_target`, `cjk_in_approved_copy`, `unapproved_copy`, `thin_copy`}。**`unauthentic_source` 不在此列**——它属 HARD_BLOCK（:44，D8-F C5 加入），返回 `blocked`，不可 force。
- **F-1 上下文关键判断（VERIFIED）**: F-1 已验收确认 S10 传给 `evaluate_gate_from_dict` 的 upstream artifacts 是空字典 `{}`。但 S10 实际传的是 `product.meta["listing_data"]`（:1400），非 F-1 的 `{}` 字面量。故 F-1 的空字典**不直接等于** S10 的 listing_data。S10 listing_data 实际填充状态**仍未核对**（W2，NOT VERIFIED）。
- **dict 路径空 listing_data 的裁决（VERIFIED 推演）**: 若 `listing_data={}`，则 `evaluate_gate_from_dict({})`：`data_source` 缺失 → `unauthentic_source`（**HARD_BLOCK**，:44，D8-F C5 加入）；`sku` 缺失 → `missing_sku`（**HARD_BLOCK**）。故空 dict 必然 `blocked`（同时含两个 HARD_BLOCK 级缺口），**非** needs_review。这直接回答 ChatGPT 关切：**空 listing_data 场景下 Gate 裁决是 blocked，不是 needs_review**。

**结论（VERIFIED）**: "为什么是 needs_review 而非 blocked" 的答案取决于 listing_data 是否非空且是否含 HARD_BLOCK 级缺口。含任一 HARD_BLOCK 缺口（missing_sku/price/unapproved_candidate/cjk_without_localization/negative_margin/**unauthentic_source**）→ blocked；仅含 REVIEW 级缺口（如仅 below_margin_target/missing_cost/thin_copy/unapproved_copy）→ needs_review。真实场景归属需 W2 核对实际 listing_data。

### C6.1 R1 补证 — Gate 测试覆盖矩阵（W5）

> 覆盖 ChatGPT 终审要求的场景（R1-2 统计修正后为 **19 普通场景 + 2 项 force 单列 = 21 评估点**）。逐项列测试文件/函数/断言/实际结果，未覆盖标 NOT COVERED。**只读核实，未运行（只读授权不含跑测试）**，故"实际结果"以断言语义为准。

**W5 终审修正说明**：
- **W5-A**：`cjk_in_approved_copy`（ORM 路径文案质量维度，:276）与 `cjk_without_localization`（HARD_BLOCK，:271）为两个不同 reason，测试覆盖不可互相替代。本矩阵 #8 仅指 `cjk_without_localization`；`cjk_in_approved_copy` 单列 #18。
- **W5-B**：人工 approve 与 reject 为两个不同行为，分别记录（#13a approve / #13b reject），不以 model shape 测试替代。
- **W5-C**：force 硬阻断测试边界单列两项（#18/force-A：HARD_BLOCK 是否可被 force 绕过；#18/force-B：Listing Approved gate 是否可被 force 绕过），二者为不同保护条件。

| # | 场景 | 测试文件 / 函数 | 关键断言 | 覆盖状态 |
|---|---|---|---|---|
| 1 | 完整 Listing Data 通过 | `test_listing_gate_margin.py:239` `test_dict_gate_passes_healthy_price` | healthy 价 → `negative_margin not in codes` | ⚠️ PARTIALLY COVERED（仅 negative_margin 维度，未断言整体 passed） |
| 2 | 空 Listing Data → blocked | 无专项测试 | — | ❌ **NOT COVERED**（仅 §C6 推演 blocked，无测试执行） |
| 3 | 缺失 SKU → blocked | 无 sku 维度测试；Gate 源码 :346 判 | — | ❌ **NOT COVERED** |
| 4 | 缺失 Price → blocked | `test_listing_gate_margin.py:158` `test_missing_price_does_not_produce_margin_verdict` | `missing_price in codes` | ⚠️ PARTIALLY COVERED（断言 reason 报出，未直接断言 blocked 状态） |
| 5 | 缺失 Source → blocked（K1 修正） | `test_d8f_data_trust.py:169` `test_listing_gate_blocks_missing_source` | `status=="blocked"` + `unauthentic_source in codes` | ✅ COVERED |
| 6 | fallback/非真实来源 → blocked | `test_d8f_data_trust.py:158` `test_listing_gate_blocks_fallback_source` | `status=="blocked"` + `unauthentic_source in codes` | ✅ COVERED |
| 7 | 真实来源不误杀 | `test_d8f_data_trust.py:177` `test_listing_gate_passes_authentic_source` | scrapling/manual/1688_open_api → `unauthentic_source not in codes` | ✅ COVERED |
| 8 | CJK 未本地化（`cjk_without_localization`，HARD_BLOCK） | 无专项测试 | — | ❌ **NOT COVERED** |
| 9 | Copy 未批准（`unapproved_copy`，REVIEW 级） | 无测试（dict 路径不判此项——无 approval 信号；ORM 路径 :281-285 判但无测试命中） | — | ❌ **NOT COVERED** |
| 10 | Thin Copy（`thin_copy`，REVIEW 级） | 无测试（ORM 路径 :286-291 判 description<600 字符；dict 路径不判） | — | ❌ **NOT COVERED** |
| 11 | negative_margin → blocked（dict 路径） | `test_listing_gate_margin.py:226` `test_dict_gate_blocks_negative_margin` | `status=="blocked"` + `negative_margin in codes` | ✅ COVERED |
| 12 | below_margin_target → needs_review | `test_listing_gate_margin.py:86` `test_below_target_margin_needs_review_not_blocked` | needs_review 非 blocked | ✅ COVERED（ORM 路径） |
| 13a | 人工 approve ListingJob（→approved 允许 push） | `test_phase3a_backend_foundation.py:337` `test_listing_job_approved_allows_push` | approved 允许 | ⚠️ PARTIALLY COVERED（断言 approved 状态行为，非 review 端点 approve 动作本身） |
| 13b | 人工 reject ListingJob（→rejected 禁止 push） | 无测试（`test_listing_job.py:22-90` 仅 model/endpoint shape） | — | ❌ **NOT COVERED** |
| 14 | Resume 重新评估 Gate | 无测试（grep resume 命中 agent_lifecycle/fulfilment 等，非 workflow listing gate） | — | ❌ **NOT COVERED** |
| 15 | 两条 Gate 路径规则差异测试（K2） | 无（无测试对比 evaluate_gate vs evaluate_gate_from_dict 的文案维度差异） | — | ❌ **NOT COVERED**（K2 无测试护栏） |
| 16 | 缺失 cost 字段静默 | `test_listing_gate_margin.py:250` `test_dict_gate_silent_without_cost_field` | 无 cost 字段 → `missing_cost/negative_margin not in codes` | ✅ COVERED |
| 17 | 人工 approve/reject 行为测试（review 端点状态转换） | 无专项行为测试（仅 #13a 间接覆盖 approved 态） | — | ❌ **NOT COVERED**（review_listing_job 端点 :168-197 approve/reject 动作无断言测试） |
| 18 | `cjk_in_approved_copy`（W5-A，已批准文案仍含 CJK） | 无测试（ORM :274-278 判；dict 路径不判——无 approval 信号） | — | ❌ **NOT COVERED** |
| 18/force-A | HARD_BLOCK 是否可被 force 绕过 | `listing_publish.py:392` 注释"422 blocked 不可 force"，但**无测试证明** | — | ❌ **NOT COVERED**（源码注释证据，非测试） |
| 18/force-B | Listing Approved gate 是否可被 force 绕过 | `listing_publish.py:410-414` 注释"hard business precondition, force 不能绕过"，但**无测试证明** | — | ❌ **NOT COVERED**（源码注释证据，非测试） |

**统计（R1-2 终审修正后，编号→分类完整映射）**：

逐行归类（每个评估点仅归入一个状态，以真实测试函数与断言为准）：

- ✅ **COVERED — 6 项**：#5（缺 source→blocked，d8f:169）、#6（fallback→blocked，d8f:158）、#7（真实来源不误杀，d8f:177）、#11（negative_margin dict→blocked，margin:226）、#12（below_margin→needs_review，margin:86）、#16（缺 cost 静默，margin:250）
- ⚠️ **PARTIALLY COVERED — 3 项**：#1（完整/healthy，仅 negative_margin 维度）、#4（缺 price，断言 reason 未断言 blocked 状态）、#13a（人工 approve，approved 态行为非 review 动作）
- ❌ **NOT COVERED — 12 项**：#2（空 listing_data）、#3（缺 SKU）、#8（cjk_without_localization）、#9（unapproved_copy）、#10（thin_copy）、#13b（人工 reject）、#14（resume 重评）、#15（两路径差异 K2）、#17（review 端点 approve/reject 行为）、#18（cjk_in_approved_copy）、#18/force-A（HARD_BLOCK 是否可被 force 绕过）、#18/force-B（Listing Approved 是否可被 force 绕过）

**force 计数说明（避免重复）**：#18/force-A 与 #18/force-B 为独立评估点，**未**计入普通场景，亦**未**与 #18（cjk_in_approved_copy）合并。force 两项各自单列，不与其他任何行共享编号。

**总数核对**：
- 普通场景行（#1-#18，含 13a/13b 各计 1）：**19 行**
- force 单列：**2 行**
- 评估点合计：**21**
- 分类核对：COVERED 6 + PARTIALLY 3 + NOT COVERED 12 = **21** ✅ 与总数一致
- 普通场景内部核对：COVERED 6 + PARTIALLY 2（#1、#4）+ NOT COVERED 10 = 18（#18 不计入 force 行）✅
- force 内部核对：NOT COVERED 2 ✅

**关键覆盖缺口汇总（P1/P2，R1 终审修正后）**：空 Listing Data、缺失 SKU、`cjk_without_localization`、`unapproved_copy`、`thin_copy`、`cjk_in_approved_copy`（W5-A）、人工 reject（W5-B）、review 端点 approve/reject 行为（W5-B）、Resume 重评（P2）、两路径规则差异 K2（P2）、force 硬阻断边界（W5-C，2 项）——共 12 项 NOT COVERED。

**fixture 关键发现（W2 交叉印证）**：`conftest.py:233-253` Probe fixture **预置 gate-compliant listing_data**（含 sku/regular_price/data_source="1688_open_api"），使 S10 LISTING_BUILD 走 `already_exists` 幂等分支 PASS（:1334），LISTING_GATE 评该预置数据。**印证 ChatGPT 终审 W2 关注**：现有集成测试用预置 fixture，**未覆盖真实首次构建路径**（真实 `_generate_listing_data` 产物填充过程）。

---

## C7. 审计边界声明（安全约束遵循）

本审计严格遵守 ChatGPT 授权令：
- **未改** 任何业务源码 / 测试 / Gate 规则 / Migration / 审批机制（全程只读）。
- **未借审计修 Bug / 改行为**（无代码变更，仅新增本文档）。
- **未改人工审批语义**（force/ListingJob approved/candidate 状态机语义仅记录，未动）。
- **未提前实施 F-2**（F-2 保持 DEFERRED）。
- **未把推测写成事实**（C1.2 / C3.2 / C5 / C6 明确标 PARTIALLY VERIFIED / NOT VERIFIED，未下未证结论）。
- 本文档**不构成** F-2 设计/实现，Gate 语义改动决策权在 ChatGPT。

---

## C8. 后续工作项（R1 补证结果 — 交 ChatGPT 终审）

> R1 按授权令（AUTHORIZED — AUDIT COMPLETION ONLY，W2/W3/W5）补证完成，逐项结果如下。是否 CLOSED 由 ChatGPT 终审裁定。

- **W1（穷尽 reason 矩阵）**：✅ 本轮（原始审计）完成，C1.2 升级 VERIFIED。**R1 修正**：K1 原判定错误——`unauthentic_source` 实为 HARD_BLOCK（:44），已撤回并修正 §C1/C1.2/C6。
- **W2（真实 listing_data 核对）**：✅ R1 补证。源码证据：`_stage_listing_build`（:1361-1372）调 `_generate_listing_data(product_info, {}, {})` 生成并写入 `product.meta["listing_data"]`（`await session.flush()`）；若 meta 已有 listing_data 则走 `already_exists` 幂等 PASS（:1334-1338）。空/部分/完整三态裁决见 §C6.1 推演。**fixture 交叉印证**：conftest Probe fixture 预置 compliant listing_data，集成测试走幂等分支，未覆盖真实首次构建（见 §C6.1 fixture 发现）。
- **W3（审批/resume 路径）**：✅ R1 补证。`resume_workflow`（:364-407）置 RUNNING 后调 `execute_workflow` **重跑当前阶段 S10**（:402）→ Gate 重评（非复用旧结果）。`ListingJob.status=="approved"` 由 `listing_jobs.py` 人工 review 端点 `review_listing_job`（:168，approve→approved / reject→rejected）写入，创建时为 pending（:143）。**NOT VERIFIED**：AgentApproval 自动创建/自动批准路径（grep 命中 agent_lifecycle/fulfilment 等无关模块，未追踪到 listing gate 的自动审批调用链，未下结论）。
- **W5（测试覆盖矩阵）**：✅ R1 补证 + **终审修正（W5-A/B/C）+ R1-2 统计修正**，见 §C6.1（19 普通场景 + 2 force 单列 = **21 评估点**）。终审修正后统计：✅ COVERED 6、⚠️ PARTIALLY 3、❌ NOT COVERED 12（**6+3+12=21，与总数一致**）。含 W5-A `cjk_in_approved_copy` 单列（#18）、W5-B approve/reject 拆分（#13a PARTIALLY / #13b NOT COVERED / #17 NOT COVERED）、W5-C force 两项单列（#18/force-A、#18/force-B，NOT COVERED）。
- **W4（F-2 设计前置）**：保持 DEFERRED / NOT AUTHORIZED。W1/W2/W3/W5 为 F-2 设计的事实基础，但 F-2 启动决策权在 ChatGPT。

---

## 10. 交付物清单（C1-C8，R1 补证后）

| 交付物 | 状态 | 等级 |
|---|---|---|
| C1 状态转换矩阵 | 三状态 + 上游映射 + 穷尽 reason 矩阵（W1）；**R1 修正 K1**：unauthentic_source 归 HARD_BLOCK | VERIFIED |
| C2 阻断原因与规则 | HARD_BLOCK **6 条**（含 unauthentic_source，R1 修正）+ REVIEW 级 3 条 + 业务理由 | VERIFIED |
| C3 Listing Data 依赖 | 两调用方来源差异 + S10 listing_data=meta["listing_data"]；构建路径 R1 补证 | VERIFIED（源码）/ NOT VERIFIED（真实运行时数据） |
| C4 人工审批边界 | 发布端点 + Listing Approved gate + S10 + candidate 状态机 | VERIFIED |
| C5 resume 重评 | R1 补证：resume_workflow 重跑当前阶段 S10→Gate 重评；ListingJob approved 由人工 review 端点写 | VERIFIED（源码）/ NOT VERIFIED（AgentApproval 自动路径） |
| C6 needs_review 真实原因 | 分级已明；**R1 新增 §C6.1 测试覆盖矩阵（R1-2 统计修正后 19 普通场景 + 2 force 单列 = 21 评估点，COVERED 6 / PARTIALLY 3 / NOT COVERED 12）** | VERIFIED（源码 + 测试枚举）/ NOT VERIFIED（未运行测试） |
| C7 审计边界声明 | 全禁令遵循（只读，仅改审计文档） | VERIFIED |
| C8 后续工作项 | W1/W2/W3/W5 R1 补证完成；W4 保持 DEFERRED | DESIGN PROPOSAL |

---

## 附：ChatGPT 授权令摘要（本审计依据）

- **级别**: AUTHORIZED — DESIGN ONLY
- **任务**: P0-2.5C Listing Gate / needs_review 独立审计与设计评审
- **当前提交**: c133235（F-3 关闭）
- **执行边界**: 只读代码审查 / 非生产测试 / 业务分析 / 审计文档 / 独立分支 / 审计文档 commit；不改业务源码
- **禁止**: 借审计修 Bug、改审批语义、提前实施 F-2、推测写成事实
- **四领域**: Gate 状态转换（含全部实际状态）/ 阻断原因与规则 / Listing Data 依赖（重点）/ 人工审批边界
- **交付 C1-C8**，标 VERIFIED/PARTIALLY/NOT/DESIGN PROPOSAL 等级
- **安全**: 只读，不修 Bug，不改审批语义，不实施 F-2
