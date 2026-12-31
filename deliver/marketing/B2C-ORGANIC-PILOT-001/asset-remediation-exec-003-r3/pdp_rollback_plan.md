# PDP 回滚方案 — EXEC-003-R3

- 任务：`B2C-MH1-ASSET-EXEC-003-R3`
- 适用：仅当未来获得 Owner PRODUCTION-WRITE 授权并执行 PDP 变更后使用。
- 当前状态：**未写入**，无回滚需要。

---

## 1. 回滚触发条件

1. 变更后全页 Fast Charging 残留 > 0（应达到 0）。
2. 变更后出现非预期表面被改动（如历史订单、历史评论正文、价格、库存）。
3. 出现任何 5xx / 白屏 / SEO 字段缺失。
4. Owner 要求回滚。

## 2. 回滚前快照

- 变更前保存：WooCommerce 商品 2864 的 name / description / short_description / 价格 / 库存 / 图片 alt（完整 JSON）。
- 保存 Rank Math 页面 description 字段原值。
- 快照存 `evidence/` 并记录 sha256。

## 3. 回滚步骤

1. 用变更前快照恢复 `products.name`（WooCommerce product name）。
2. 恢复 `products.description`（正文 HTML）。
3. 恢复 Rank Math 页面 description 字段。
4. 清缓存（页面缓存 / CDN / Rank Math 缓存）。
5. 重新抓取 PDP HTML，核对：H1 / 面包屑 / 评论标题 / Sticky ATC / Cart / Analytics 均恢复原文；Fast Charging 残留回到 15 处（原始状态）。

## 4. 回滚验证

- `sha256` 对比变更前快照与回滚后快照关键字段一致。
- 重新抓取 HTML，确认 Fast Charging 出现 15 处（原始计数）。
- 记录回滚时间、执行人、验证结果。

## 5. 不可回滚项

- 历史订单快照、历史评论正文、历史分析事件：**任何情况下不得修改**，因此无回滚需求（从未改动）。
- 已生成的新 Analytics 事件（新 item_name）：不可回滚，属预期（新事件自然生效）。
