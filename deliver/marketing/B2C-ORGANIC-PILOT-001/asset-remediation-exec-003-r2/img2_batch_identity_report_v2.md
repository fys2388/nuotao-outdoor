# IMG2-R2 批次一致性只读核验报告 v2 — EXEC-003-R2

- 任务：`B2C-MH1-ASSET-EXEC-003-R2`（R2-C）
- 授权：READ-ONLY + EVIDENCE CORRECTION + DESIGN + APPROVAL PREPARATION
- 状态：**IMG2-R2 维持 HOLD_BATCH_IDENTITY**（不得发布）
- 执行日期：2026-12-31
- 执行方：DSH（日日新融合模态大模型 / SenseNova）

---

## 1. 核心问题（ChatGPT 要求回答的 5 项）

| # | 问题 | 当前可获得的证据 | 结论 |
|---|---|---|---|
| 1 | 当前库存对应的供应商批次 | 生产库 `inventory_snapshots` 中 MH1 两行 product_id 均无库存快照记录；`goods_receipts` / `goods_receipt_items` / `inventory_movements` 表在生产库**不存在**（SQL 报 `relation "goods_receipts" does not exist`）；`shipment_records` 表存在但总数 0 | **无批次记录** |
| 2 | 实际发货产品照片 | 仓库与快照中无发货实物照片；无批次对应的实物拍摄 | **无证据** |
| 3 | 头带 DUKA 印记是否固定存在 | 原始参考图 img2.png 头带可见白色 "DUKA" 印刷；IMG2-R2 头带无 DUKA 印刷；无出库批次记录/实物照片/供应商确认能证明"实际销售批次不存在 DUKA 印刷" | **无法判定（UNVERIFIED）** |
| 4 | 是否存在不同批次/头带版本 | 无批次表、无版本记录；1688 供应商页面仅单一商品图 | **无证据证明存在差异，也无证据证明不存在** |
| 5 | IMG2-R2 移除印记后是否仍真实反映实际商品 | 若实际批次头带**无** DUKA，则移除正确；若实际批次**有** DUKA，则移除后不再真实反映商品 | **UNVERIFIED（无法判定）** |

---

## 2. 只读证据来源

- 生产库（只读 SELECT，经 GitHub Actions SSH 诊断运行 `diag-mh1-r2.yml`，run id `52856235555`）：
  - `products` 表列名清单（见 §3）。
  - 两条 MH1 相关记录（见 §3）。
  - 相关表清单：存在 `b2b_receipts`、`shipment_records`、`supplier_ai_evaluations`、`supplier_pattern_runs`、`supplier_profiles`、`suppliers`；**不存在** `goods_receipts`、`goods_receipt_items`、`inventory_movements`。
- 仓库：`deliver/marketing/B2C-ORGANIC-PILOT-001/release-gate/asset_rights_register.csv`、`asset-claim-evidence-001/unresolved_owner_decisions.md` 等。

---

## 3. 关键发现：生产库存在两条 MH1 记录

| id | sku | name | source | status | source_offer_id | mastered_at | mastered_by | mastered_trace_id |
|---|---|---|---|---|---|---|---|---|
| `b8ce74f1-b805-4c2c-9e07-9ac524738e0b` | `NTO-964465929482` | `nuotao Duke MH1 Rechargeable Headlamp - Ultra-Bright Multifu…` | intake | active | 964465929482 | 2026-11-07 02:07:47 | admin | `cc9378be3d1e4f958d4b036ef930828d` |
| `61ddc3e7-a810-4ae3-a65d-c0e703e387de` | `NT-964465929482` | `Nuotao MH1 Rechargeable LED Headlamp - 8+2 Modes, Gesture Co…` | woocommerce | active | (null) | (null) | (null) | (null) |

**关键事实**：

1. **两条记录名称不同**：intake 记录名为「nuotao **Duke** MH1 … Ultra-Bright Multifu…」（含 Duke 字样），WooCommerce 记录名为「Nuotao MH1 … 8+2 Modes, Gesture Co…」（线上实际商品名，无 Duke）。
2. **intake 记录已被标记 mastered**（`mastered_at` / `mastered_by=admin` / `mastered_trace_id` 有值），说明它曾通过审批晋升为 Product Master；WooCommerce 记录来自线上同步（无 mastered 记录）。
3. **该 intake 记录 meta 键**：`media, price, images, analysis, currency, activated_at, retail_price, __prev_images, localizations, regular_price, activated_from, woocommerce_id, woocommerce_slug, content_updated_at, listing_published_at, listing_published_by, listing_published_price`。
   - 其中 `analysis` 为内部分析对象；**未发现 batch / lot / supplier / shipment / lead / moq 相关键**。
   - 其 `media.images` 指向 `cbu01.alicdn.com`（1688 供应商图床，O1CN01… 系列），即供应商详情图。
