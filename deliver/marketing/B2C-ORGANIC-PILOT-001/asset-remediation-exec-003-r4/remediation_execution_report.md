# B2C-MH1-ASSET-EXEC-003-R4 — SAMPLE CAPTURE & CONTROLLED CONTENT RELEASE PREPARATION

- 任务编号：`B2C-MH1-ASSET-EXEC-003-R4`
- 授权：LIMITED REAL-PRODUCT PHOTOGRAPHY + READ-ONLY EVIDENCE + THIRD-PARTY DATA USE INVESTIGATION + PDP PRODUCTION WRITE APPROVAL PREPARATION + SECURITY EVIDENCE AUDIT
- 本轮**不调用 AI 生图 API、不进行 AI 图片编辑、不上传任何供应商图片、不修改 Product Master / WooCommerce / 线上 Listing / 价格 / 库存 / 订单**。
- 交付目录：`deliver/marketing/B2C-ORGANIC-PILOT-001/asset-remediation-exec-003-r4/`
- 执行时间：2026-12-31（UTC+8）
- 结论摘要：**摄影 BLOCKED（未取得实物样品）；IMG2 继续 HOLD；Agnes 数据处理调查 OPEN（仅文件调查，未发送询问）；PDP 三源字段锁定为建议文案，生产写入未授权；gitleaks 安全审计完成——当前分支与 main 已无敏感文件，但旧 commit e730caa6 在 GitHub 对象库仍可访问且含 5 处 Stripe publishable key / Brevo client_key（公开可识别密钥）。**

---

## 1. R4-A：实际 MH1 样品取得与拍摄

### 1.1 前置条件核查

| 前置条件 | 状态 | 证据 |
|---|---|---|
| 确认样品对应 WooCommerce Product 2864 | NOT_CONFIRMED（无实物） | 仅产品页/DB 记录 |
| SKU `NT-964465929482` | 已记录（页面字段） | PDP 快照 |
| 实际样品来源与采购/收货依据 | NOT_AVAILABLE | 无采购单/收货单（shipment_records=0） |
| 批次及包装信息 | NOT_AVAILABLE | 无 batch 字段、无包装资料 |
| Owner 确认实物样品可用于本轮拍摄 | 未确认 | — |

### 1.2 结论

**BLOCKED — 未取得实际 MH1 实物样品，未产生任何实物照片。**

- `real_product_photo_originals/` 目录为空，**不含任何图片**；不得以任何供应商图、AI 图或 d03/d24 替代。
- 8 类镜头（灯体正面 / 三分之四 / 侧面厚度 / 头带正背面 / 连接扣具 / DUKA 实体印记 / 真人佩戴 / USB Type-C 接口）全部状态 `NOT_CAPTURED`。
- 摄影方案见 R3 的 `real_product_photography_brief.md`；R4 未新增方案，仅记录状态。
- 取得样品后的下一步（不含在本轮授权内）：按 8 类镜头拍摄、保留原始相机照片与 EXIF、不得 AI 重绘、不得删除真实品牌印记、不得改变灯体结构、不得创造不存在的零件、模特须有肖像使用授权、基础摄影处理与 AI 图像编辑严格区分、灯体宽度目标 30%–33%（自然构图达不到则记为辅助 Lifestyle Asset 不得冒充主图）。

---

## 2. R4-B：IMG2-R2 批次最终判断

**IMG2-R2 继续 `HOLD_BATCH_IDENTITY`。** 没有覆盖当前销售范围的可靠证据，不予批准。

R4 允许核对的五类内容均未取得实物证据：
1. 当前实际可销售库存的商品 — 无实物
2. 当前包装及可获取的批次资料 — 无
3. 实际头带 DUKA 印记 — 无
4. 供应商批次书面确认 — 无
5. IMG2-R2 去除 DUKA 后是否与实际销售商品一致 — 无法判断

取得实物照片后，以实物照片作为后续替代素材的依据，**不再尝试修补 IMG2-R2**。详见 `img2_batch_identity_final_report_v3.md`。

---

## 3. R4-C：Agnes 历史数据处理核查（P0）

问题编号：`OPEN-AGNES-DATA-USE-INCIDENT-001`。详见 `agnes_historical_data_use_investigation.md` 与 `agnes_provider_inquiry_draft.md`。

**本轮为只读文件调查，未向 Agnes 发送任何询问，未上传任何供应商图片。**

