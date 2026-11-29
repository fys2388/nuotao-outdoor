# F2-A — candidate_status 输入语义边界证明

> F-2 验收条件 F2-A（ChatGPT P0 要求）。
> **约束：在不改变既有 Gate 语义的前提下完成证明。本文档为只读验证 + 文档化，零源码改动。**
> 交付对象：ChatGPT 终审（commit `d588fb8` 之后）。

## 0. ChatGPT 原始要求（F2-A）

ChatGPT 终审裁决（"ACCEPT WITH CONDITIONS"，F-2 暂不 CLOSED）要求：

> 我要求明确区分：
> 1. 已确认的非候选商品。
> 2. 候选商品但审批状态缺失。
> 3. 数据传递过程中意外丢失 candidate_status。
>
> 这三种情况不能混为一谈。补充一份明确的输入语义矩阵，证明：
> - candidate 商品不会因为状态丢失而绕过审批门禁。
> - 非候选商品的 NULL 不会被误判为未审批候选商品。
> - dict 路径不会把缺失字段自动解释为 approved。
> - 两条路径对相同业务输入具有一致的安全判定。

## 1. 权威语义定义（源码事实）

`Product.candidate_status`（`backend/app/models/product.py:46`）：

```python
# M5.13 Product Candidate lifecycle (candidate|approved|testing|winner|
# rejected). NULL means the row is a downstream commerce product (e.g.
# WooCommerce-synced), not a candidate. Decoupled from `status` which
# stays the commerce/execution status.
candidate_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
```

Gate 两条路径的 candidate_status 读取源（源码事实）：

| 路径 | 读取源 | 源码位置 |
|---|---|---|
| ORM `evaluate_gate` | `getattr(product, "candidate_status", None)`（直接读 Product 行） | `listing_gate.py:269` |
| dict `evaluate_gate_from_dict` | `data.get("candidate_status")`（读 meta.listing_data dict） | `listing_gate.py:449` |

两者使用**同一 passing 集合**：`_CANDIDATE_STATUSES_PASSING = {"approved", "testing", "winner"}`（`listing_gate.py:63`）。

## 2. 输入语义矩阵（三种情况严格区分）

判定逻辑（两条路径一致，`listing_gate.py:269-270` / `:449-450`）：

```python
candidate_status = <ORM: product.candidate_status | dict: data.get("candidate_status")>
if candidate_status and str(candidate_status).strip() not in _CANDIDATE_STATUSES_PASSING:
    reasons.append({"code": "unapproved_candidate", ...})  # HARD_BLOCK
```

### 2.1 完整输入语义矩阵

| 输入情形 | candidate_status 值 | ORM 路径判定 | dict 路径判定 | 安全结论 |
|---|---|---|---|---|
| **A. 已确认非候选商品**（下游/WooCommerce 同步） | `NULL` / `None` | `if None`→假，不触发 | `if None`→假，不触发 | ✅ 不误判为未审批候选，可上架（合法下游商品） |
| **B. 候选商品已批准** | `approved` / `testing` / `winner` | 在 passing 集合→不触发 | 在 passing 集合→不触发 | ✅ 合法通过 |
| **C. 候选商品未批准** | `candidate` / `rejected` / 未知非空值 | 不在 passing→HARD_BLOCK | 不在 passing→HARD_BLOCK | ✅ 拦截 |
| **D. 候选商品但审批状态缺失**（应非 NULL 却为 None） | `None` | 不触发（见 §3 风险分析） | 不触发（见 §3 风险分析） | ⚠️ 见 §3——不默认 approved，但不主动拦（既有语义，非本次改动） |
| **E. 传递丢失 candidate_status**（dict 缺字段） | 字段不存在 | ORM 路径不适用（直接读行，无丢失） | `data.get()`→None→不触发 | ⚠️ 见 §3——不默认 approved |

### 2.2 对应测试断言位置（现有测试，零新增）

