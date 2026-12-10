import { useEffect } from 'react'

/**
 * Lightweight SPA SEO hook for the public B2B portal.
 *
 * The portal is a static SPA on Cloudflare Pages (no server-side rendering),
 * so we update the document title + meta description + Open Graph / Twitter
 * tags + canonical link on the client for every route. Everything is written
 * in the B2B wholesale context: no retail pricing, only catalogue +
 * request-a-quote language.
 *
 * Scope (Phase 1A, leadgen-01): enhance the existing client-side SEO metadata
 * mechanism only. Does not change the build, SSR/prerender infrastructure, or
 * the publicApi request semantics.
 */

export interface SeoJsonLd {
  '@context'?: string
  '@type': string
  [key: string]: unknown
}

export function useSeo(
  title: string,
  description?: string,
  image?: string,
  options?: {
    path?: string
    type?: string
    siteName?: string
    jsonLd?: SeoJsonLd | SeoJsonLd[]
  },
) {
  useEffect(() => {
    document.title = title

    const setMeta = (key: string, value: string, property = false) => {
      const attr = property ? 'property' : 'name'
      let el = document.head.querySelector<HTMLMetaElement>(`meta[${attr}="${key}"]`)
      if (!el) {
        el = document.createElement('meta')
        el.setAttribute(attr, key)
        document.head.appendChild(el)
      }
      el.setAttribute('content', value)
    }

    // Canonical URL from the current browser location (SPA has no SSR base).
    const path = options?.path ?? window.location.pathname
    const canonicalUrl = `${window.location.origin}${path}`
    const siteName = options?.siteName ?? 'Nuotao Outdoor'
    const ogType = options?.type ?? 'website'

    if (description) setMeta('description', description)
    setMeta('og:title', title, true)
    if (description) setMeta('og:description', description, true)
    if (image) setMeta('og:image', image, true)
    setMeta('og:url', canonicalUrl, true)
    setMeta('og:type', ogType, true)
    setMeta('og:site_name', siteName, true)

    // Twitter card tags (summary_large_image when an image is provided).
    setMeta('twitter:card', image ? 'summary_large_image' : 'summary')
    setMeta('twitter:title', title)
    if (description) setMeta('twitter:description', description)
    if (image) setMeta('twitter:image', image)

    // Canonical link: resolves duplicate-content across query strings.
    let canonical = document.head.querySelector<HTMLLinkElement>('link[rel="canonical"]')
    if (!canonical) {
      canonical = document.createElement('link')
      canonical.setAttribute('rel', 'canonical')
      document.head.appendChild(canonical)
    }
    canonical.setAttribute('href', canonicalUrl)

    // Structured data (JSON-LD), replaced on every route.
    if (options?.jsonLd) {
      const items = Array.isArray(options.jsonLd) ? options.jsonLd : [options.jsonLd]
      document.head
        .querySelectorAll('script[data-seo-jsonld="true"]')
        .forEach((el) => el.remove())
      items.forEach((item) => {
        const script = document.createElement('script')
        script.type = 'application/ld+json'
        script.setAttribute('data-seo-jsonld', 'true')
        script.textContent = JSON.stringify({ '@context': 'https://schema.org', ...item })
        document.head.appendChild(script)
      })
    }
  }, [title, description, image, options?.path, options?.type, options?.siteName, options?.jsonLd])
}
