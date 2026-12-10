/// <reference types="vitest" />
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { writeFileSync, mkdirSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { B2B_SITE_ORIGIN, PUBLIC_SITEMAP_PATHS } from './scripts/sitemap-routes.mjs'

const __dirname = dirname(fileURLToPath(import.meta.url))

/**
 * Phase 1C: emit dist/sitemap.xml on every `vite build` so the sitemap ships
 * with the normal build (Cloudflare Pages runs `npm run build`), independent of
 * the optional Playwright prerender step. Keeps robots.txt's
 * `Sitemap: .../sitemap.xml` pointer valid. Zero-dependency, no Playwright.
 */
function sitemapPlugin(): Plugin {
  return {
    name: 'nuotao-b2b-sitemap',
    apply: 'build',
    closeBundle() {
      const lastmod = new Date().toISOString().slice(0, 10)
      const urls = PUBLIC_SITEMAP_PATHS.map(
        (p) =>
          `  <url>\n    <loc>${B2B_SITE_ORIGIN}${p}</loc>\n    <lastmod>${lastmod}</lastmod>\n  </url>`,
      ).join('\n')
      const xml = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`
      const outDir = resolve(__dirname, 'dist')
      mkdirSync(outDir, { recursive: true })
      writeFileSync(resolve(outDir, 'sitemap.xml'), xml, 'utf8')
      console.log(`sitemap.xml written (${PUBLIC_SITEMAP_PATHS.length} URLs) -> dist/sitemap.xml`)
    },
  }
}

export default defineConfig({
  plugins: [react(), sitemapPlugin()],
  server: {
    port: 5174,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
  // M2.5.6: frontend automated tests (Vitest + React Testing Library + jsdom).
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test/setup.ts',
    css: true,
    include: ['src/**/*.test.{ts,tsx}'],
  },
})