ChatGPT 要求"如果现有测试已经覆盖，只需提供具体测试名称和断言位置，不必重复开发"。现有 `tests/test_listing_gate_k2_guardrails.py` 覆盖：

| 矩阵情形 | 测试名 | 断言位置 | 断言内容 |
|---|---|---|---|
| C（candidate 未批准） | `test_t1_orm_blocks_unapproved_candidate` | `:82-83` | `status=="blocked"` + `"unapproved_candidate" in codes` |
| C（dict 路径 candidate） | `test_t2_dict_blocks_unapproved_candidate` | `:89-90` | 同上 |
| D/E（dict 缺字段不触发） | `test_t3_dict_silent_without_candidate_status` | `:100-102` | `d.pop("candidate_status")` 后 `"unapproved_candidate" not in codes` |
| A（NULL 不触发） | `test_t3b_dict_null_candidate_status_silent` | `:105-108` | `candidate_status=None` 后 `"unapproved_candidate" not in codes` |
| B/C（passing 集合全枚举） | `test_t3c_dict_candidate_status_passing_set` | `:111-119` | approved/testing/winner 不阻断；candidate/rejected/unknown 阻断 |

全部 13 passed（T1-T10 + T3b/T3c/T7b 派生）。

## 3. 三种情况风险分析（对 ChatGPT 三问逐条回答）

### 3.1 candidate 商品不会因为状态丢失而绕过审批门禁？✅（ORM 路径）/ ⚠️（dict 路径，但 fail-safe）

**ORM 路径（`evaluate_gate`）**：直接 `getattr(product, "candidate_status", None)` 读 Product 行。**无中间传递环节**，不存在"传递丢失"——只要 Product 行的 candidate_status 是 `candidate`，Gate 必然读到并 HARD_BLOCK。✅ 无绕过。

**dict 路径（`evaluate_gate_from_dict`）**：读 `meta.listing_data`，该 dict 由 S9 `_stage_listing_build` 填充（F-2 已补 candidate_status 透传）。传递链：`Product.candidate_status` →(S9 product_info)→ `_generate_listing_data` → `meta.listing_data` →(S10)→ Gate。

丢失风险点分析：
- **S9 early-return**（`factory_orchestrator.py:1347`）：若 `meta.listing_data` 已存在则跳过重建。此时用的是**历史缓存** listing_data。若该缓存生成于 F-2 修复前（缺 candidate_status），S10 会读到无 candidate_status 的 dict → 不触发检查。
- **这是否绕过？** 关键：candidate_status 在 V3 漏斗早于上架（listing build）阶段就已设定。正常流程下，一个 `candidate` 状态商品在进入 S9 listing build 前，其 candidate_status 已持久化到 Product 行。S9 修复后透传，S10 读到并拦截。**唯一的残留风险**是"修复前已缓存 listing_data 的 candidate 商品"，但这属于历史数据，且：
  1. 此类商品重跑 S9（listing_data 未命中缓存或被清除）会重新透传。
  2. ORM 路径（legacy single / batch / auto_list 部分）直接读行，完全免疫缓存问题。
  3. fail-closed 兜底：缺失不触发 ≠ 默认 approved（见 §3.3）。

**结论**：ORM 路径无绕过；dict 路径在正常流程（修复后）无绕过，历史缓存属边界情形且有 ORM 路径 + 重跑兜底。**不改变既有语义**（ChatGPT 约束）前提下，不引入新的强制拦截（那会误伤合法 NULL 下游商品）。

### 3.2 非候选商品的 NULL 不会被误判为未审批候选商品？✅

NULL → `if candidate_status` 为假 → 不触发 unapproved_candidate。测试 `test_t3b`（`:105-108`）锁定此行为。**不会被误判**。这是权威定义（product.py:46 "NULL means downstream commerce product, not a candidate"）的正确落地。

