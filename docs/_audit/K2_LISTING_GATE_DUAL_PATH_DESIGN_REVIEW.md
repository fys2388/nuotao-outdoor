# K2 — Listing Gate Dual-Path Consistency Design Review

> 授权级别：AUTHORIZED — DESIGN ONLY / NON-PRODUCTION / READ-ONLY SOURCE REVIEW / DOCUMENT-ONLY DELIVERY
> 分支：k2-listing-gate-dual-path-design-review
> 基线：f14d24f（P0-2.5C R1-3 CLOSED / ACCEPTED）
> 审计文档：docs/_audit/P0_2_5C_LISTING_GATE_AUDIT.md
> 本文件只交设计证据和建议，不实施代码修复，不自行宣布 K2 关闭。

---

## 1. 任务目标

P0-2.5C 审计遗留 P1 风险 K2：`evaluate_gate`（ORM 路径）与 `evaluate_gate_from_dict`（dict 路径）在文案质量检查维度（`unapproved_copy` / `thin_copy` / `cjk_in_approved_copy`）存在规则不对称。

本设计审查目标：
1. 查明两条路径的业务职责、调用方、输入数据来源（K2-A）。
2. 逐规则核实差异矩阵（K2-B）。
3. 判断同一发布决策是否可能因入口不同而产生不同 Gate 结果。
4. 提出可执行的目标设计（K2-C），比较三个方向。
5. 列出后续测试设计需求（K2-D，只设计不编写）。

---

## 2. K2-A：两条路径职责核对

### 2.1 调用方清单（VERIFIED）

| 路径 | Gate 函数 | 调用方 | 调用位置 | 业务职责 |
|---|---|---|---|---|
| ORM | `evaluate_gate` | `listing_publish.py` `push-woocommerce` 端点 | :346 `gate = evaluate_gate(product, prices, english_copy, purchase_cost=..., cost_row=...)` | **人工发布入口**：运营在 Console 手动推商品到 WooCommerce，经认证用户（`_current_user: CurrentUser`）触发 |
| dict | `evaluate_gate_from_dict` | `product_factory_orchestrator.py` `_stage_listing_gate`（S10） | :1401 `gate = evaluate_gate_from_dict(listing_data)`，`listing_data = (product.meta or {}).get("listing_data", {})`（:1400） | **工作流自动化入口**：产品工厂 workflow 第 10 阶段（listing_gate），由 `execute_workflow` / `resume_workflow` 驱动，无人类直接触发 |
| dict | `evaluate_gate_from_dict` | `product_listing_service.py` `list_to_woocommerce` | :472 `gate = evaluate_gate_from_dict(product)`，`product` 为 dict 参数 | **管线/批量上架入口**：`_generate_listing_data` 产物 dict 直推 WooCommerce |

### 2.2 `list_to_woocommerce` 的上游调用方（4 个，VERIFIED）

| 调用方 | 位置 | 调用方式 | 业务职责 |
|---|---|---|---|
| `product_pipeline_service.py` `confirm_and_list` | :1796 `list_to_woocommerce(listing_data, status="draft")` | 管线 Step 7 人工确认后上架（draft） | 人工确认后的管线上架 |
| `product_pipeline_service.py` auto_list（Step 7） | :2129 `list_to_woocommerce(listing_data, status=status)` | 自动上架 | 管线自动化上架 |
| `product_listing.py` legacy 端点 `/products/listing/single` | :78 `list_to_woocommerce(product.model_dump())` | 遗留 API | 单个商品上架（遗留） |
| `product_listing.py` `/products/listing/batch` | :99 → `batch_list_to_woocommerce` → :859 `list_to_woocommerce(item, status=status)` | 批量 API | 批量上架 |

**结论**：dict 路径共 3 个直接调用方（S10 + list_to_woocommerce + batch_list_to_woocommerce），ORM 路径仅 1 个（listing_publish 端点）。dict 路径是**多入口汇聚的管线上架咽喉**，ORM 路径是**单入口的人工发布咽喉**。

