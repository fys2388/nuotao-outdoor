# AI 提供方责任与欧盟 AI 标记评估 — EXEC-003-R2

- 任务：`B2C-MH1-ASSET-EXEC-003-R2`
- 授权：READ-ONLY + EVIDENCE CORRECTION + DESIGN + APPROVAL PREPARATION
- 本轮不调用任何生成 API，不修改任何生产内容。
- 结论摘要：**Agnes AI 的法律实体与标记能力均未取得可核验证据；EU AI 标记状态维持 UNVERIFIED，不可作为发布依据。**

---

## 1. Agnes AI 实际运营主体

| 项目 | 已查到的内容 | 来源 | 状态 |
|---|---|---|---|
| 服务品牌 | Agnes AI | wiki.agnes-ai.cn 文档、agnes-ai.cn 官网 | 已确认存在 |
| 运营主体（法律实体全称） | 条款第 23 条只写「公司：Agnes AI；邮箱：support@agnes-ai.com」 | wiki.agnes-ai.cn/zh-Hans/docs/terms-of-service | **未披露**（无法核验为某个具体注册公司） |
| 文档托管 | Mintlify 托管（文档站） | 页面结构 | 已观察 |
| 条款生效日 | [2026年4月1日]（原文带方括号，未最终确认） | 条款页 | 存疑 |
| 隐私政策 | 生效 [2026年4月1日]，更新 2026-07-09；含「AI 数据使用（重要）」章节 | 隐私政策页 | 正文实质承诺未提取到 |
| 品牌自述 | 百度百科/官网称「爱思科技」「爱思人工智能科技有限公司」 | 第三方来源（非服务商条款） | **非法律实体证明**，不可作为责任主体依据 |

**结论**：服务商法律主体未披露出境，无法建立「谁对生成内容与标记负责」的责任链。该结论同时影响数据合规（跨境/留存/训练用途）与 EU AI 披露评估。

---

## 2. 底层模型提供方

| 项目 | 内容 | 状态 |
|---|---|---|
| 使用的模型名 | `agnes-image-2.5-flash` | 已确认（meta 记录） |
| 底层模型提供方 | 文档自述为 Agnes 自研（Agnes Image 2.5 Flash）；**未取得独立第三方证据** | UNVERIFIED |
| 模型版本号 | UNSPECIFIED（只有模型名，无版本号） | UNVERIFIED |
| 服务端点 | `POST https://api.agnes-ai.cn/v1/images/generations` | 已观察 |

**结论**：底层模型提供方与版本均无法独立核验；不得在对外材料中声称「某家模型出品」。

---

## 3. EU AI Act Article 50(2) — 提供方标记义务

- **条款内容（按 ChatGPT 引用）**：生成式 AI 提供方须确保合成内容可被机器读取方式标记（机器可读标记 + 可检测）。
- **现状**：Agnes 条款与文档中「C2PA」出现 0 次、「水印」2 次、「元数据」2 次；未取得其关于 Article 50(2) 的合规承诺或技术说明。
- **判定**：`marking_capability_and_detectability = UNVERIFIED`；`provider_capability_requested = UNVERIFIED`。
- **不得以「PNG 无 AI 元数据字段」代替标记检测**：PNG 文件本身没有 AI 披露字段，不等于提供方未做机器可读标记；需服务商说明或专用检测。

---

## 4. EU AI Act Article 50(4) — 逐图判断（Deepfake / 误导风险）

- 逐图判断原则：若 AI 生成内容可能让消费者误认为真实拍摄的商品/人物/场景，则需额外披露。
- **IMG2-R2**：AI 生成的产品图（真实产品参考 img2.png → 生成）→ 可能被当成实拍产品图 → `POSSIBLE`，需披露。
- **IMG4-R3**：AI 生成的佩戴场景（d03 i2i）→ 逼真佩戴场景 → `POSSIBLE`，需披露；且当前 QUARANTINED，不发布。
- **IMG4-R2c**：已 REJECTED（产品不符），不进入评估。
- **IMG1 / IMG3**：EXISTING PASS（既有实拍/既有素材），非 AI 生成 → N/A。
- **IMG6 / IMG7**：HOLD / QUARANTINED → 未发布，不进入披露实施。

**判定**：IMG2-R2、IMG4-R3 的 `consumer_visible_disclosure_required = REQUIRED`（若将来发布）。

---

## 5. 最终 PNG 是否保留机器可读标记

- 已检查：两张最终 PNG（IMG2-R2-final-1600、IMG4-R3-final-1600）均**无 AI 披露字段**（PNG 无 AI 元数据字段）。
- 但这是**文件格式层面**的观察，**不等于**服务商未在生成时嵌入其他机器可读标记（需专用检测）。
- `marking_capability_and_detectability = UNVERIFIED`。

---

## 6. 消费者可见披露的适用性与实现方式

- **适用性**：若发布 IMG2-R2（AI 生成产品图）或任何 AI 生成佩戴场景，需消费者可见披露。
- **实现方式**：`publish_time_overlay_bottom`（发布时在图底部叠加可见披露文字，如 "AI-generated image"）；`dsm_visibility_status = REQUIRED`。
- **当前状态**：`eu_publish_gate_status = HOLD`（IMG2-R2 provenance/disclosure 未闭环；IMG4-R3 隔离）。
- **执行边界**：本轮不实施任何披露叠加（未发布），只记录要求。

---

## 7. 未关闭事项

1. Agnes AI 法律主体未披露 → 无法建立责任链。
2. 底层模型提供方与版本无法独立核验。
3. Article 50(2) 标记能力未取得服务商说明。
4. Article 50(4) 逐图判断已给出，但披露实施需发布前完成。
5. 服务商数据处理条款（训练/留存）未取得实质承诺。
