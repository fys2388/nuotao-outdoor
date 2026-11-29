# P0-2.5A — One Product Pipeline Non-Production Integration Verification

> 状态：DSH 已执行完毕，**待 ChatGPT 终审**（不自行宣布验收）。
> 分支：`p0-2-5a-one-product-pipeline-verification`（parent `b1163ae`）。
> 严格非生产：in-memory SQLite（StaticPool）；外部依赖全 mock；不连任何真实库/API；不合并 main、不部署。

## 1. 目标

对 One Product Pipeline（Product Factory Orchestrator）做一次执行与验证：验证单产品
从候选到 WooCommerce 同步的完整编排流转、状态机、幂等、trace_id 传播、人审闸门与
Payload 契约。

## 2. 执行要求落实（ChatGPT 六步）

1. **先审查现有代码，不凭文档假设**：审查 `product_factory_orchestrator.py`（1601 行，
   13 阶段）、`models/product.py`、`models/listing_job.py`、`evaluation_context.py`、
   `evaluation_readiness.py`、`listing_gate.py`、`creative_service.py`、
   `product_pipeline_service.py`、`woocommerce_sync_service.py`；用探针
   `.tmp_p025a/probe_pipeline*.py`、`debug_gates.py` 实测真实阶段流转与 mock 边界。
2. **实际数据流与测试设计**：见下文 §3 与 `.tmp_p025a/TEST_DESIGN.md`。
3. **不改动冻结核心**：`git status` 确认仅新增测试文件 + conftest 新增 fixture，未改任何
   冻结核心（database.py 懒加载、V3、Hard Rules、Creative、Listing Gate、WC sync、0076）。
4. **编写测试**：`backend/tests/test_p0_2_5a_one_product_pipeline.py`（P1–P10）+
   `backend/tests/conftest.py` 新增 `_p025a_product` fixture。
5. **运行测试并保存原始输出**：`.tmp_p025a/final_raw.txt`、`final_results.xml`
   （junit：26 tests / 0 failures / 0 errors）、`results3.xml`（10/0/0）；ruff 全绿。
6. **给出报告**：本文档。

## 3. 实际数据流（代码审查确认，非文档假设）

Product Factory Orchestrator `services/product_factory_orchestrator.py`，14 节点 13 阶段：

```
trigger_workflow (幂等：同 workspace+product+type 复用非终态 run)
  └─ WorkflowRun: CANDIDATE_READY → execute_workflow 推进引擎
       S1 _stage_candidate_ready    Product.candidate_status=='candidate' 才起步
       S2 _stage_data_readiness     build_evaluation_context + evaluate_readiness
                                    ↳ V3_NEEDS_DATA → backfill_1688_products(外部1688)→重评
                                    ↳ 缺失字段分散于 cost/supplier/AI 信号多源
       S3 _stage_ai_analysis        product_analyst.analyze_product(外部LLM)
                                    ↳ 已有 nuotao_assessment 块则 reuse(_latest_ai_assessment)
       S4 _stage_v3_evaluation      nuotao_selection_service.evaluate_product
       S5 _stage_hard_rules         读 run.stage_metadata 的 v3_veto_failed/gate_blocked
       S6 _stage_product_decision   查 AgentApproval(entity=product,status=approved)
                                    ↳ approved→PASS；无/pending→WAIT(ensure_approval)；rejected→END
       S7 _stage_product_master     candidate_status∈{approved,testing,winner}才推进
                                    ↳ 设 mastered_at/by/trace_id，approved/testing→winner
       S8 _stage_creative           create_brief_from_product + generate_brief_assets(外部)
       S9 _stage_creative_qc        读 CreativeStudioAsset 行做 run_quality_check
       S10 _stage_listing_build     meta.listing_data 已存在→PASS；否则 _generate_listing_data
       S11 _stage_listing_gate      evaluate_gate_from_dict(listing_data)：passed/blocked/needs_review
       S12 _stage_wc_sync           push_product_to_woocommerce(外部WooCommerce)
       S13 _stage_wc_verify         校验 wc_product_id
       S14 _stage_learning_event
```

阶段引擎 outcome：PASS 推进 / WAIT 置 WAITING_APPROVAL（不推进 current_stage，resume
重跑该阶段）/ RETRY 限次（耗尽记 WorkflowException，置 EXCEPTION）/ FAIL FAILED / END。
状态机真实约束：候选须 `candidate_status=='candidate'` 进入（S1），但 S6/S7 要求
approved/testing/winner —— **晋升由选品漏斗（product_intelligence）负责，orchestrator 不自建**（P2）。

## 4. mock 边界（7 个纯外部依赖；保留真实业务逻辑阶段）