### 2.3 输入数据来源

| 路径 | 输入 | 来源 | 是否含审批信号 |
|---|---|---|---|
| ORM | `product`（Product ORM 行）、`prices`（`resolve_prices(meta)`）、`english_copy`（`get_english_copy(meta)`，即 `meta.localizations.en`） | 数据库 Product 行 + meta JSON | ✅ `english_copy.status` 含审批状态（approved/pending/缺失） |
| dict | `listing_data`（dict，由 `_generate_listing_data` 生成） | `_generate_listing_data(product_info, product_report, main_image_result)` 产物 | ❌ 不填充 `candidate_status`、不填充 `en_copy.status`（审批状态）。填充 `data_source`/`is_authentic`（:476-477）和 `description`/`title`（:464） |

**关键事实**：`_generate_listing_data`（:464-518）产物含 `data_source` 和 `is_authentic`，故 dict 路径的 `unauthentic_source` 检查**有输入**；产物不含英文文案审批状态，故 dict 路径**无法**判 `unapproved_copy` / `thin_copy` / `cjk_in_approved_copy`。这不是 bug，是 dict 路径**设计上没有审批信号输入**（:319-321 注释明示"pipeline localizes the copy itself, and a dict has no approval signal to read"）。

---

## 3. K2-B：规则差异矩阵（逐规则核实）

| 规则 | 级别 | ORM 路径（evaluate_gate） | dict 路径（evaluate_gate_from_dict） | 差异说明 |
|---|---|---|---|---|
| `missing_sku` | HARD_BLOCK | ✅ :188-193（`product.sku` 空） | ✅ :345-350（`data.sku` 空） | 无差异 |
| `missing_price` | HARD_BLOCK | ✅ :208-212（`prices.regular_price` 无） | ✅ :352-359（`data.regular_price/price/sale_price` 无） | 无差异 |
| `unauthentic_source` | HARD_BLOCK | ✅ :197-206（`product.data_source` 非白名单） | ✅ :330-343（`data.data_source` 非白名单或 `is_authentic=False`，fail-closed） | dict 路径更严：来源缺失也拦（:333-335 收紧） |
| `cjk_without_localization` | HARD_BLOCK | ✅ :268-273（title/description 含 CJK 且文案未批准） | ✅ :403-407（name/description 含 CJK，**不区分已批准/未批准**） | **差异**：ORM 路径 CJK 且已批准 → `cjk_in_approved_copy`（REVIEW）；dict 路径 CJK 一律 `cjk_without_localization`（HARD_BLOCK）。dict 路径更严 |
| `unapproved_copy` | REVIEW | ✅ :280-285（`en_copy.status` 非 approved） | ❌ 无（:319-321 注释明示 dict 无审批信号） | **差异**：dict 路径不判文案审批状态 |
| `thin_copy` | REVIEW | ✅ :286-291（description<600 字符） | ❌ 无 | **差异**：dict 路径不判文案完整度 |
| `cjk_in_approved_copy` | REVIEW | ✅ :274-278（已批准文案仍含 CJK） | ❌ 无（dict 路径 CJK 统一归 `cjk_without_localization`，见上） | **差异**：dict 路径无"已批准但仍含 CJK"的中间态 |
| `unapproved_candidate` | HARD_BLOCK | ✅ :259-264（`product.candidate_status` 非通过态） | ✅ :409-414（`data.candidate_status` 非通过态，仅当 payload 携带该字段） | **差异**：dict 路径仅当 payload 含 `candidate_status` 时才判；`_generate_listing_data` 不填充该字段 → 实际 dict 路径**不判** candidate 状态 |
| `missing_cost` | REVIEW | ✅ :221-227（cost 非 UNSET 且空） | ✅ :364-371（仅当 payload 带 `purchase_cost`/`cost_price` 字段） | 基本一致，dict 路径"沉默即不判" |
| `negative_margin` | HARD_BLOCK | ✅ :234-247（price+cost 均正时判） | ✅ :377-397（price+cost 均正时判） | 无差异 |
| `below_margin_target` | REVIEW | ✅ :248-255 | ✅ :390-397 | 无差异 |

