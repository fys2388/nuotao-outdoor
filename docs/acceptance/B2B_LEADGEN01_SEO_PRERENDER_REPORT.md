# B2B 公开站 SEO 结构化数据 + 静态预渲染水合（leadgen-01 Phase 1A/1B）— 验收报告

| 项 | 值 |
|---|---|
| 任务 | B2B 公开站获取页 SEO 结构化数据（JSON-LD/canonical/OG/Twitter）+ About/Cooperation 静态预渲染与路由级水合 |
| 分支 | `feature/b2c-b2b-leadgen-01` |
| 状态 | **VERIFIED**（本地已提交 + 类型检查/测试全绿）；**未 push / 未合 main / 未部署**（待 Owner 单独授权） |
| 提交 | `6402e913ede5ece2c4a6bb2dc8bc749d21632e87` — `feat(b2b): 公开站 SEO 结构化数据 + 静态预渲染水合 (leadgen-01 Phase 1A/1B)` |
| 变更规模 | 8 文件，+275 / −11 |
| 测试时间 | 2026-12-01 (GMT+8) |
| 遵循原则 | 仅本地开发与验证；未触生产、未连生产库、未部署、未推送远程 |

---

## 1. 背景与目标

`docs/acceptance/B2B_ACCEPTANCE_REPORT.md` 审计指出 B2B 公开站存在 SEO 短板：**无 canonical / 无 JSON-LD 结构化数据 / 无 SSR 预渲染 / 无 sitemap**。本工作包（Phase 1A + 1B-Static Gate 1）在**不引入 SSR 框架、不改变构建产物语义**的前提下，用客户端注入 + 构建期预渲染补齐前几项，为后续 sitemap 打基础。

---

## 2. 执行内容

### 2.1 Phase 1A — SEO 元数据与结构化数据

- `src/hooks/useSeo.ts`：在既有 title/description/OG 基础上扩展
  - **canonical link**（按当前路由生成，消除 query-string 重复内容）；
  - **OG** `og:url` / `og:type` / `og:site_name`；
  - **Twitter card**（有图 `summary_large_image`，无图 `summary`）；
  - **JSON-LD 注入**：每次路由替换 `script[data-seo-jsonld="true"]`，注入 `{ "@context": "https://schema.org", ... }`。
  - **向后兼容**：新增第 4 个可选 `options` 参数，既有调用点不受影响。
- 三个获取页接入结构化数据（均基于页面既有、已核实文案，**不编造成立年份/工厂规模/认证**）：
  - `About.tsx` → `Organization`（+ 语义 H1 `level={1}`）
  - `Cooperation.tsx` → `ProfessionalService`
  - `RequestQuote.tsx` → `WebPage`

### 2.2 Phase 1B-Static Gate 1 — 静态预渲染与水合

- `src/main.tsx`：路由级水合三模式（构建期**捕获** / 生产 **hydrateRoot** / 回退 **CSR**），**fail-closed**——水合不匹配则安全回退整树渲染，绝不静默错配。
- `src/App.tsx`：`About` / `Cooperation` 改为静态 import（Gate 1），首屏同步渲染以匹配预渲染 HTML；`RequestQuote` 保持 lazy（Gate 2，待后续验收门）。
- `src/auth.tsx`：`loading` 初始态由 `localStorage` 的 token 同步播种，避免无 token 时全屏 Spin 闪烁，保证 `hydrateRoot` 与 tokenless 捕获的 HTML 一致。
  - **如实登记**：该文件偏离 Gate-1 白名单，代码注释已标注「reported to Owner」，本次经 Owner 授权提交。

### 2.3 附带测试修复（同包）

- `src/test/b2b-public.test.tsx`：
  - 新增 3 个 SEO 测试（About/Cooperation/RequestQuote 注入正确的 title / description / canonical / `og:url` 及 `@type` Organization / ProfessionalService / WebPage）；
  - 修复一处**既有的过期选择器**：目录卡片自 `057c7be` 改版后由 antd `<Card>`（`.ant-card`）变为自定义 `<div class="nuotao-cat-card">`，测试仍查 `.ant-card` 导致失败。已更正为 `.nuotao-cat-card`。此为**测试选择器过期，非产品缺陷**（目录渲染正常）。

---

## 3. 证据

### 3.1 类型检查

```
tsc --noEmit  → exit 0（含全部 8 文件）
```

### 3.2 前端测试（vitest）

```
提交前：Test Files 2 passed (2) / Tests 15 passed (15)
提交后（HEAD 6402e91 复跑）：Test Files 2 passed (2) / Tests 15 passed (15)
```

- SEO 工作净增 3 个通过测试（含工作 15 通过 vs 干净 HEAD 11 通过）。
- 既有的目录/RFQ/路由测试全部保持通过。

### 3.3 pre-commit 门禁

提交 `6402e91` 通过全部钩子（**未使用 `--no-verify`**）：
`gitleaks` ✅ / `detect-secrets` ✅ / `refuse .env files` ✅ / `ruff`（无 Python 文件，跳过）/ `ruff-format`（跳过）。

### 3.4 过期选择器根因（git 考古，非猜测）

- 测试诞生于 `2b0b0e0`，当时用 antd `Card.Meta`（渲染 `.ant-card`）。
- `057c7be`「refine public product catalogue and detail design」改为自定义 `<div className="nuotao-cat-card">`，测试未同步。
- 已按新类名修正，15/15 复绿。

---

## 4. 标记说明

- **VERIFIED**：代码已本地提交，类型检查与 15/15 测试全绿，pre-commit 全过。
- **未 DEPLOYED**：未部署到任何环境（属需单独授权动作）。
- **未 push**：提交仅在本地分支（push 需 Owner 书面批准）。
- **未合并 main**：未发起/合并 PR。
- **SSO/预渲染生产行为**：本地仅验证了类型 + 组件测试；真实 `hydrateRoot` 与预渲染捕获的端到端行为需在部署后于隔离环境复核，本报告不自行宣布生产就绪。

---

## 5. 红线遵守确认

| 红线 | 遵守 |
|---|---|
| 不连接/注入生产数据库 | ✅ 未连生产库；测试用 mock，无真实数据 |
| 不部署 | ✅ 未执行任何部署 |
| 不修改 WooCommerce | ✅ 未触碰 WC |
| 不合并 main（除非批准） | ✅ 未合并、未发 PR |
| 不 push（除非批准） | ✅ 未推送远程 |
| 不用 `git add .` | ✅ 逐文件显式 `git add <path>` |
| 不使用 `--no-verify` 绕过门禁 | ✅ 钩子正常通过 |
| 不把 skip/权限不足记为通过 | ✅ 测试为真实断言，非 skip |
| 不外泄 PII / 密钥 | ✅ 报告不含 PII、密钥、生产日志明文 |
| SEO 文案不编造事实 | ✅ 结构化数据仅用页面既有已核实信息，无虚构年份/规模/认证 |

---

## 6. 待 Owner 决策

1. 是否 **push** `feature/b2c-b2b-leadgen-01` 到 origin？
2. 是否发起 **PR**（合入 main 需 Owner 批准 + 评审）？
3. **部署后**在隔离环境复核真实 `hydrateRoot` / 预渲染端到端行为（本报告未覆盖）。
4. 后续 **sitemap** 生成（Phase 1B-Static Gate 2 及以后）。
5. 下一个 B2C/B2B 开发 / 设计 / 营销工作包指令。

> 本报告仅声明「本地已验证」，不自行宣布生产就绪或关闭任何 Owner 验收项。
