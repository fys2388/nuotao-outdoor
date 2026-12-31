# IMG2-R2 批次身份最终判断 v3（R4-B）

- 问题：IMG2-R2 是否可代表当前实际销售库存的 MH1？
- 结论：**`HOLD_BATCH_IDENTITY`（继续 HOLD，不予批准）。**

## 1. 允许核对的五类内容与结果

| # | 核对内容 | 状态 | 依据 |
|---|---|---|---|
| 1 | 当前实际可销售库存的商品 | NOT_AVAILABLE | 无实物样品；inventory_snapshots 仅记录 99/0/99/0（系统数量，非实物核验） |
| 2 | 当前包装及可获取的批次资料 | NOT_AVAILABLE | 无 batch 字段；无包装资料；suppliers=0；shipment_records=0 |
| 3 | 实际头带 DUKA 印记 | NOT_AVAILABLE | 无实物照片 |
| 4 | 供应商批次书面确认 | NOT_AVAILABLE | 未取得 |
| 5 | IMG2-R2 去除 DUKA 后是否与实际销售商品一致 | NOT_DETERMINABLE | 无实物可比对 |

## 2. 判定

- 没有覆盖当前销售范围的可靠证据 → **不予批准**。
- IMG2-R2 保持 `HOLD_BATCH_IDENTITY`，不进入 Approved Asset Set。
- 不尝试修补 IMG2-R2（如去除/添加 DUKA、改结构等）。

## 3. 后续路径

取得实际 MH1 样品并完成 R4-A 的 8 类镜头拍摄后：
- 以**实物照片**作为后续替代素材的依据；
- 不再尝试修补 IMG2-R2；
- 实物照片需经 Owner 最终验收（REAL_PHOTO != AUTOMATIC_OWNER_APPROVAL）。

## 4. 引用

- R3：`../asset-remediation-exec-003-r3/img2_batch_identity_final_report.md`
- R2：`../asset-remediation-exec-003-r2/`（批次报告）
- 本轮证据：`real_capture_asset_register_v2.csv`（全部 NOT_CAPTURED）