### 3.1 差异归类

**A 类（dict 路径更严）：**
- `cjk_without_localization`：dict 路径将"已批准但含 CJK"也判为 HARD_BLOCK，ORM 路径判为 `cjk_in_approved_copy`（REVIEW）。dict 路径对 CJK 更保守。

**B 类（dict 路径缺失）：**
- `unapproved_copy`（REVIEW）：dict 路径无审批信号，不判。
- `thin_copy`（REVIEW）：dict 路径不判描述完整度。
- `cjk_in_approved_copy`（REVIEW）：dict 路径无"已批准但含 CJK"中间态。
- `unapproved_candidate`（HARD_BLOCK）：`_generate_listing_data` 不填充 `candidate_status`，dict 路径实际不判候选状态。

**C 类（一致）：**
- `missing_sku` / `missing_price` / `unauthentic_source` / `negative_margin` / `below_margin_target` / `missing_cost`

---

## 4. K2-C：设计决策（三方向比较）

### 4.1 方向一：统一规则

**内容**：两条路径采用同一套 Gate 判定标准。dict 路径补齐 `unapproved_copy` / `thin_copy` / `cjk_in_approved_copy` 检查，`_generate_listing_data` 产物增加填充 `candidate_status` 和英文文案审批状态。

**优点**：
- 同一商品无论从哪个入口发布，Gate 结果一致。
- 消除 B 类差异（dict 路径缺失的 REVIEW 级检查）。

**缺点 / 风险**：
- 需要修改 `_generate_listing_data` 产物字段（增加 `candidate_status`、`en_copy_status`），属于业务源码变更（超出 DESIGN ONLY 边界）。
- dict 路径的 `thin_copy` 检查依赖 `description` 长度，`_generate_listing_data` 产物有 `description`（:464），可判；但 `unapproved_copy` 需要审批状态字段，需管线在生成 listing_data 时同步 `meta.localizations.en.status`，**改动面较大**。
- 若 dict 路径补齐后判出 `needs_review`，管线自动上架路径（auto_list）会**停住**，需要人工介入——这改变了当前"管线自动上架"的行为。

**适用性**：适合 F-2 实施阶段，不适用于本轮 DESIGN ONLY。

### 4.2 方向二：职责分层（推荐）

**内容**：保留两条路径，但明确每条路径负责的检查项目和不可绕过的保护条件。

**设计**：

| 检查项 | ORM 路径（人工发布） | dict 路径（管线/工作流） | 保护条件 |
|---|---|---|---|
| `missing_sku` / `missing_price` | ✅ 判 | ✅ 判 | 两条路径共同（HARD_BLOCK） |
| `unauthentic_source` | ✅ 判 | ✅ 判（更严，fail-closed） | 两条路径共同（HARD_BLOCK） |
| `negative_margin` / `below_margin_target` | ✅ 判 | ✅ 判 | 两条路径共同（HARD_BLOCK / REVIEW） |
| `cjk_without_localization` | ✅ 判（区分已批准/未批准） | ✅ 判（统一 HARD_BLOCK） | 两条路径共同（HARD_BLOCK） |
| `unapproved_copy` / `thin_copy` / `cjk_in_approved_copy` | ✅ 判（依赖审批信号） | ❌ 不判（无审批信号） | **仅 ORM 路径**（REVIEW 级） |
| `unapproved_candidate` | ✅ 判 | ⚠️ 仅当 payload 携带 `candidate_status` | **仅 ORM 路径实际生效**（HARD_BLOCK） |

