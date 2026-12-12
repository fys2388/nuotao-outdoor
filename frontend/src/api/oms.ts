/**
 * Unified OMS API client (R2-C B2-B).
 *
 * Read-only endpoints accepted in B2-A:
 * - GET /oms/orders            (list, paged/filtered)
 * - GET /oms/orders/{type}/{id}(detail)
 * - GET /oms/orders/export     (CSV download)
 *
 * Reuses the existing request/Bearer-token pipeline from ./client; no new
 * request system is introduced.
 */
import { API_BASE, ApiError, getAccessToken, request } from './client'

export type OmsSourceType = 'b2c_order' | 'b2b_order'


/**
 * Format a backend money value (Decimal serialised as a JSON string).
 *
 * Returns ``—`` for a missing value: a missing amount must never be presented
 * as a real ``0.00``. Non-numeric strings also fall back to ``—``.
 */
export function formatMoney(
  value: string | number | null | undefined,
  currency?: string | null,
): string {
  if (value === null || value === undefined || value === '') {
    return '—'
  }
  const amount = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(amount)) {
    return '—'
  }
  const text = amount.toFixed(2)
  return currency ? `${currency} ${text}` : text
}

export interface OmsOrderItem {
  source_item_id: string
  product_id: string | null
  sku: string | null
  name: string
  quantity: number
  unit_price: string
  line_total: string
  currency: string
  unit_cost: string | null
  price_version_ref: string | null
}

export interface OmsOrder {
  order_key: string
  workspace_id: string
  source_type: OmsSourceType
  source_id: string
  business_model: string
  order_number: string
  channel: string
  country: string | null
  currency: string
  subtotal: string
  shipping_total: string
  discount_total: string
  total: string
  tax_total: string | null
  refunded_amount: string | null
  payment_fee: string | null
  order_status: string
  order_status_raw: string | null
  order_status_derived: boolean
  payment_status: string
  payment_status_raw: string | null
  payment_status_derived: boolean
  fulfillment_status: string
  fulfillment_status_raw: string | null
  fulfillment_status_derived: boolean
  mapping_version: string
  mapping_warnings: string[]
  customer_ref: string | null
  agent_id: string | null
  quote_id: string | null
  contract_id: string | null
  tracking_number: string | null
  tracking_carrier: string | null
  trace_id: string | null
  items_count: number
  first_item_name: string | null
  items: OmsOrderItem[] | null
  created_at: string
  updated_at: string
}

export interface OmsOrderList {
  items: OmsOrder[]
  total: number
  limit: number
  offset: number
  mapping_version: string
  sources: Record<string, number>
  source_errors: Record<string, string>
  partial: boolean
}

export interface OmsListParams {
  status?: string
  payment_status?: string
  date_from?: string
  date_to?: string
  limit?: number
  offset?: number
  with_items?: boolean
}

function toQuery(params: OmsListParams): string {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      query.set(key, String(value))
    }
  })
  const qs = query.toString()
  return qs ? `?${qs}` : ''
}

export async function listOmsOrders(params: OmsListParams = {}): Promise<OmsOrderList> {
  return request<OmsOrderList>(`/oms/orders${toQuery(params)}`)
}

export async function getOmsOrder(
  sourceType: OmsSourceType,
  sourceId: string,
): Promise<OmsOrder> {
  return request<OmsOrder>(`/oms/orders/${sourceType}/${sourceId}`)
}

export interface OmsExportResult {
  blob: Blob
  /** true when the backend reported at least one unavailable source */
  partial: boolean
  filename: string
}

/**
 * Download the OMS CSV export.
 *
 * Uses the same Bearer token as the rest of the Admin app. 400 (over limit),
 * 403 (role/workspace) and 503 (both sources down) surface as ApiError so the
 * page can show an explicit message; a partial export returns partial=true so
 * the operator is warned that the file is not the complete order set.
 */
export async function downloadOmsOrdersCsv(
  params: OmsListParams = {},
): Promise<OmsExportResult> {
  const token = getAccessToken()
  const response = await fetch(`${API_BASE}/oms/orders/export${toQuery(params)}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })

  if (!response.ok) {
    const contentType = response.headers.get('content-type') || ''
    const payload = contentType.includes('application/json')
      ? await response.json().catch(() => null)
      : await response.text().catch(() => '')
    const detail =
      (payload && typeof payload === 'object' && 'detail' in payload
        ? String((payload as { detail: unknown }).detail)
        : '') || `导出失败（HTTP ${response.status}）`
    throw new ApiError(detail, response.status, payload, undefined)
  }

  const blob = await response.blob()
  return {
    blob,
    partial: response.headers.get('x-oms-partial') === 'true',
    filename: 'oms-orders.csv',
  }
}
