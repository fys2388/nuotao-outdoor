// Public showcase Product Codes (customer-facing SKU from WooCommerce).
// Keyed by public showcase slug. These mirror the WooCommerce `sku` field,
// which the public B2B showcase API intentionally omits (it strips price/cost/
// supplier fields). Product Codes are safe customer identifiers that buyers use
// in RFQ / reorder conversations, so we surface them here as a display map.
//
// If a product's WooCommerce SKU changes, update the entry here. New showcase
// products without an entry simply fall back to no Product Code on the card.

export const PRODUCT_CODES: Record<string, string> = {
  'nuotao-lightweight-hiking-backpack-25l-ultra-comfortable-water-resistant-daypack':
    'NT-NUOTAO-LIGHTW-1043302973575',
  'pure-titanium-sports-water-bottle-lightweight-single-wall-camping-hiking-flask-500ml-600ml-750ml':
    'NT-1069165833761',
  'traction-ice-crampons-8-24-teeth-stainless-steel-snow-grips-for-boots-hiking-climbing':
    'NT-746435358585',
  'nuotao-waterproof-dry-bag-lightweight-phone-pouch-amp-swimwear-storage':
    'NT-NUOTAO-WATERP-1078767030885',
  'nuotao-outdoor-folding-moon-chair-3-position-adjustable-thickened-cotton-camping-chair':
    'NT-NUOTAO-OUTDOO-844058953087',
  'nuotao-mini-rechargeable-clip-on-led-work-light-6-lighting-modes-gesture-sensor-amp-magnetic-back':
    'NT-NUOTAO-MINI-1011441593585',
  'heated-sleeping-bag-liner-198x62cm-polyester-camping-thermal-pad-usb-3-temp-fast-heat':
    'NT-986492089515',
  'nuotao-duke-mh1-rechargeable-headlamp-ultra-bright-multifunction-night-fishing-camping-headlight-with-lithium-battery-extra-long-runtime':
    'NT-964465929482',
  'nuotao-snow-gaiters-for-hiking-waterproof-600d-oxford-leg-gaiters-for-skiing-snowshoeing-trekking-outdoor':
    'NT-799401169116',
  '600d-oxford-multi-purpose-storage-bag-equipment-organizer-for-tent-poles':
    'NT-818076845448',
  'cross-border-hot-selling-foot-press-inflatable-sleeping-pad-outdoor-camping-folding-portable-lightweight-tpu-moisture-proof-double-air-mattress':
    'NT-1054599709111',
  'nuotao-portable-water-filter-camping-hiking-survival-purifier-with-replaceable-filter':
    'NT-972602197791',
}

export function getProductCode(slug: string | undefined): string | null {
  if (!slug) return null
  return PRODUCT_CODES[slug] ?? null
}
