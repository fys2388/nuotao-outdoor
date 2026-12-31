# R5-D PDP 回滚执行检查清单 — Product 2864

- 日期：2026-12-31
- 目标：WooCommerce Product ID 2864
- 授权：PDP CHANGE READINESS（只读）。**本轮未执行任何写入或回滚。**

## 1. 写前快照（必须保存，脱敏）

| 项 | 方法 |
|---|---|
| 三字段原值 | WooCommerce REST API GET `/wp-json/wc/v3/products/2864`（已认证）→ 保存脱敏 JSON |
| 原值 SHA-256 | 对三字段原值分别计算，记录于变更记录 |
| Product Slug | `rechargeable-headlamp-mh1`（保持不变） |
| 其他商品确认 | 仅操作 2864，不涉及其他 SKU |

## 2. 写后验证

1. GET 三个源字段，确认等于目标值
2. 抓取 PDP HTML，确认 `Fast Charging` 残留 = 0（原 15 处）
3. 缓存验证：刷新页面缓存 / CDN 后渲染一致
4. 确认 slug 未变、其他字段未变

## 3. 回滚触发条件

- 写后 GET 任一字段 ≠ 目标值
- Fast Charging 残留 ≠ 0
- 页面渲染异常
- 其他字段被意外修改
- 其他 SKU 受影响

## 4. 回滚步骤

1. 用写前快照的三字段原值，通过 WooCommerce REST API 逐个字段 PUT 回 2864
2. 回滚后 GET 验证三字段 = 原值
3. 抓取 HTML 确认页面渲染恢复
4. 记录回滚原因、时间、验证结果

## 5. 回滚证据

- 写前快照文件（脱敏）
- 回滚操作记录（字段、时间、结果）
- 回滚后 GET 验证
- 回滚后 HTML 复核

## 6. 明确排除

- 不触碰图片及图库
- 不触碰 Product Master
- 不触碰价格/库存/订单
- 不触碰历史评论/历史分析事件
- 不触碰其他 SKU

## 7. 当前状态

**PRODUCTION-WRITE：NOT_AUTHORIZED。** 回滚方案已准备，但本轮未执行任何写入。