### 3.1 已确认事实
- d03 已作为 image-to-image 输入提交至 Agnes（EXEC-003）。
- 原始 Nuotao 授权为 prompt-only（SCOPE_DEVIATION）。
- Agnes API 计划类型未记录；当时是否退出模型改进使用未记录；实际数据保留及模型训练情况 UNKNOWN。

### 3.2 无法在本仓库内确认的事项（必须向 Agnes 书面核实）
- 历史账户及 API 计划（Free API / Paid Token Plan / Enterprise / 是否有 DPA / 当时模型改进退出设置）
- 隐私政策 §3.1 / §4.3 / §10 与 Terms of Service §8.2 / §8.3 / §8.4 的冲突与优先级
- 对 d03 的实际处理：是否存储、是否训练/微调、是否质量评估或人工审核、是否交由其他服务商、处理与保存时间、是否仍保留输入输出、可否删除、若已训练有何补救
- 服务商身份：实际签约法律主体全称、注册地及编号、经营地址、数据处理主体、底层模型研发运营主体、数据处理地区、子处理商清单、Article 50(2) 标记与检测能力

### 3.3 当前状态（未取得证据前）
- `POTENTIAL_UNAUTHORIZED_THIRD_PARTY_PROCESSING`
- `DATA_USE_UNRESOLVED`
- **不得声称已经发生模型训练，也不得声称没有发生。**

---

## 4. R4-D：PDP Fast Charging 变更（问题编号 OPEN-MH1-PDP-CLAIM-01）

详见 `pdp_final_production_write_request.md`、`pdp_source_field_final_map.csv`、`pdp_before_after_final_diff.csv`、`pdp_rollback_plan.md`。

### 4.1 三个源字段最终锁定

| 源字段 | 现值 | 建议新值 |
|---|---|---|
| WooCommerce Product Name | `Nuotao MH1 Rechargeable LED Headlamp – 8+2 Modes, Gesture Control, Type-C Fast Charging (Single or Dual Set with Charging Dock)` | `Nuotao MH1 Rechargeable LED Headlamp – 8+2 Modes, Gesture Control, USB Type-C Charging (Single or Dual Set with Charging Dock)` |
| Product Description 中的 Fast Charging H3 | `Type-C Fast Charging — Reversible and Convenient` | `USB Type-C Charging — Reversible and Convenient` |
| Rank Math Meta Description | `Rechargeable headlamp with 8+2 light modes, gesture control, Type-C fast charging, IPX4 waterproof. Single lamp or Dual Set with charging dock for camping.` | `Rechargeable headlamp with 8+2 light modes, gesture control, USB Type-C charging, IPX4 waterproof. Single lamp or Dual Set with charging dock for camping.` |

### 4.2 要求核对
- 三个源字段分别出现在变更矩阵中 ✓（S01 / S07 / S08）
- 追踪动态 H1、面包屑、Meta、OG、Twitter、JSON-LD ✓
- 检查购物车、结账及后续新产生的 Analytics item_name ✓（S05 / S06）
- 不修改历史订单快照 ✓ / 不修改历史客户评论 ✓ / 不修改历史分析事件 ✓
- 不修改价格与库存 ✓ / 不修改其他商品 ✓
- 不借此擅自修改 IPX4、10m、79.5g、1050mAh 等声明 ✓（均列为 NO_CHANGE / 声明核验项）

### 4.3 生产写入
**本轮不执行 WooCommerce 生产写入。必须先取得 Owner 独立的 PRODUCTION-WRITE 授权。**

---

## 5. R4-E：Gitleaks 安全收口

详见 `gitleaks_history_audit_report.md`。要点：

| 检查项 | 结果 |
|---|---|
| 当前仓库（工作树） | 无泄露（`gitleaks dir` 扫描 R3 目录：no leaks found） |
| 完整 Git 历史 | 213 条历史 finding，**均来自历史遗留文件（非本次引入）**，本次 R3 目录 finding 数 = 0 |
| 旧 commit e730caa6 | **仍含 5 处 finding**（Stripe `pk_live_` ×4 + Brevo `client_key` ×1），文件 `pdp_2864_snapshot_r1.html` |
| 全部分支与远程引用 | `refs/pull/153/head` = e254577d（已无快照）；**旧 commit 对象在 GitHub 对象库仍可通过 API 访问** |
| R3 诊断日志 | 仅含 `export PGPASSWORD="$DBPASS"` 等变量引用，无明文密钥 ✓ |
| Store API JSON | 无 `pk_live_`/`sk_live_`/32+ hex/base64 密钥 ✓ |
| 是否重新写入有效密钥 | 否 ✓ |
| 脱敏 HTML 保留内容证据 | 待执行（见下） |