4. **WooCommerce 记录 meta 键**：`media, price, sale_price, total_sales, manage_stock, product_type, rating_count, stock_status, regular_price, average_rating, stock_quantity, woocommerce_id, woocommerce_slug, woocommerce_status`；`attributes` = `{"Configuration": ["Single Headlamp","Dual Headlamp Set (2 Lamps + Charging Dock)"]}`。
5. **库存快照**：`inventory_snapshots` 表存在（列：id, workspace_id, product_id, location, quantity, reserved, available, in_transit, trace_id, created_at, updated_at, snapshot_time, reorder_point），但查询按 MH1 两个 product_id 过滤返回空（待 §4 二次确认）。
6. **无批次/收货/移动表**：`goods_receipts`、`goods_receipt_items`、`inventory_movements` 不存在 → 系统里**没有批次维度的收货与库存移动记录**。

---

## 4. 二次只读确认（PR #151 已运行，run id `52861805229`）

实际结果（生产库只读查询）：

| 查询项 | 实际返回 |
|---|---|
| intake 记录 `description` | 含「built-in lithium battery supports **USB charging** for long, durable runtime」，**不含 Fast Charging**；含「Three lighting modes」「stepless focusing」「IPX4 water resistance」「dual side-light assist」 |
| `provenance` / `source_snapshot` | 均为 `(null)` |
| `meta` 中 batch/supplier/shipment/lead/moq 键 | **0 个** |
| `meta.analysis` 子键 | `captured_at`、`ai_recognition`、`product_report`（无批次信息） |
| `inventory_snapshots` 按两条 MH1 product_id 过滤 | 仅 `61ddc3e7-a810-4ae3-a65d-c0e703e387de` 一行：location `cn`、quantity `99`、reserved `0`、available `99`、in_transit `0`、snapshot_time `2026-12-30 23:19:18.05971+00`（即 2026-12-31 07:19 +08）；`b8ce74f1…`（intake）**无库存快照** |
| `inventory_snapshots` product_id 覆盖 top10 | 各 product_id 均仅 1 行；MH1 woocommerce 记录在其中 |
| `suppliers` 总数 | **0**（无任何供应商记录） |
| MH1 相关供应商 | 无（表为空） |
| `shipment_records` 总数 | **0** |
| `purchase_orders` / `purchase_order_items` 表 | **存在**（但未查内容，见下） |
| `b2b_orders` 总数 | **0** |
| 含 `batch` 的列 | **0 个** |
| 订单项表 | `b2b_order_items`、`order_items`、`purchase_order_items` 存在 |

> 二次确认的额外事实：`suppliers` 表为空、`shipment_records` 为空、`b2b_orders` 为空、无任何 `batch` 列。系统内**不存在**任何可用于证明批次/头带版本的记录。

---

## 5. 结论

- **IMG2-R2 维持 `HOLD_BATCH_IDENTITY`**。
- 五项问题均**无法给出肯定答案**；系统内**不存在**可用于证明「实际销售批次无 DUKA 印刷」的批次记录、收货记录、发货照片或供应商确认。
- **不得用 AI 生成图片证明实际交付批次的结构**；IMG2-R2 本身是 AI 生成图，不能作为批次证据。
- 若要解除 HOLD，需至少满足其一：
  1. 供应商书面确认当前销售批次的头带无 DUKA 印刷（或说明批次差异）；
  2. 实际发货批次实物照片（带批次标识/采购单号）可证明头带样式；
  3. 自有实拍（路径 A）替代，直接消除对供应商参考图的依赖。

---

## 6. 未关闭事项

1. 批次记录缺失（系统无批次维度）→ 需业务侧补充批次管理或供应商书面确认。
2. 实际发货照片缺失。
3. 供应商是否对不同批次使用不同头带版本未知。
4. `b8ce74f1…`（intake/mastered）与 `61ddc3e7…`（woocommerce）两条记录的关系与哪条对应线上实际销售，需业务确认。
