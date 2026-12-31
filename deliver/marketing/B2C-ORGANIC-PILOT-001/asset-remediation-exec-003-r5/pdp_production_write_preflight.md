# R5-D PDP 生产写入预检 — WooCommerce Product ID 2864

- 日期：2026-12-31
- 授权：PDP CHANGE READINESS（只读预检）。**本轮未执行任何生产写入。**
- 目标：仅 WooCommerce Product ID 2864 的三个源字段。

## 1. 变更范围（三源字段）

| 源字段 | 当前值 | 目标值 |
|---|---|---|
| Product Name | `Nuotao MH1 Rechargeable LED Headlamp – 8+2 Modes, Gesture Control, Type-C Fast Charging (Single or Dual Set with Charging Dock)` | 将 `Type-C Fast Charging` 替换为 `USB Type-C Charging` |
| Description H3 | `Type-C Fast Charging — Reversible and Convenient` | `USB Type-C Charging — Reversible and Convenient` |
| Rank Math Meta Description | `Rechargeable headlamp with 8+2 light modes, gesture control, Type-C fast charging, IPX4 waterproof. Single lamp or Dual Set with charging dock for camping.` | 将 `Type-C fast charging` 替换为 `USB Type-C charging` |

**仅替换 Fast Charging → USB Type-C Charging。不得额外改写其他商品声明。**

## 2. 变更前必须完成（R5-D 要求）

1. **获取三个源字段原值** — 通过 WooCommerce REST API GET `/wp-json/wc/v3/products/2864`（已认证）。
2. **保存脱敏写前快照** — 保存为证据文件，凭证值已脱敏（不写入报告）。
3. **固定三个字段的变更前后 Diff** — 见 `pdp_final_source_field_diff.csv`。
4. **保留 Product Slug** — 写入时不修改 `slug` 字段。
5. **确认不涉及其他商品** — 仅操作 ID 2864。
6. **明确 Rank Math 其他声明不在本次变更范围** — 仅改 Meta Description，不改 Title、不改其他 SEO 字段。

## 3. 写后验证

1. 写后 GET 验证三个字段已更新。
2. 抓取 PDP 页面 HTML，确认无 `Fast Charging` 残留（原 15 处）。
3. 缓存验证：检查页面缓存/CDN 是否已刷新。
4. 回滚测试方案：见 `pdp_rollback_execution_checklist.md`。

## 4. 特别要求（R5-D）

- **Meta Description 中 IPX4 等供应商声明维持原有证据分类，不得标记为 VERIFIED。**
- 只进行精准替换，不得额外改写其他商品声明。

## 5. 本轮不做的动作

- 未执行任何生产写入
- 未修改 WooCommerce
- 未修改 Product Master
- 未扩大到其他 SKU

## 6. 授权状态

**PRODUCTION-WRITE：NOT_AUTHORIZED。** 需 Owner 独立授权后方可执行。
