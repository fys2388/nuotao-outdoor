# PDP 生产变更申请 — MH1 Fast Charging → USB Type-C Charging（EXEC-003-R3）

- 申请类型：**PDP PRODUCTION CHANGE REQUEST PREPARATION**（准备，非写入）
- 商品：WooCommerce 商品 ID **2864**（Nuotao MH1 Rechargeable LED Headlamp）
- 任务：`B2C-MH1-ASSET-EXEC-003-R3`
- 授权状态：**APPROVED TO SUBMIT FOR CHANGE APPROVAL（批准提交变更审批）；NOT APPROVED FOR PRODUCTION WRITE（不批准生产写入）**
- 任何实际写入必须取得**单独的 Owner PRODUCTION-WRITE 授权**。
- 执行日期：2026-12-31

---

## 1. 变更原因

线上 PDP 快照（R1 归档 `pdp_2864.html`）中 "Fast Charging" 出现 15 处（大小写不敏感）。该表述无独立实测证据支持，仅供应商规格层面；按内容治理原则统一为 **USB Type-C Charging**（事实性表述，可被供应商规格与商品事实支持）。

---

## 2. 修订原则

- 原：`Type-C Fast Charging` → 新：`USB Type-C Charging`。
- 按源字段归并，**不逐处覆盖**：改商品名（WooCommerce product name）一处，同步 H1、面包屑、评论空态标题、sticky ATC、购物车/结账、analytics item_name；改 Rank Math 页面 description 一处，同步 meta description / og:description / twitter:description / JSON-LD Product.description。

---

## 3. 建议文案（源字段级）

| 源字段 | 建议值 |
|---|---|
| WooCommerce Product Name | `Nuotao MH1 Rechargeable LED Headlamp – 8+2 Modes, Gesture Control, USB Type-C Charging (Single or Dual Set with Charging Dock)` |
| 正文 H3 | `USB Type-C Charging — Reversible and Convenient` |
| Rank Math Meta Description | `Rechargeable headlamp with 8+2 light modes, gesture control, USB Type-C charging, IPX4 waterproof. Single lamp or Dual Set with charging dock for camping.` |

## 4. 涉及范围（12 类表面）

WooCommerce Product Name / 商品正文 / Rank Math Meta Description / Open Graph / Twitter Description / JSON-LD / Breadcrumb / H1 / Sticky Add to Cart / Cart & Checkout 动态展示 / 评论及 RSS 中由商品名称动态生成的展示标题 / Analytics 新产生的 item_name。

## 5. 明确禁止

- 修改历史订单快照、历史客户评论正文、篡改历史分析事件。
- 修改价格和库存。
- 擅自修改 IPX4、10m、79.5g 等其他声明。
- 扩大到其他商品 / SKU。

## 6. 交付物

- `pdp_source_to_surface_map.csv`（源字段 → 表面映射）
- `pdp_before_after_diff.csv`（逐项 before/after）
- `pdp_rollback_plan.md`（回滚方案）
- `pdp_change_qa_plan.md`（变更后 QA 方案）

## 7. 状态

- 生产写入：**NOT_WRITTEN**
- 线上 Listing：**未修改**
- 本轮只读证据 + 审批包准备，未触达生产。