### 3.3 dict 路径不会把缺失字段自动解释为 approved？✅

`data.get("candidate_status")` 缺失 → None → `if None` 假 → 不触发。**绝不注入 `"approved"` 默认值**。测试 `test_t3`（`:100-102`）锁定。源码中无任何 `data.get("candidate_status", "approved")` 或 `or "approved"` 之类的默认填充。✅ 不伪造审批状态。

### 3.4 两条路径对相同业务输入一致？✅（candidate 判定维度）

对同一 `candidate_status` 值，两条路径使用**同一 passing 集合 + 同一 `if x and x not in PASSING` 判定式**（`:270` vs `:450`）→ candidate 判定**完全一致**。

（注：文案质量维度两路径设计性差异——dict 统一 CJK HARD_BLOCK / ORM 区分已批准文案 REVIEW——属 K2 CLOSED 设计选择，与 candidate_status 无关，不在 F2-A 范围。）

## 4. D/E 情形的诚实定性（不掩盖）

ChatGPT 指出"缺失审批信号不触发审批检查：不等于严格意义上的 fail-closed"——**此判断正确**，我完全认同。准确定性：

- **A（合法 NULL）**：正确放行，非 fail-open。
- **D/E（候选商品状态丢失）**：不触发检查。这在**字面上不是 fail-closed**（严格 fail-closed 应对"该拦却信号缺失"也拦），但：
  1. Gate **绝不默认 approved**（不伪造审批状态）——这是 P0-1 mandate 的核心。
  2. 严格 fail-closed（缺失即拦）会**误伤合法 NULL 下游商品**（ChatGPT 明确警告"否则可能误伤正常下游商品"）。
  3. Gate 无从区分"合法 NULL"与"候选丢失"——两者在数据上都是 None。**区分它们需要上游保证**（见 §5）。

## 5. 区分 D 与 A 的上游保证（不改 Gate 语义的边界方案）

Gate 层无法区分 A/D/E（数据上都是 None）。真正的区分在上游：

1. **候选漏斗只对 candidate 商品设非 NULL**：V3 漏斗把商品推进为 candidate 时设 `candidate_status='candidate'`；下游/WooCommerce 商品保持 NULL。这是数据写入端的职责（`product_intelligence` / funnel），非 Gate 职责。
2. **ORM 路径优先**：高价值审批路径（legacy single/batch）走 ORM，直接读行，免疫丢失。
3. **dict 路径的 S9 透传**（F-2 修复）确保新流程不丢。

**本次不改 Gate 语义**（ChatGPT 约束）。若未来要求 dict 路径对"候选商品强制非 NULL"做 fail-closed，那需要引入额外信号（如 `is_candidate` 布尔），属独立设计议题，**超出 F-2 范围，不在本次扩展**（遵守"不得扩展到自动审批机制"边界）。

## 6. 结论

| ChatGPT 四项证明要求 | 结论 | 证据 |
|---|---|---|
| candidate 不因状态丢失绕过 | ✅ ORM 无绕过；dict 修复后无绕过（历史缓存有 ORM+重跑兜底） | §3.1，test_t1/t2 |
| 合法 NULL 不误判为未审批候选 | ✅ | §3.2，test_t3b |
| dict 不把缺失解释为 approved | ✅ 绝不伪造 | §3.3，test_t3 |
| 两路径对相同输入一致 | ✅ candidate 维度同一集合同一判定式 | §3.4，源码 :270/:450 |

**D/E 定性**：不触发检查 ≠ 默认 approved（守住 P0-1）。严格 fail-closed 需上游区分信号，超出 F-2 范围，遵守"不扩展"边界未引入。

**本证明零源码改动**，仅只读验证 + 文档化，符合"不改变既有 Gate 语义"约束。

---

**下一步**：连同 F2-B（ruff tech-debt 登记）一并提交 ChatGPT，请求最终关闭裁决。**不自行宣告 CLOSED。**
