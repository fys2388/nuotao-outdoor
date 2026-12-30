# Owner 决策报告 — EXEC-003-R2（OWNER DECISION & CONTENT GOVERNANCE）

- 任务：`B2C-MH1-ASSET-EXEC-003-R2`
- 授权：READ-ONLY + EVIDENCE CORRECTION + DESIGN + APPROVAL PREPARATION
- 本轮不调用生成 API、不修改生产内容；只准备决策与审批材料。
- 执行日期：2026-12-31

---

## 1. 本轮结论（一句话）

**七项 MH1 资产全部不得发布**；IMG4-R3 需 Owner 就「d03 输入授权」与「长期替代路径」做决定；Fast Charging 文案修复需进入生产变更审批；欧盟 AI 标记与责任主体核验为 UNVERIFIED，发布门槛保持 HOLD。

---

## 2. 需要 Owner 决定的 3 项

### 决策 1：IMG4-R3 的 d03 输入授权（R2-A）

- **事实**：EXEC-003 实际把供应商参考图 d03（sha256 `9309244ede5bb57ca3388fccee72cb5eb2fbf44c9225b71d967378a5af7b56e4`）上传给第三方 AI 服务 Agnes AI 做图生图，且生成内容偏离了授权的 scoped edit（结构证据 PARTIAL、构图未达 1/3 目标）。此为 **SCOPE_DEVIATION**。
- **待决**：Owner 是否授权该具体用途（把 d03 上传第三方 AI 服务、用于衍生编辑）？
- **建议**：**不授权**（推荐）。理由：供应商图片的衍生编辑权与向外部 AI 服务提供图片的权利均无证据（OWNER_ATTESTED != THIRD_PARTY_RIGHTS_VERIFIED），且生成结果已证明不可控（三次结构不一致）。
- **若决定继续**：须先取得供应商书面允许（衍生编辑 + 外部 AI 处理），并完成服务商数据处理条款核验；否则不得再次上传。

### 决策 2：IMG4 长期方案（R2-B）

- **三种路径**（本轮不生成不编辑）：
  - **A 自有实物拍摄**（推荐）：用真实 MH1 头灯拍佩戴场景（自有模特/手部+头灯）。无需 AI 生成，天然满足真实性与结构一致性；成本为一次拍摄。
  - **B 授权模特场景照 + 真实 MH1 产品照精确合成**：需取得模特肖像授权与真实产品照片；合成可控但仍需披露。
  - **C 取得完整未裁切真实结构照片后再提交新生成申请**：周期长、且仍需生成审批；不推荐。
- **建议**：**A > B > C**；**没有可靠实物参考时宁可不发布 IMG4**。
- **待决**：Owner 选择哪条路径（或暂缓 IMG4）。

### 决策 3：Fast Charging 文案修复提交生产变更审批（R2-D）

- **事实**：线上 PDP 仍出现 "Fast Charging"（H1/商品名/正文 H3/评论标题等 15 处），无独立证据支持。
- **本轮只准备**：`pdp_copy_change_matrix.csv`（17 项字段级变更表）+ `pdp_claim_substantiation_matrix.csv`（10 项声明）。
- **建议**：统一为 **USB Type-C Charging**；改商品名一处可同步 H1/面包屑/评论标题/sticky ATC/cart/checkout/analytics；meta/og/twitter/JSON-LD description 由 Rank Math 一处改动同步。**历史客户评价与历史订单记录不得篡改**。
- **待决**：是否把该变更提交生产变更审批（本轮不改线上）。

---

## 3. 已确认但不可擅自更改的状态（ChatGPT 裁定）

| 资产 | 状态 |
|---|---|
| IMG1 | EXISTING_PASS（待 Owner 最终批准） |
| IMG2-R2 | **HOLD_BATCH_IDENTITY**（不得发布） |
| IMG3 | EXISTING_PASS（待 Owner 最终批准） |
| IMG4-R2c | REJECTED（产品不符） |
| IMG4-R3 | **QUARANTINED_SCOPE_DEVIATION** |
| IMG6 | HOLD（等待 CE 和制造商资料） |
| IMG7 | QUARANTINED |

**原则**：UNKNOWN != PASS；SCOPE_DEVIATION != APPROVED；SUPPLIER_SPECIFIED != INDEPENDENTLY_TESTED；OWNER_ATTESTED != THIRD_PARTY_RIGHTS_VERIFIED；APPROVED != PUBLISHED。

---

## 4. 证据与限制

- 批次一致性：生产库无批次/收货/库存移动表，MH1 两条记录均无批次信息 → **无批次证据**，IMG2-R2 维持 HOLD。
- 欧盟 AI 标记：Agnes AI 法律主体未披露、标记能力未取得服务商说明 → **UNVERIFIED**，不得以「PNG 无 AI 字段」代替标记检测。
- 声明核验：全部声明维持 SUPPLIER_SPECIFIED；取得 Product Master 审批记录前不得标记字段级 VERIFIED。

---

## 5. 未关闭事项

1. 批次证据缺失（需供应商书面确认或实物照片）。
2. d03 输入授权未决。
3. IMG4 长期路径未决。
4. Fast Charging 生产变更未提交审批。
5. 欧盟 AI 标记与责任主体未闭环。
