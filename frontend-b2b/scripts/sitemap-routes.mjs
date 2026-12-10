// Single source of truth for the public, indexable B2B routes that belong in
// sitemap.xml. Derived from App.tsx#PUBLIC_ROUTES + parsePath(): only the
// no-login showcase routes a search engine should index.
//
// Deliberately EXCLUDED:
//   /products/:slug — dynamic product detail; needs the publicApi slug list at
//     build time (TODO(tech-debt): generate per-product <url> entries).
//   /login, /apply, /portal/* — not SEO targets / auth-gated.
export const PUBLIC_SITEMAP_PATHS = [
  '/',
  '/products',
  '/about',
  '/cooperation',
  '/request-a-quote',
]

export const B2B_SITE_ORIGIN = 'https://b2b.nuotaooutdoor.com'

/**
 * Build the sitemap.xml document for the public B2B showcase.
 * @param {string} lastModified ISO date (YYYY-MM-DD) written into each <lastmod>.
 * @returns {string} the sitemap XML document.
 */
export function buildSitemapXml(lastModified) {
  const urls = PUBLIC_SITEMAP_PATHS.map(
    (p) =>
      `  <url>\n    <loc>${B2B_SITE_ORIGIN}${p}</loc>\n    <lastmod>${lastModified}</lastmod>\n  </url>`,
  ).join('\n')
  return `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`
}