**核心原则**：
- **HARD_BLOCK 检查两条路径共同**：`missing_sku` / `missing_price` / `unauthentic_source` / `negative_margin` / `cjk_without_localization`——这些是"不可上架"的硬前提，不依赖审批信号，两条路径都能判。
- **REVIEW 级文案质量检查仅 ORM 路径**：`unapproved_copy` / `thin_copy` / `cjk_in_approved_copy`——这些依赖英文文案审批状态，dict 路径无此输入，**不判是设计选择而非缺陷**。
- **不可绕过保护**：Listing Approved gate（`ListingJob.status == "approved"`）在 ORM 路径 `listing_publish.py:414` 独立执行，**不依赖 Gate 结果**，`force=true` 不能绕过。这是人工发布的最终保护，与 Gate 文案质量检查独立。

**优点**：
- 不修改业务源码（仅文档化现有设计意图）。
- 明确"哪些差异是设计选择、哪些是缺陷"——B 类差异中 `unapproved_copy`/`thin_copy`/`cjk_in_approved_copy` 是设计选择（dict 无审批信号），`unapproved_candidate` 是输入缺失（`_generate_listing_data` 不填充），后者是**潜在缺陷**。
- 保护条件清晰：HARD_BLOCK 不可绕过，Listing Approved 独立保护。

**缺点 / 风险**：
- `unapproved_candidate` 在 dict 路径实际不生效（输入缺失）——若管线 auto_list 推送了 `candidate_status="candidate"` 的商品，dict 路径不拦。需要 F-2 阶段在 `_generate_listing_data` 填充 `candidate_status` 或 auto_list 前置检查。
- 差异文档化后，后续维护者需理解"为什么 dict 路径不判 unapproved_copy"，增加认知负担。

**适用性**：本轮 DESIGN ONLY 可完成（文档化 + 风险评估），F-2 阶段实施 `unapproved_candidate` 输入补齐。

### 4.3 方向三：保留差异 + 约束 + 测试

**内容**：承认两条路径职责不同，保留差异，但为关键差异建立明确约束和测试设计。

**设计**：
- 在 `listing_gate.py` docstring 中明确两条路径的职责边界（ORM = 人工发布全量检查，dict = 管线自动化硬前提检查）。
- 为 `unapproved_candidate` 输入缺失建立约束：`_generate_listing_data` 必须填充 `candidate_status`（F-2 实施项）。
- 测试设计（K2-D）：
  - 相同输入（含 `candidate_status`）在两条路径的判定对照。
  - dict 路径 `cjk_without_localization` 更严行为验证。
  - HARD_BLOCK 不可被 force 绕过。
  - Listing Approved gate 独立保护。

**优点**：
- 最保守，不改变现有行为。
- 通过测试护栏固化差异。

**缺点**：
- 不解决 `unapproved_candidate` 输入缺失的潜在缺陷。
- 测试设计需授权后实施。

**适用性**：本轮可完成约束文档，测试设计需 F-2 阶段授权。

### 4.4 推荐方案

**推荐方向二（职责分层）+ 方向三（约束 + 测试设计）结合**：

1. **本轮（DESIGN ONLY）交付**：
   - 规则差异矩阵（§3，已完成）。
   - 职责分层设计表（§4.2，文档化）。
   - `unapproved_candidate` 输入缺失登记为 **P2 缺陷**（F-2 阶段修复）。
   - 测试设计清单（§5，只设计不编写）。

2. **F-2 阶段（需另行授权）**：
   - `_generate_listing_data` 填充 `candidate_status`（消除 dict 路径 `unapproved_candidate` 输入缺失）。
   - 若业务决策要求管线也判文案质量，再实施方向一（统一规则）。

---

## 5. K2-D：测试设计（只设计不编写）