### 5.1 旧 commit 泄露项定性
5 处 finding 均为**客户端公开标识符**：Stripe publishable key（`pk_live_`，设计上可在浏览器端公开）与 Brevo `client_key`（推送服务公开标识）。**非服务端密钥**，无法用于扣款或读取客户数据。但按合规原则仍需处理：
1. 轮换 Stripe publishable key 与 Brevo client_key（或确认无需轮换，附书面理由）
2. 对 GitHub 对象库中的旧 commit 做不可逆清理（`git push --force-with-lease` 已移除分支引用，但对象仍可通过 SHA 访问 → 需联系 GitHub Support 做 GC，或将该仓库历史做 BFG/filter-repo 重写并强推）
3. 使用脱敏 HTML 保留内容证据（替换 `pk_live_*` / `client_key` 值后保留正文分析结论）

---

## 6. R4-F：Article 50

- **Article 50(2)：`PROVIDER_MARKING_UNVERIFIED`**（Agnes 提供方身份、标记及检测能力均未核验）。
- **Article 50(4)：逐图判定，不机械统一。** IMG2-R2 = POSSIBLE（产品图，可能被当作实拍）→ 若发布需可见披露；IMG4-R3 = POSSIBLE（逼真佩戴场景）→ 隔离中不发布。
- **Nuotao 内部 AI 来源披露：继续执行严格政策**（与法定要求分开记录）。
- IMG4-R3 继续隔离；IMG2-R2 继续 HOLD；**不得以一行可见 AI 标签取代机器可读标记和检测核验**。
- 详见 `eu_article50_asset_assessment_v6.csv`（法律判断字段与内部政策字段分离）。

---

## 7. 交付物清单（16 项）

| # | 文件 | 说明 |
|---|---|---|
| 1 | `remediation_execution_report.md` | 本报告 |
| 2 | `real_capture_asset_register_v2.csv` | 8 类镜头状态表（全部 NOT_CAPTURED） |
| 3 | `real_product_photo_originals/` | 空目录（无实物照片） |
| 4 | `img2_batch_identity_final_report_v3.md` | IMG2 批次最终判断 |
| 5 | `agnes_historical_data_use_investigation.md` | Agnes 调查记录 |
| 6 | `agnes_provider_inquiry_draft.md` | 供应商询问草稿（未发送） |
| 7 | `pdp_final_production_write_request.md` | PDP 生产写入申请 |
| 8 | `pdp_source_field_final_map.csv` | 源字段最终映射 |
| 9 | `pdp_before_after_final_diff.csv` | 变更前后最终对照 |
| 10 | `pdp_rollback_plan.md` | 回滚方案 |
| 11 | `gitleaks_history_audit_report.md` | 安全审计报告 |
| 12 | `eu_article50_asset_assessment_v6.csv` | Article 50 评估 v6 |
| 13 | `owner_review_status.csv` | Owner 审阅状态 |
| 14 | `evidence_source_map.csv` | 证据来源映射 |
| 15 | `manifest_verification.txt` | 清单校验记录 |
| 16 | `evidence_manifest.sha256` | 证据清单 |

---

## 8. 禁止事项（全部遵守）

不调用 AI 生图 API ✓ 不进行 AI 图片编辑 ✓ 不使用 d03 作为 AI 输入 ✓ 不上传新的供应商图片 ✓ 不修改 Product Master ✓ 不修改 WooCommerce ✓ 不修改线上 Listing ✓ 不发布社交媒体 ✓ 不操作价格、库存或订单 ✓

## 9. 门禁

```
UNKNOWN != PASS
POLICY_PERMISSION != ACTUAL_DATA_USE
SUPPLIER_SPECIFIED != INDEPENDENTLY_TESTED
REAL_PHOTO != AUTOMATIC_OWNER_APPROVAL
APPROVED != PUBLISHED
```

**当前状态：PRODUCTION HOLD。**

## 10. 未关闭事项

1. 真实 MH1 样品未取得（摄影 BLOCKED）。
2. IMG2 批次五类证据均未取得（HOLD）。
3. Agnes 历史数据处理调查 OPEN（P0），待供应商书面答复。
4. PDP 三源字段已锁定建议文案，生产写入未授权。
5. 旧 commit e730caa6 的 5 处公开客户端密钥仍可访问（需轮换 + 对象清理）。
6. 脱敏 HTML 内容证据尚未生成。
7. Article 50(2) 标记与检测能力未核验。