| 依赖 | 位置 | 真实行为 | 测试处理 |
|---|---|---|---|
| `backfill_1688_service.backfill_1688_products` | S2 | 真实 1688 API（探针实测 401） | mock no-op |
| `evaluation_readiness.evaluate_readiness` | S2 | cost/supplier/AI 多源读取 | mock → V3_READY |
| `evaluation_context._latest_ai_assessment` | S3/S2 | 读库 ai_signals | mock → nuotao_assessment |
| `nuotao_selection_service.evaluate_product` | S4 | V3 评估 | mock → grade A 无 veto |
| `woocommerce_sync_service.push_product_to_woocommerce` | S12 | 真实 WooCommerce API | mock → success（**P9 无真实写入**） |
| `creative_service.generate_brief_assets` / `run_quality_check` | S8/S9 | 资产生成/QC | mock → 持久化 1 资产 + QC passed |
| `product_pipeline_service._generate_listing_data` | S10 | listing 生成 | 见 §6（fixture 预置 listing_data 绕过） |

**保留真实驱动**：S1 candidate_ready、S5 hard_rules、S6 product_decision（真实
`ensure_approval`）、S7 product_master、S10 listing_build（幂等分支）、S11 listing_gate
（真实 `evaluate_gate_from_dict`）、S13 wc_verify、S14 learning_event、阶段引擎、幂等复用、
重试/异常记录。人审闸门 PRODUCT_DECISION 通过真实 AgentApproval 驱动（不 mock 闸门）。

## 5. 验收项 → 结果

| 编号 | 验收项 | 测试 | 结果 |
|---|---|---|---|
| P1 | 完整数据流 candidate→WC | test_p1_single_product_pipeline_flow_to_wc_sync | ✅ |
| P2 | 数据完整性校验 | test_p2_data_integrity_checks | ✅ |
| P3 | Workspace 隔离 | test_p3_workspace_isolation | ✅ |
| P4 | trace_id 传播 | test_p4_trace_id_propagation | ✅ |
| P5 | 幂等复用 | test_p5_idempotent_retrigger | ✅ |
| P6 | 重试/恢复 + 异常表 | test_p6_retry_and_recovery | ✅ |
| P7 | Creative Payload 契约 | test_p7_creative_payload_contract | ✅ |
| P8 | WooCommerce Draft 契约 | test_p8_wc_draft_contract | ✅ |
| P9 | 无真实外部写入 | test_p9_no_real_external_writes | ✅ |
| P10 | 单产品 fixture + 14 阶段 | test_p10_single_product_fixture_all_stages | ✅ |

**测试结果**：10/10 P0-2.5A 通过；回归子集（+ candidate M513）26 tests / 0 failures /
0 errors / 0 skipped（41.1s）。ruff：`test_p0_2_5a_one_product_pipeline.py` +
`conftest.py` All checks passed。原始输出：`.tmp_p025a/final_raw.txt`、`final_results.xml`。

## 6. 代码发现（如实披露，**未改动代码**，仅测试绕过 + 报告）

**F-1（中等，建议跟进）：`_stage_listing_build` 调用签名不匹配。**
orchestrator 第 1341/1353 行 `from app.services.product_pipeline_service import
_generate_listing_data` 后以单参 `_generate_listing_data(product_info)` 调用；但真实函数
签名为 `_generate_listing_data(product_info, product_report, main_image_result)`（需产品
报告 + 主图结果）。任何**未预置 `meta.listing_data`** 的产品走到 S10 会 TypeError → FAIL。
本测试通过 fixture 预置合规 `meta.listing_data`（模拟真实流中 listing 数据已在上游准备好）
使 S10 走幂等 PASS 分支绕过该损坏路径。**此为真实编排缺陷，未修（不在本次授权范围/
不动冻结编排逻辑），建议单列修复任务**：orchestrator 应改为传递 product_report 与
main_image_result，或调用一个无需这二者的轻量 listing 构造。

**F-2（信息）：LISTING_GATE needs_review 不创建 AgentApproval。** S11 needs_review 返回
WAIT 但不建 approval 行；resume 重跑 gate 依赖 listing_data 本身达标才 passed。测试用合规
listing_data 使其 passed（真实语义：listing 质量达标即过闸，未达标人工介入）。

**F-3（环境，非本项目引入）：`backend/tests/test_selection_batch_service.py` 收集失败**
（未跟踪文件，import `run_selection_workflow` 失败）。属既有问题，不在 P0-2.5A 范围，
运行完整套件时需 `--ignore`。已保留现场未改。

## 7. 冻结核心与合规确认

- `git status`：仅新增 `backend/tests/test_p0_2_5a_one_product_pipeline.py`、修改
  `backend/tests/conftest.py`（新增 `_p025a_product` fixture）。未触碰冻结核心。
- 严格非生产：in-memory SQLite + StaticPool；`APP_ENV=test`；7 个外部边界全 mock；
  wc_sync 从未真实调用（P9 断言 + `wc_push` 计数走 fake）。无真实 1688/LLM/WooCommerce 写入。
- 不合并 main、不部署。D8-F 定价 fail-closed 未触碰（pricing_policy 未 mock、未调用）。

## 8. 待 ChatGPT 终审

- P1–P10 全绿是否满足验收。
- F-1（`_generate_listing_data` 签名不匹配）是否单列修复任务。
- 完整套件受 F-3 既有损坏文件阻断，是否需另行处理。
