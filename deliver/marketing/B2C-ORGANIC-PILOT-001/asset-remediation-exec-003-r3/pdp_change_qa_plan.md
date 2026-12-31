# PDP 变更后 QA 方案 — EXEC-003-R3

- 任务：`B2C-MH1-ASSET-EXEC-003-R3`
- 适用：仅当未来获得 Owner PRODUCTION-WRITE 授权并执行 PDP 变更后使用。
- 当前状态：**未写入**，QA 尚未执行。

---

## 1. 必检项（变更后立即执行）

| # | 检查 | 通过标准 |
|---|---|---|
| Q1 | 全页 Fast Charging 残留（大小写不敏感，HTML 全文） | 0 处（原 15 处） |
| Q2 | H1 / 面包屑 / 评论空态标题 / Sticky ATC / Cart / Checkout / Analytics item_name | 均显示新名称 `USB Type-C Charging` |
| Q3 | meta description / og:description / twitter:description / JSON-LD Product.description | 均含 `USB Type-C charging`，无 `Type-C fast charging` |
| Q4 | 正文 H3 | `USB Type-C Charging — Reversible and Convenient` |
| Q5 | SEO Title / Short Description / 图片 Alt Text | 未被改动（原样） |
| Q6 | 历史订单快照 / 历史客户评论正文 / 历史分析事件 | 未被修改（抽查） |
| Q7 | 价格 / 库存 | 未变 |
| Q8 | 其他声明（IPX4 / 10m / 79.5g / 1050mAh / 8+2 / Dual control / 45° / dual-slot） | 未被改动 |
| Q9 | 页面可访问性（200 / 无白屏 / 无 5xx） | 通过 |
| Q10 | 结构化数据有效性（JSON-LD 可解析） | 通过 |

## 2. 检查方法

- 重新抓取 PDP HTML（curl / bsk）并做大小写不敏感计数。
- 对比变更前快照（`evidence/` 下的商品 JSON 与 Rank Math 字段原值）。
- 抽查历史订单/评论表（只读 SELECT）确认未变。
- 用 Store API / WooCommerce REST 读取商品 2864 字段确认。

## 3. 判定

- 全部通过 → 记录 QA 结果，进入 Owner 最终验收。
- 任一失败 → 执行 `pdp_rollback_plan.md`。

## 4. 状态

- 本轮**未执行** QA（未写入）；本文件为 QA 计划，供未来写入后使用。
