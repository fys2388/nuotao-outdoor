# R5-C Agnes 历史数据处理最终调查 — OPEN-AGNES-DATA-USE-INCIDENT-001

- 日期：2026-12-31
- 授权：READ-ONLY + THIRD-PARTY DATA USE INVESTIGATION（R5-C）
- 结论：**调查仍为 OPEN**。`POTENTIAL_UNAUTHORIZED_THIRD_PARTY_PROCESSING` / `DATA_USE_UNRESOLVED`。
- **本轮未向 Agnes 发送任何询问，未上传任何图片，未调用任何 AI 生图 API。**

## 1. 已确认事实（来自 EXEC-003 历史记录，R4 已核实）

| 事实 | 内容 |
|---|---|
| d03 已作为 image-to-image 输入 | 是（EXEC-003 中用于 IMG4-R3 生成） |
| 原始 Nuotao 授权 | **prompt-only**（d03 作输入属 SCOPE_DEVIATION） |
| Agnes API 计划类型 | **未记录** |
| 当时是否退出模型改进使用 | **未记录** |
| 实际数据保留及模型训练情况 | **UNKNOWN** |

## 2. 本轮新增调查（R5-C 要求的重点项）

| 调查项 | 状态 | 依据 |
|---|---|---|
| EXEC-003 实际 API 计划 | **UNKNOWN** | 仓库内无账户账单/API 使用记录 |
| 2026-12-30 适用的账户及合同条款 | **UNKNOWN** | 需 Agnes 书面提供当时版本 |
| 当时模型改进退出设置 | **UNKNOWN** | 无记录 |
| Privacy Policy 与 ToS §8.2 的优先关系 | **UNKNOWN** | 条款文本在 R3 已抓取，但冲突解释需 Agnes 书面确认 |
| d03 是否被存储 | **UNKNOWN** | 需 Agnes 答复 |
| 是否用于训练/微调/人工审核/质量评估 | **UNKNOWN** | 需 Agnes 答复 |
| 数据保存位置及保留期限 | **UNKNOWN** | 需 Agnes 答复 |
| 删除与限制后续处理的实际方式 | **UNKNOWN** | 需 Agnes 答复 |
| 实际签约法律实体 | **未披露** | 条款仅载「Agnes AI；support@agnes-ai.com」 |
| 底层模型提供方及子处理商 | **UNKNOWN** | 需 Agnes 答复 |

## 3. 四类事实的区分（R5-C 要求）

### 3.1 已验证事实（本仓库内可验证）

- d03 曾作为 image-to-image 输入（EXEC-003 执行记录）
- 原始授权为 prompt-only
- API 计划类型、退出设置均未在仓库中记录

### 3.2 Agnes 官方条款（R3 已抓取，文本存于 R3/R4 调查文件）

- Privacy Policy §10：数据保留期为「提供服务、遵守协议、维护安全与履行指示所必需期间」
- ToS §8.2/§8.3/§8.4：模型改进许可相关条款（**具体适用性需 Agnes 解释**）

### 3.3 DSH 推断（明确标注为推断）

- 推断：若账户为 Free 计划，按多数服务商惯例，输入数据可能被用于模型改进——**此为推断，非事实，需 Agnes 确认**。
- 推断：若已退出模型改进，则数据不应被用于训练——**需 Agnes 确认实际设置**。

### 3.4 未得到确认的事项

- 上述全部 UNKNOWN 项。

## 4. 本轮不做的动作

- 不向 Agnes 发送任何询问（询问文本交由 Owner 审批，见 `agnes_provider_inquiry_owner_approval.md`）
- 不上传 d03 或其他供应商图片
- 不调用 AI 生图 API
- 不声称"已训练"或"未训练"

## 5. 下一步（需 Owner 批准后执行）

1. Owner 批准 `agnes_provider_inquiry_owner_approval.md` 中的询问文本。
2. 发送脱敏询问（不含图片、不含密钥、仅任务 ID/日期/模型名）。
3. 收到 Agnes 书面答复后更新本调查。

**当前状态：PRODUCTION HOLD；调查 OPEN。**
