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

// --------------------------------------------------------------------------- //
// Phase 1-B3-D: batch status operations
//
// The backend owns idempotency: `Idempotency-Key` seeds a deterministic batch id
// and the per-order keys, and reusing one key with different content is a 409.
// The client therefore never invents a key per attempt — see useBatchKey, which
// keeps one key per logical request and hands it back on a retry.
// --------------------------------------------------------------------------- //

/** Hard cap enforced by the backend; the selection UI must not exceed it. */
export const MAX_BATCH_ITEMS = 100

export type BatchDimension = 'order' | 'payment' | 'fulfillment'

/** Per-item outcome as reported by the backend. */
export type BatchItemOutcome = 'success' | 'failed' | 'uncertain' | 'skipped'

export interface BatchItemResult {
  order_id: string
  outcome: BatchItemOutcome
  from_status: string | null
  to_status: string | null
  history_id: string | null
  replayed: boolean
  error_code: string | null
  http_status: number | null
  detail: string | null
  retryable: boolean
}

export interface BatchIdempotency {
  per_item: boolean
  batch_response_cache: boolean
  retry_safe: boolean
  batch_id_stable: boolean
  note?: string
}

export interface BatchStatusOut {
  batch_id: string
  batch_key: string | null
  batch_id_stable: boolean
  retry_safe: boolean
  total: number
  processed: number
  succeeded: number
  failed: number
  uncertain: number
  skipped: number
  aborted: boolean
  abort_reason: string | null
  items: BatchItemResult[]
  idempotency: BatchIdempotency
  warnings: string[]
}

export interface BatchStatusItemIn {
  order_id: string
  idempotency_key?: string
}

export interface BatchStatusIn {
  items: BatchStatusItemIn[]
  dimension: BatchDimension
  target_status: string
  expected_current_status?: string | null
  reason?: string | null
  metadata?: Record<string, string | number | boolean | null> | null
}

/**
 * Apply one transition to many orders.
 *
 * ``idempotencyKey`` is required on purpose. The backend derives the audit
 * ``batch_id`` from it, so a missing key would let a lost response turn into a
 * second execution; the caller must supply the key it kept for this request.
 */
export async function batchTransitionOrders(
  payload: BatchStatusIn,
  idempotencyKey: string,
): Promise<BatchStatusOut> {
  return request<BatchStatusOut>('/oms/orders/batch/status', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Idempotency-Key': idempotencyKey,
    },
    body: JSON.stringify(payload),
  })
}

//: Error codes the batch endpoints return inside ``detail.code``.
export const BATCH_ERROR_CODES = {
  idempotencyKeyReused: 'IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_REQUEST',
  invalidBatchKey: 'INVALID_BATCH_KEY',
  nothingToRetry: 'NOTHING_TO_RETRY',
  itemNotInOperation: 'ITEM_NOT_IN_OPERATION',
  itemNotRetryable: 'ITEM_NOT_RETRYABLE',
  retryRequiresNewBatchKey: 'RETRY_REQUIRES_NEW_BATCH_KEY',
  operationNotCompleted: 'OPERATION_NOT_COMPLETED',
  exportLimitExceeded: 'EXPORT_LIMIT_EXCEEDED',
} as const

/**
 * Read the structured error code out of a batch error.
 *
 * The endpoints answer with ``{"detail": {"code": ...}}`` and the client stores
 * the whole parsed body, so the code lives one level down; a bare
 * ``{"code": ...}`` is accepted too. A FastAPI validation error puts a list in
 * ``detail`` instead, so the shape is checked rather than assumed.
 */
export function batchErrorCode(error: unknown): string | null {
  if (!(error instanceof ApiError)) {
    return null
  }
  const stored = (error as ApiError & { detail?: unknown }).detail
  const inner =
    stored && typeof stored === 'object' && !Array.isArray(stored) && 'detail' in stored
      ? (stored as { detail: unknown }).detail
      : stored
  if (inner && typeof inner === 'object' && !Array.isArray(inner)) {
    const code = (inner as { code?: unknown }).code
    if (typeof code === 'string') {
      return code
    }
  }
  return null
}

// --------------------------------------------------------------------------- //
// Phase 1-B3-A / B3-B: batch operation records
// --------------------------------------------------------------------------- //

export type BatchOperationStatus = 'running' | 'completed' | 'aborted'

/** Every outcome a stored item can hold, including the in-flight state. */
export type BatchOperationItemOutcome =
  | 'pending'
  | 'succeeded'
  | 'failed'
  | 'uncertain'
  | 'skipped'
  | 'not_executed'

export interface BatchOperationChild {
  operation_id: string
  status: BatchOperationStatus
  created_at: string
}