| # | 测试场景 | 测试函数建议 | 断言 | 覆盖路径 |
|---|---|---|---|---|
| T1 | 相同输入（含 candidate_status="candidate"）ORM 路径 | `test_orm_gate_blocks_unapproved_candidate` | `status=="blocked"`, `unapproved_candidate in codes` | ORM |
| T2 | 相同输入（含 candidate_status="candidate"）dict 路径 | `test_dict_gate_blocks_unapproved_candidate` | `status=="blocked"`, `unapproved_candidate in codes` | dict |
| T3 | dict 路径无 candidate_status 字段 | `test_dict_gate_silent_without_candidate_status` | `unapproved_candidate not in codes`（当前行为，非缺陷） | dict |
| T4 | dict 路径 CJK 文案 → `cjk_without_localization`（HARD_BLOCK） | `test_dict_gate_cjk_blocks` | `status=="blocked"`, `cjk_without_localization in codes` | dict |
| T5 | ORM 路径 CJK + 已批准文案 → `cjk_in_approved_copy`（REVIEW） | `test_orm_gate_cjk_approved_review` | `status=="needs_review"`, `cjk_in_approved_copy in codes` | ORM |
| T6 | ORM 路径 unapproved_copy | `test_orm_gate_unapproved_copy` | `status=="needs_review"`, `unapproved_copy in codes` | ORM |
| T7 | ORM 路径 thin_copy | `test_orm_gate_thin_copy` | `status=="needs_review"`, `thin_copy in codes` | ORM |
| T8 | HARD_BLOCK 不可被 force 绕过 | `test_hard_block_not_forceable` | `blocked` 状态 + `force=True` 仍 422 | 两路径 |
| T9 | Listing Approved gate 独立保护 | `test_listing_approved_gate_independent` | 无 approved ListingJob → 422，force 无效 | ORM |
| T10 | Resume 重评 Gate | `test_resume_reevaluates_gate` | resume 后 S10 重执行 → Gate 基于最新 meta 重评 | S10 |

**未覆盖（P2）**：T3（dict 路径 `unapproved_candidate` 输入缺失）需在 F-2 修复后补测试。

---

## 6. 风险清单（K2 设计审查后）

| 风险 | 级别 | 状态 | 说明 |
|---|---|---|---|
| K2：ORM/dict 文案质量维度不对称 | P1 | **DESIGN REVIEWED**（本轮） | 已明确为设计选择（dict 无审批信号），非缺陷。HARD_BLOCK 检查两条路径共同，REVIEW 级仅 ORM 路径 |
| `unapproved_candidate` 在 dict 路径实际不生效（输入缺失） | **P2**（新增） | **NOT VERIFIED → 登记为缺陷** | `_generate_listing_data` 不填充 `candidate_status`，dict 路径 :409-414 仅当 payload 携带该字段才判。F-2 阶段修复 |
| `cjk_without_localization` dict 路径更严（统一 HARD_BLOCK） | P2 | **VERIFIED（设计选择）** | dict 路径 :403-407 不区分已批准/未批准，一律 HARD_BLOCK。更保守，非缺陷 |
| 测试护栏缺失（Resume 重评、K2 路径差异） | P2 | 保留 | 见 §5 测试设计 T8-T10，F-2 阶段授权后实施 |

---

## 7. 安全约束遵循

- 全程只读业务源码，未改任何业务代码/测试/Gate 规则/Migration/审批机制。
- 未合并 main、未部署、未连生产、未碰 0076 未提交修改、未启动 F-2/E-22-C/P0-4/139。
- 本文件不构成 F-2 设计/实施，Gate 语义改动决策权在 ChatGPT。
- 不自行宣布 K2 关闭。

---

## 8. Git 证据

- 分支：k2-listing-gate-dual-path-design-review
- 基线：f14d24f（P0-2.5C R1-3 CLOSED / ACCEPTED）
- 本文件：docs/_audit/K2_LISTING_GATE_DUAL_PATH_DESIGN_REVIEW.md（新增）
