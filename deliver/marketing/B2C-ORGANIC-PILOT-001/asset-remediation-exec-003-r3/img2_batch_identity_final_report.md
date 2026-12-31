# IMG2-R2 批次一致性最终报告 — EXEC-003-R3

- 任务：`B2C-MH1-ASSET-EXEC-003-R3`
- 授权：READ-ONLY EVIDENCE
- 状态：**IMG2-R2 维持 HOLD_BATCH_IDENTITY（不批准使用）**
- 依据：R2 只读核验（run 52861805229）+ R3 只读确认
- 执行日期：2026-12-31

---

## 1. 核心结论

**无法证明 IMG2-R2 去除 DUKA 后仍反映实际商品 → 不批准使用。**

R2 只读核验已确认：系统内无批次记录、无发货照片、无供应商确认（`suppliers` 表为空、`shipment_records` 为空、无 `batch` 列、`goods_receipts`/`inventory_movements` 表不存在）。`inventory_snapshots` 仅一条 MH1 行（61ddc3e7…，cn / 99 / 0 / 99 / 0）。

---

## 2. R3-C 只允许取得的四类证据

| # | 证据 | 是否取得 | 说明 |
|---|---|---|---|
| 1 | 当前销售商品的实际样品 | 未取得 | 需业务侧提供实物样品 |
| 2 | 供应商对应批次的书面确认 | 未取得 | 供应商无任何书面回复 |
| 3 | 商品包装及批次信息 | 未取得 | 系统内无批次维度 |
| 4 | 实际头带 DUKA 印记照片 | 未取得 | 无实物照片 |

---

## 3. 判定规则

- 若上述四类证据任一闭环，可重新评估是否解除 HOLD；在此之前 **IMG2-R2 不批准使用**。
- **不得将 Owner 声明替代实际批次证据**（OWNER_ATTESTED != THIRD_PARTY_RIGHTS_VERIFIED）。
- **不得用 AI 生成图片证明实际交付批次结构**。
- 解除条件（沿用 R2）：供应商书面确认头带无 DUKA / 实际发货批次实物照片 / 自有实拍替代。

---

## 4. 当前状态

| 资产 | 状态 |
|---|---|
| IMG2-R2 | HOLD_BATCH_IDENTITY |
| IMG4-R3 | QUARANTINED_SCOPE_DEVIATION |
| IMG4-R2c | REJECTED |
| IMG6 | HOLD |
| IMG7 | QUARANTINED |
| IMG1 / IMG3 | EXISTING_PASS（待 Owner 最终批准） |

**生产门禁：PRODUCTION HOLD。**

---

## 5. 未关闭事项

1. 实际样品未取得。
2. 供应商批次书面确认未取得。
3. 包装/批次信息未取得。
4. DUKA 印记实物照片未取得。