export interface BatchOperation {
  operation_id: string
  batch_id: string
  operation_type: string
  dimension: string
  target_status: string
  expected_current_status: string | null
  status: BatchOperationStatus
  total: number
  processed: number
  succeeded: number
  failed: number
  uncertain: number
  skipped: number
  not_executed: number
  abort_reason: string | null
  actor_id: string
  actor_type: string
  source: string
  parent_operation_id: string | null
  trace_id: string | null
  created_at: string
  completed_at: string | null
  children: BatchOperationChild[]
  retryable_count: number
}

export interface BatchOperationList {
  total: number
  page: number
  page_size: number
  items: BatchOperation[]
}

export interface BatchOperationItem {
  item_id: string
  order_id: string
  outcome: BatchOperationItemOutcome
  error_code: string | null
  http_status: number | null
  detail: string | null
  retryable: boolean
  from_status: string | null
  to_status: string | null
  history_id: string | null
  replayed: boolean
  created_at: string
  updated_at: string
}

export interface BatchOperationItemList {
  operation_id: string
  total: number
  page: number
  page_size: number
  items: BatchOperationItem[]
}

export interface BatchOperationListParams {
  status?: BatchOperationStatus
  operation_type?: string
  page?: number
  page_size?: number
}

export interface BatchOperationItemParams {
  outcome?: BatchOperationItemOutcome
  page?: number
  page_size?: number
}

function toQueryString(params: object): string {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      query.set(key, String(value))
    }
  })
  const qs = query.toString()
  return qs ? `?${qs}` : ''
}

export async function listBatchOperations(
  params: BatchOperationListParams = {},
): Promise<BatchOperationList> {
  return request<BatchOperationList>(`/oms/batch-operations${toQueryString(params)}`)
}

export async function getBatchOperation(operationId: string): Promise<BatchOperation> {
  return request<BatchOperation>(`/oms/batch-operations/${operationId}`)
}

export async function listBatchOperationItems(
  operationId: string,
  params: BatchOperationItemParams = {},
): Promise<BatchOperationItemList> {
  return request<BatchOperationItemList>(
    `/oms/batch-operations/${operationId}/items${toQueryString(params)}`,
  )
}

export interface BatchRetryIn {
  /** Required: the backend never generates a key, so a lost response replays. */
  new_batch_key: string
  item_ids?: string[]
}

/** A retry result: a batch response plus the chain it belongs to. */
export interface BatchRetryOut extends BatchStatusOut {
  operation_id: string | null
  parent_operation_id: string
  retried_from: string
  new_batch_key: string
}

export async function retryFailedItems(
  operationId: string,
  payload: BatchRetryIn,
): Promise<BatchRetryOut> {
  return request<BatchRetryOut>(
    `/oms/batch-operations/${operationId}/retry-failed`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    },
  )
}

export interface BatchCsvResult {
  blob: Blob
  filename: string
}

function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) {
    return fallback
  }
  const match = /filename="?([^";]+)"?/i.exec(header)
  return match ? match[1] : fallback
}

/**
 * Turn an error body into a readable message.
 *
 * The batch endpoints answer with ``{"detail": {"code", "message"}}``; calling
 * ``String()`` on that object would show ``[object Object]`` to the operator, so
 * the structured fields are read explicitly and only a plain string detail is
 * used as-is.
 */
function messageFromPayload(payload: unknown, status: number): string {
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    const inner = (payload as { detail?: unknown }).detail
    if (inner && typeof inner === 'object' && !Array.isArray(inner)) {
      const message = (inner as { message?: unknown }).message
      if (typeof message === 'string' && message) {
        return message
      }
      const code = (inner as { code?: unknown }).code
      if (typeof code === 'string' && code) {
        return code
      }
    }
    if (typeof inner === 'string' && inner) {
      return inner
    }
  }
  if (typeof payload === 'string' && payload) {
    return payload
  }
  return `导出失败（HTTP ${status}）`
}

/**
 * Download one operation's items as CSV.
 *
 * 409 (operation still running), 413 (over the 10,000 row ceiling), 403 (either
 * permission missing) and 404 (unknown or foreign operation) surface as
 * ApiError so the caller can show the reason instead of a generic failure.
 */
export async function downloadBatchOperationCsv(
  operationId: string,
): Promise<BatchCsvResult> {
  const token = getAccessToken()
  const response = await fetch(
    `${API_BASE}/oms/batch-operations/${operationId}/items/export`,
    { headers: token ? { Authorization: `Bearer ${token}` } : {} },
  )

  if (!response.ok) {
    const contentType = response.headers.get('content-type') || ''
    const payload = contentType.includes('application/json')
      ? await response.json().catch(() => null)
      : await response.text().catch(() => '')
    throw new ApiError(
      messageFromPayload(payload, response.status),
      response.status,
      payload,
      undefined,
    )
  }

  return {
    blob: await response.blob(),
    filename: filenameFromDisposition(
      response.headers.get('content-disposition'),
      `batch-operation-${operationId}.csv`,
    ),
  }
}
