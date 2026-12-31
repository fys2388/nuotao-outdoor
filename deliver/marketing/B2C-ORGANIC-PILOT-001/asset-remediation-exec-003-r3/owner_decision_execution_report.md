# Owner 决策执行报告 — EXEC-003-R3

- 任务：`B2C-MH1-ASSET-EXEC-003-R3 — REAL PRODUCT PHOTOGRAPHY & CONTROLLED PDP CHANGE`
- 授权类型：LIMITED REAL-PRODUCT PHOTOGRAPHY + READ-ONLY EVIDENCE + PDP PRODUCTION CHANGE REQUEST PREPARATION
- 依据：EXEC-003-R2 独立验收裁定（有条件接受）、Owner Decision & Content Governance、Nuotao MH1 商品事实与品牌规范
- 本轮**未执行**任何生成 API、未修改 Product Master / WooCommerce / 线上 Listing / 价格 / 库存 / 订单，未扩大 SKU。
- 执行日期：2026-12-31

---

## 1. R3-A：d03 输入授权最终处理（已执行决定）

| 事项 | 决定 | 执行情况 |
|---|---|---|
| EXEC-003 的 d03 image-to-image 使用 | **NOT AUTHORIZED**（不追认） | 记录保留，不删除、不覆盖 |
| d03 是否可继续作为 AI 输入 | **否** | 后续任何生成路径不得引用 d03 |
| IMG4-R3 状态 | **QUARANTINED_SCOPE_DEVIATION**（维持） | 不得进入 Approved Asset Set |
| 历史输出 / Prompt / Metadata / QA 记录 | **永久保留** | 不得删除或覆盖 |
| 禁止 | 不得将 IMG4-R3 放入 Approved Asset Set | — |

**结论**：d03 的 i2i 使用被正式否决（NOT AUTHORIZED），IMG4-R3 维持隔离，证据链完整保留。

---

## 2. R3-B：真实产品摄影（正式选择 Path A）

- **正式选择：Path A — Nuotao 自有实物拍摄。**
- **允许制定拍摄方案**；若实际销售样品能取得，允许使用真实相机拍摄，**不使用任何第三方供应商图片作为生成输入**。
- **前提**：必须先确认拍摄样品与当前销售 SKU（2864 / MH1）对应。
- 详细拍摄方案见 `real_product_photography_brief.md`（8 类必拍镜头 + 摄影要求 + 构图目标 + 肖像授权 + 批次记录）。
- 交付物：`real_capture_asset_register.csv`（真实拍摄资产登记表，当前为「计划登记」，未拍摄故为空）。
- **若实际产品样品无法取得**：**BLOCKED**；不得用 d03、d24 或其他供应商图片替代实物拍摄。

---

## 3. R3-C：IMG2-R2 批次问题（继续 HOLD）

- 状态：**HOLD_BATCH_IDENTITY**（维持，不批准使用）。
- 只允许取得的证据（四类）：
  1. 当前销售商品的实际样品；
  2. 供应商对应批次的书面确认；
  3. 商品包装及批次信息；
  4. 实际头带 DUKA 印记照片。
- **若无法证明 IMG2-R2 去除 DUKA 后仍反映实际商品，则不批准使用。**
- **不得将 Owner 声明替代实际批次证据。**
- 详见 `img2_batch_identity_final_report.md`。

---

## 4. R3-D：PDP Fast Charging 变更审批包（正式批准进入生产变更审批准备）

- 商品 ID：**2864**。
- 修订原则：`Type-C Fast Charging` → `USB Type-C Charging`。
- 建议商品标题：`Nuotao MH1 Rechargeable LED Headlamp – 8+2 Modes, Gesture Control, USB Type-C Charging (Single or Dual Set with Charging Dock)`。
- 正文标题：`USB Type-C Charging — Reversible and Convenient`。
- 涉及范围（12 类表面）按源字段归并：商品名（1 处改，多处动态渲染）、正文、Rank Math Meta Description、Open Graph、Twitter Description、JSON-LD、Breadcrumb、H1、Sticky ATC、Cart/Checkout、评论 RSS 动态标题、Analytics 新 item_name。
- **禁止**：修改历史订单快照、历史客户评论正文、篡改历史分析事件、修改价格库存、擅自修改 IPX4/10m/79.5g 等其他声明、扩大到其他商品。
- **本轮批准提交变更审批，不批准生产写入。任何实际写入必须取得单独的 Owner PRODUCTION-WRITE 授权。**
- 交付物：`pdp_production_change_request.md`、`pdp_source_to_surface_map.csv`、`pdp_before_after_diff.csv`、`pdp_rollback_plan.md`、`pdp_change_qa_plan.md`。

---

## 5. R3-E：声明矩阵（v4）

- 统一核对 9 项：8+2 Lighting Modes / Dual Control / 45° Adjustable / 1050mAh / USB Type-C Charging / IPX4 / Up to 10m / ~79.5g / Dual-slot Charging Dock。
- **修复报告声称 10 项、当前摘要列出 9 项的数量差异**（详见矩阵，C10 已明确标注为「未在快照发现」而非产品声明）。
- 全部维持 **SUPPLIER_SPECIFIED**；不得升级为 INDEPENDENTLY_TESTED。
- Product Master 历史审批记录未找到的，保持 **MISSING / UNVERIFIED**。

---

## 6. R3-F：AI 提供方与 EU 合规（只读继续核查）

- 只读核查项：Agnes AI 法律运营主体 / 底层模型提供方 / 机器可读标记 / 最终图片标记可检测性 / Article 50(4) 逐图适用性 / 服务商对输入图片的处理、保留和使用条款。
- **禁止进一步上传第三方供应商图片。**
- 交付：`ai_provider_responsibility_report_v2.md`、`eu_article50_asset_assessment_v5.csv`。
- 欧盟发布门禁：**继续 HOLD**（Agnes 真实提供方身份、模型来源、标记能力明确前）。

---

## 7. 禁止事项（本轮已遵守）

不得使用 d03 再次生图；不得生成新的 AI 素材；不得修改现有图片；不得修改 Product Master；不得写入 WooCommerce；不得修改线上 Listing；不得发布社交媒体；不得改变价格、库存及订单；不得扩大到其他 SKU。

---

## 8. 门禁原则

`UNKNOWN != PASS`；`SCOPE_DEVIATION != APPROVED`；`SUPPLIER_SPECIFIED != INDEPENDENTLY_TESTED`；`REAL_PRODUCT_PHOTO != AUTOMATICALLY_APPROVED`；`APPROVED != PUBLISHED`。

**当前生产门禁：PRODUCTION HOLD。** 完成后进入 Owner 最终图片审阅及独立生产变更授权。
