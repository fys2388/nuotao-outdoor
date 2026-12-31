# PDP 最终生产写入申请 — OPEN-MH1-PDP-CLAIM-01

- 任务：R4-D
- 目标：WooCommerce Product **2864**（Nuotao MH1 Rechargeable LED Headlamp）
- SKU：`NT-964465929482`
- 问题编号：`OPEN-MH1-PDP-CLAIM-01`
- **本轮不执行生产写入。必须先取得 Owner 独立的 PRODUCTION-WRITE 授权。**

---

## 1. 三个源字段（最终锁定）

| # | 源字段 | 现值（R1 快照原文） | 建议新值 |
|---|---|---|---|
| 1 | **WooCommerce Product Name** | `Nuotao MH1 Rechargeable LED Headlamp – 8+2 Modes, Gesture Control, Type-C Fast Charging (Single or Dual Set with Charging Dock)` | `Nuotao MH1 Rechargeable LED Headlamp – 8+2 Modes, Gesture Control, USB Type-C Charging (Single or Dual Set with Charging Dock)` |
| 2 | **Product Description 中的 Fast Charging H3** | `Type-C Fast Charging — Reversible and Convenient` | `USB Type-C Charging — Reversible and Convenient` |
| 3 | **Rank Math Meta Description** | `Rechargeable headlamp with 8+2 light modes, gesture control, Type-C fast charging, IPX4 waterproof. Single lamp or Dual Set with charging dock for camping.` | `Rechargeable headlamp with 8+2 light modes, gesture control, USB Type-C charging, IPX4 waterproof. Single lamp or Dual Set with charging dock for camping.` |

> 说明：原文中「&mdash;」为 HTML 实体，实际渲染为「—」。

## 2. 变更原则

- **仅**将未经批准的 `Fast Charging` 改为 `USB Type-C Charging`，**保留其他已经批准的商品信息**。
- 三个源字段分别出现在变更矩阵中（见 `pdp_source_field_final_map.csv`）。
- 追踪动态 H1、面包屑、Meta、OG、Twitter、JSON-LD（见 S01–S11）。
- 检查购物车、结账及后续新产生的 Analytics item_name（S05 / S06）。
- **不修改**历史订单快照、历史客户评论、历史分析事件。
- **不修改**价格与库存。
- **不修改**其他商品。
- **不借此擅自修改** IPX4、10m、79.5g、1050mAh 等声明。

## 3. 要求提供的证据（写前/写后/回滚）

1. **写前快照**：三个源字段的当前值（含 sha256 记录）
2. **写后 GET 验证**：三个源字段的写后值、渲染结果
3. **缓存检查**：确认 CDN/页面缓存刷新后渲染一致
4. **回滚证据**：按 `pdp_rollback_plan.md` 执行的回滚步骤与验证结果

## 4. 明确排除

| 排除项 | 说明 |
|---|---|
| 图片及图库 | 不触碰 |
| Product Master | 不触碰 |
| 价格、库存、订单 | 不触碰 |
| 历史评论及历史分析事件 | 不触碰 |
| 其他 SKU | 不触碰 |

## 5. 授权状态

- **PRODUCTION-WRITE：未授权（NOT_AUTHORIZED）**
- Owner 需单独确认授权范围（见下）

### 建议的最小生产写入授权范围（供 Owner 确认）

```
建议审批：WooCommerce Product 2864
仅限以下三个源字段：
  - Product Name
  - Product Description 中的 Fast Charging H3
  - Rank Math Meta Description
变更内容：统一改为 USB Type-C Charging
明确排除：图片及图库 / Product Master / 价格、库存、订单 /
        历史评论及历史分析事件 / 其他 SKU
要求：写前快照、写后 GET 验证、缓存检查及回滚证据
```
