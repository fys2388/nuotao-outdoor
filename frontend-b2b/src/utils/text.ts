// 移除 HTML 标签与常见实体，避免 WooCommerce 描述的 <p>/<strong> 等以字面显示。
export function stripHtml(html: string): string {
  return html
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/\s+/g, ' ')
    .trim()
}

// 解码常见 HTML 实体（不含标签剥离）。
function decodeEntities(s: string): string {
  return s
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
}

export type DescriptionBlock =
  | { type: 'heading'; level: 2 | 3; text: string }
  | { type: 'paragraph'; text: string }
  | { type: 'list'; items: string[] }

// 把 WooCommerce 富文本 HTML 解析为结构化块，保留标题层级与列表分组。
// 避免 stripHtml 把整段压成一坨无结构文本（标题/列表全丢）。
export function htmlToBlocks(html: string): DescriptionBlock[] {
  if (!html) return []
  const blocks: DescriptionBlock[] = []

  // 用占位符把块级标签切分为独立段，保留 <li> 分组。
  const withBreaks = html
    .replace(/<\/(p|h[1-6]|ul|ol|div)>/gi, '</$1>\n')
    .replace(/<li[^>]*>/gi, '<li>\u0001')
    .replace(/<\/li>/gi, '\u0002\n')

  const lines = withBreaks.split('\n')
  for (const line of lines) {
    const trimmed = line.trim()
    if (!trimmed) continue

    // 列表：一个 <ul>/<ol> 内的 <li> 聚合为一个 list 块
    if (trimmed.includes('<li>')) {
      const items = trimmed
        .split('\u0001')
        .map((seg) => decodeEntities(seg.replace(/<[^>]+>/g, ' ').replace(/\u0002/g, '').replace(/\s+/g, ' ')).trim())
        .filter(Boolean)
      if (items.length) blocks.push({ type: 'list', items })
      continue
    }

    const text = decodeEntities(trimmed.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')).trim()
    if (!text) continue

    // 连字符列表：纯文本 "- item" 前缀行聚合成一个 list 块
    if (/^[-*•]\s+/.test(text)) {
      const items = text
        .split(/(?:^|\s)[-•]\s+/)
        .map((seg) => seg.trim())
        .filter(Boolean)
      if (items.length) blocks.push({ type: 'list', items })
      continue
    }

    const h = trimmed.match(/<h([1-6])[^>]*>/i)
    if (h) {
      const lvl = parseInt(h[1], 10)
      blocks.push({ type: 'heading', level: lvl <= 2 ? 2 : 3, text })
    } else {
      blocks.push({ type: 'paragraph', text })
    }
  }

  return blocks
}
