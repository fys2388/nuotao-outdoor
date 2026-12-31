# Agnes AI 历史数据处理核查记录 — OPEN-AGNES-DATA-USE-INCIDENT-001

- 任务：R4-C（P0）
- 本轮性质：**只读文件调查**。未向 Agnes 发送任何询问，未上传任何供应商图片，未调用 AI 生图 API。
- 结论：**调查 OPEN**。`POTENTIAL_UNAUTHORIZED_THIRD_PARTY_PROCESSING` / `DATA_USE_UNRESOLVED`。**不得声称已经发生模型训练，也不得声称没有发生。**

---

## 1. 已知事实（来自 EXEC-003 历史记录）

| 事实 | 内容 |
|---|---|
| d03 已作为 image-to-image 输入 | 是（EXEC-003 中用于 IMG4-R3 生成） |
| 原始 Nuotao 授权 | **prompt-only**（d03 作输入属 SCOPE_DEVIATION） |
| Agnes API 计划类型 | **未记录** |
| 当时是否退出模型改进使用 | **未记录** |
| 实际数据保留及模型训练情况 | **UNKNOWN** |

## 2. 历史账户及 API 计划（本仓库内无法确认，必须向 Agnes 书面核实）

| 调查项 | 状态 | 说明 |
|---|---|---|
| 生成时间 / task_id / API 使用记录 / 账户账单 / Key ID | NOT_AVAILABLE | 仓库内无 Agnes 账户账单或 API 使用记录；历史调用记录仅含 prompt 与输出图 |
| Free API / Paid Token Plan / Enterprise | UNKNOWN | 无记录 |
| 是否存在适用的专门订单或数据处理协议（DPA） | UNKNOWN | 无记录 |
| 当时的模型改进退出设置 | UNKNOWN | 无记录 |
| API Key 明文 | **禁止写入报告** | 已遵守 |

## 3. 隐私政策与服务条款冲突（需 Agnes 书面解释）

需重点核对并请 Agnes 明确：

| 文件条款 | 内容要点 | 待澄清问题 |
|---|---|---|
| Privacy Policy §3.1 | （需向 Agnes 索取原文，本轮未取得该节） | 该节对数据使用/共享的规定 |
| Privacy Policy §4.3 | （需向 Agnes 索取原文） | 该节对第三方共享/披露的规定 |
| Privacy Policy §10 | 数据保留：在提供服务、遵守协议、维护安全与履行指示所必需期间保留（R3 已提取） | 对 d03 的保留期限 |
| Terms of Service §8.2 | （需向 Agnes 索取原文） | **付费计划是否受 §8.2 的模型改进许可约束** |
| Terms of Service §8.3 | （需向 Agnes 索取原文） | 相关内容 |
| Terms of Service §8.4 | （需向 Agnes 索取原文） | 相关内容 |

**请 Agnes 明确书面解释：**
1. 付费计划是否受到 ToS §8.2 的模型改进许可约束。
2. 哪一份文件优先（隐私政策 vs 服务条款 vs 专门 DPA）。
3. 当前 API 账户适用哪种数据使用规则。
4. 是否有独立的退出模型改进设置。

## 4. 对 d03 图片的实际处理（需向 Agnes 核实）

| 核实项 | 状态 |
|---|---|
| 图片是否被存储 | UNKNOWN |
| 是否被用于模型训练或微调 | UNKNOWN |
| 是否用于质量评估或人工审核 | UNKNOWN |
| 是否交由其他服务商处理 | UNKNOWN |
| 处理及保存的具体时间 | UNKNOWN |
| 是否仍保留输入图和输出图 | UNKNOWN |
| 是否可以删除相关保留数据 | UNKNOWN |
| 如果已被用于训练，有什么可行的补救措施 | UNKNOWN |

## 5. 服务商身份（需 Agnes 提供）

| 项目 | 状态 |
|---|---|
| 实际签约法律主体全称 | **未披露**（条款第 23 条仅「公司：Agnes AI；support@agnes-ai.com」） |
| 企业注册地及注册编号 | UNKNOWN |
| 经营地址 | UNKNOWN |
| 数据处理主体 | UNKNOWN |
| 底层模型研发及运营主体 | UNKNOWN |
| 数据处理地区 | UNKNOWN |
| 子处理商清单 | UNKNOWN |
| AI Article 50(2) 标记与检测能力 | UNVERIFIED |

## 6. 本轮不做的动作（授权限制）

- 不发送任何询问（仅准备草稿，见 `agnes_provider_inquiry_draft.md`）
- 不上传供应商图片
- 不调用 AI 生图 API
- 不修改任何生产数据

## 7. 状态

- `OPEN-AGNES-DATA-USE-INCIDENT-001`
- `POTENTIAL_UNAUTHORIZED_THIRD_PARTY_PROCESSING`
- `DATA_USE_UNRESOLVED`
