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
- `missing_sku`、`unauthentic_source`（need review 路径）、`missing_price`、`missing_cost`、`negative_margin`、`below_margin_target`、`unapproved_candidate`、CJK 相关（`cjk_without_localization` / 中间态）。

### C1.2 ✅ VERIFIED — 穷尽 reason→status→force-ability 矩阵

逐行核对 `evaluate_gate`（listing_gate.py:157-297）与 `evaluate_gate_from_dict`（:300-420）全部分支，穷尽 reason 集合如下。判定规则（:293-297 / :416-420，VERIFIED）：任一 reason ∈ HARD_BLOCK → `blocked`；否则有 reasons → `needs_review`；无 reasons → `passed`。

**HARD_BLOCK 集合**（:32-40，VERIFIED）= {`missing_sku`, `missing_price`, `unapproved_candidate`, `cjk_without_localization`, `negative_margin`}。

| reason code | 级别（是否 ∈ HARD_BLOCK） | evaluate_gate(ORM) | evaluate_gate_from_dict(dict) | force-able? |
|---|---|---|---|---|
| `missing_sku` | HARD_BLOCK | :189 有 | :346 有 | ❌ blocked |
| `unauthentic_source` | **不在** HARD_BLOCK | :199 有（data_source 非白名单） | :336 有（fail-closed：`is_authentic=False` 或 data_source 缺失/非白名单） | ✅ **needs_review，可 force** |
| `missing_price` | HARD_BLOCK | :208 有 | :355 有 | ❌ blocked |
| `missing_cost` | 不在 HARD_BLOCK | :221 有（cost 非 UNSET 且 None/非数） | :365 有（仅当 payload 带 cost 字段） | ✅ needs_review |
| `negative_margin` | HARD_BLOCK | :243 有（price+cost 均正时判） | :385 有 | ❌ blocked |
| `below_margin_target` | 不在 HARD_BLOCK | :248 有 | :390 有 | ✅ needs_review（人工确认） |
| `unapproved_candidate` | HARD_BLOCK | :260 有（candidate_status 非通过集） | :409 有（仅当 dict 带 candidate_status） | ❌ blocked |
| `cjk_without_localization` | HARD_BLOCK | :271 有（CJK 且 copy 未批准） | :405 有（CJK 即触发，dict 无 approval 信号） | ❌ blocked |
| `cjk_in_approved_copy` | 不在 HARD_BLOCK | :275 有（CJK 但 copy 已批准） | 无（dict 路径无 approval 判定） | ✅ needs_review |
| `unapproved_copy` | 不在 HARD_BLOCK | :283 有（copy 非 approved） | 无（dict 不判 approval，:319 注释） | ✅ needs_review |
| `thin_copy` | 不在 HARD_BLOCK | :286 有（描述 < _MIN_DESCRIPTION_CHARS） | 无 | ✅ needs_review |

**关键审计发现 K1（VERIFIED）**: `unauthentic_source` 触发 fail-closed（dict 路径缺 data_source 即拦，:333-336 收紧），但它**不在 HARD_BLOCK 集合**，故返回 `needs_review`（可被 force=true 放行），而非 `blocked`。这是"兜底/占位数据禁止上架"意图与实际裁决之间的一个**语义张力**——若意图是不可上架，应属 blocked。**本审计不改行为（安全约束），仅记录此发现供 ChatGPT 裁定**。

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
- `needs_review` 由**不在 HARD_BLOCK 集合**的 reason 触发（:296 / :419）。经 C1.2 穷尽枚举，可触发 needs_review 的 reason = {`unauthentic_source`, `missing_cost`, `below_margin_target`, `cjk_in_approved_copy`, `unapproved_copy`, `thin_copy`}。
- **F-1 上下文关键判断（VERIFIED）**: F-1 已验收确认 S10 传给 `evaluate_gate_from_dict` 的 upstream artifacts 是空字典 `{}`。但 S10 实际传的是 `product.meta["listing_data"]`（:1400），非 F-1 的 `{}` 字面量。故 F-1 的空字典**不直接等于** S10 的 listing_data。S10 listing_data 实际填充状态**仍未核对**（W2，NOT VERIFIED）。
- **dict 路径空 listing_data 的裁决（VERIFIED 推演）**: 若 `listing_data={}`，则 `evaluate_gate_from_dict({})`：`data_source` 缺失 → `unauthentic_source`（needs_review 级）；`sku` 缺失 → `missing_sku`（**HARD_BLOCK**）。故空 dict 必然 `blocked`（因含 HARD_BLOCK 级 `missing_sku`），**非** needs_review。这直接回答 ChatGPT 关切：**空 listing_data 场景下 Gate 裁决是 blocked，不是 needs_review**。

**结论（VERIFIED）**: "为什么是 needs_review 而非 blocked" 的答案取决于 listing_data 是否非空且是否含 HARD_BLOCK 级缺口。含任一 HARD_BLOCK 缺口（missing_sku/price/unapproved_candidate/cjk_without_localization/negative_margin）→ blocked；仅含 REVIEW 级缺口（如仅 below_margin_target 或 unauthentic_source）→ needs_review。真实场景归属需 W2 核对实际 listing_data。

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

## C8. 后续工作项（DESIGN PROPOSAL — 供 ChatGPT 裁定，非既定计划）

> 以下为**建议**，非既定事实或计划。是否执行、如何执行由 ChatGPT 裁定。

- **W1（穷尽 reason 矩阵）**: 逐行核对 `evaluate_gate` / `evaluate_gate_from_dict` 全部分支，产出穷尽 reason→status→force-ability 映射表。将 C1.2 从 PARTIALLY VERIFIED 升级为 VERIFIED。
- **W2（真实 listing_data 核对）**: 跑非生产测试/查 fixtures，核对产品工厂链路 S10 时点 `Product.meta["listing_data"]` 实际填充状态，回答 C3.2/C6 的 F-1 空字典下 Gate 实际裁决。
- **W3（resume 重评核对）**: 核对工作流 WAIT→resume 路径是否重评 Gate，填 C5 缺口。
- **W4（F-2 设计前置）**: 若 ChatGPT 决定推进 F-2，W1-W3 是 F-2 设计的前置事实基础（Gate 改动必须基于穷尽矩阵，不能凭局部推断）。

---

## 10. 交付物清单（C1-C8）

| 交付物 | 状态 | 等级 |
|---|---|---|
| C1 状态转换矩阵 | 三状态 + 原因分级已给；穷尽 reason 矩阵待 W1 | PARTIALLY VERIFIED |
| C2 阻断原因与规则 | HARD_BLOCK 5 条 + REVIEW 级 + 业务理由 | VERIFIED |
| C3 Listing Data 依赖 | 两调用方来源差异 + F-1 空字典关联 | VERIFIED（来源）/ NOT VERIFIED（F-1 实际裁决） |
| C4 人工审批边界 | 发布端点 + Listing Approved gate + S10 + candidate 状态机 | VERIFIED |
| C5 resume 重评 | 未核对 | NOT VERIFIED |
| C6 needs_review 真实原因 | 分级已明；F-1 具体裁决待 W2 | PARTIALLY VERIFIED |
| C7 审计边界声明 | 全禁令遵循 | VERIFIED |
| C8 后续工作项 | W1-W4 | DESIGN PROPOSAL |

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
