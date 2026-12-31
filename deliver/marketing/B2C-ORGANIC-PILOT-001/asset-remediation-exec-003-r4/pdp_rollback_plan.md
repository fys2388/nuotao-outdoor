# PDP Fast Charging 变更回滚方案 — OPEN-MH1-PDP-CLAIM-01

- 目标：WooCommerce Product **2864**
- 本轮状态：**未写入**（PRODUCTION-WRITE 未授权），本方案为生产写入获批后使用。

## 1. 回滚触发条件

出现以下任一情况立即回滚：
1. 写后 GET 验证发现三个源字段与预期新值不一致；
2. 缓存检查发现页面渲染与新值不一致（如仍有 Fast Charging 残留）；
3. 发现误改了排除项（价格/库存/其他 SKU/历史数据/图片）；
4. 任何线上页面异常（404、结构破坏、渲染错误）。

## 2. 回滚前快照

写前必须保存三个源字段的完整当前值并记录 sha256：

| 字段 | 写前值 | sha256 |
|---|---|---|
| WooCommerce Product Name | `Nuotao MH1 Rechargeable LED Headlamp – 8+2 Modes, Gesture Control, Type-C Fast Charging (Single or Dual Set with Charging Dock)` | （写入时记录） |
| 正文 H3 | `Type-C Fast Charging — Reversible and Convenient` | （写入时记录） |
| Rank Math Meta Description | `Rechargeable headlamp with 8+2 light modes, gesture control, Type-C fast charging, IPX4 waterproof. Single lamp or Dual Set with charging dock for camping.` | （写入时记录） |

## 3. 回滚步骤

1. 用变更前快照恢复 `products.name`（WooCommerce product name）为原值。
2. 用变更前快照恢复正文 H3 为 `Type-C Fast Charging — Reversible and Convenient`。
3. 用变更前快照恢复 Rank Math Meta Description 为原值。
4. 清缓存并 GET 验证三字段恢复为原值。
5. 重新抓取 PDP HTML，确认 Fast Charging 恢复为 15 处（与变更前一致）。

## 4. 回滚验证

- `sha256` 对比变更前快照与回滚后快照关键字段一致。
- 页面渲染确认 H1/面包屑/Meta/OG/Twitter/JSON-LD 恢复。
- 确认未触碰排除项。

## 5. 不变项（任何情况下不得修改，因此无回滚需求）

- 历史订单快照、历史评论正文、历史分析事件：**从未改动**，无回滚需求。
- 图片及图库、Product Master、价格、库存、订单、其他 SKU：**从未改动**。

## 6. 回滚证据归档

- 回滚后保存三字段值、sha256、页面快照（脱敏，不含任何密钥）、验证日志。
- 归档至本目录 `evidence/` 并更新 `evidence_source_map.csv` 与清单。
