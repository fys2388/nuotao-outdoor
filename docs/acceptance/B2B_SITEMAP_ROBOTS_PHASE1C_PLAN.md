# B2B sitemap.xml + robots.txt 补齐 — 实施规划（leadgen-01 Phase 1C）

> 关联：`docs/acceptance/B2B_ACCEPTANCE_REPORT.md`（审计项 11：B2B SEO，判 P1「无 sitemap」）、
> `docs/acceptance/B2B_LEADGEN01_SEO_PRERENDER_REPORT.md`（Phase 1A/1B 已完成 canonical/JSON-LD/预渲染）。
> 本文档为 Phase 1C 范围规划，遵循 AGENTS.md §1.2「先规划后编码」。

## 1. 背景与根因

- `frontend-b2b/public/robots.txt` 已存在且正确声明 `Sitemap: https://b2b.nuotaooutdoor.com/sitemap.xml`。
- 但仓库内**没有** `sitemap.xml` 源文件；`sitemap.xml` 仅由 `scripts/prerender.mjs` 的 `buildSitemap()` 在
  **构建后单独手动步骤**（依赖 Playwright Chromium）生成到 `dist/`。
- 生产构建脚本 `package.json#build` = `tsc && vite build`，**不调用** prerender。因此若部署流水线只跑
  `npm run build`（Cloudflare Pages 默认），`dist/sitemap.xml` **不会生成** → 线上 404 → 审计判「无 sitemap」。

## 2. 目标

让 `sitemap.xml` 在**每一次 `npm run build`** 中必然产出（不依赖 Playwright / 手动后置步骤），
且内容与 `robots.txt` 声明、`useSeo` 路由、预渲染路由清单保持一致。

## 3. 方案

新增一个**零依赖 Vite 插件**（内联在 `vite.config.ts` 或独立 `scripts/` 模块），在 `vite build` 的
`closeBundle` 钩子把 `sitemap.xml` 写入 `outDir`（`dist/`）。路由清单抽为单一事实来源
`PUBLIC_SITEMAP_PATHS`，与 `prerender.mjs` 的 `SITEMAP_URLS` 对齐。

### 纳入 sitemap 的公开（可索引）路由
来自 `App.tsx#PUBLIC_ROUTES` + `parsePath()`：
- `/`（home）
- `/products`（public catalog）
- `/about`
- `/cooperation`
- `/request-a-quote`

**暂不纳入**：`/products/:slug`（动态商品详情，需后端 slug 列表；留待后续按 publicApi 动态生成，登记为 tech-debt）；
`/login`、`/apply`、`/portal/*`（非 SEO 目标 / 需登录）。

## 4. 验收条件（Definition of Done）

1. `npm run build`（`tsc && vite build`）后，`dist/sitemap.xml` **存在**。
2. `dist/sitemap.xml` 是**合法 XML**（`<?xml ...?>` 头 + `<urlset>` + 5 个 `<url><loc>`）。
3. 每个 `<loc>` 使用 `https://b2b.nuotaooutdoor.com` 域名，覆盖上列 5 个路由，无遗漏、无误纳。
4. `npm run test`（vitest）**全绿**，无回归。
5. `robots.txt` 保持指向 `https://b2b.nuotaooutdoor.com/sitemap.xml`。
6. 不 push、不部署（需 Owner 单独授权）。

## 5. 非目标 / tech-debt 登记

- 动态商品详情页 `/products/:slug` 的 sitemap 条目（需构建期拉取 publicApi slug 列表）→ `TODO(tech-debt)`。
- `lastmod` 精确到内容变更时间（当前用构建日期）→ 可接受，登记为后续增强。
- sitemap 索引分片（当前 URL 数量极小，单文件足够）。

## 6. 回滚

改动集中于 `vite.config.ts`（+ 可选 `scripts/sitemap-routes.mjs`），删除插件即回滚，无数据/后端影响。
