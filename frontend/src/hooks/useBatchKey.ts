/**
 * Client-side batch key lifecycle (Phase 1-B3-D, D-1 / D-13 / D-14).
 *
 * The backend derives the audit batch id from `Idempotency-Key`, so the key is
 * the request identity: reusing one key with different content is a 409, and a
 * lost response must be retried under the *same* key or the order could run
 * twice. That makes the rules narrow:
 *
 * - a new batch gets a new key;
 * - a refresh restores the key for the *same* request (sessionStorage);
 * - a network retry reuses the key it already had;
 * - a new batch never reuses an old key;
 * - the key is dropped once the batch completes or is explicitly cancelled.
 *
 * sessionStorage is chosen over localStorage so a key cannot outlive the tab and
 * be picked up by a later batch. It is not a security boundary: the backend still
 * enforces idempotency and refuses an uncertain item regardless of the key.
 *
 * The `signature` below is a *local* description of the request (order set,
 * dimension, target status). It exists only to decide whether a stored key still
 * belongs to the request in front of the user. It is not the backend's
 * `request_fingerprint`, which the client never computes or sends.
 */
import { useCallback } from 'react'

const STORAGE_KEY = 'oms.batch.pending'

export interface BatchKeyRecord {
  key: string
  /** Local request description; never sent to the backend. */
  signature: string
}

export type BatchKeyResolution =
  | { status: 'new'; key: string }
  | { status: 'reused'; key: string }
  | { status: 'conflict'; pendingKey: string }

export interface BatchSignatureInput {
  orderIds: string[]
  dimension: string
  targetStatus: string
  expectedCurrentStatus?: string | null
  reason?: string | null
}

/**
 * Describe a request in a way that is stable across a page refresh.
 *
 * Order ids are sorted so a different selection order is not a different
 * request; a different set, dimension, target, expectation or reason is.
 */
export function batchRequestSignature(input: BatchSignatureInput): string {
  return JSON.stringify({
    orderIds: [...input.orderIds].sort(),
    dimension: input.dimension,
    targetStatus: input.targetStatus,
    expectedCurrentStatus: input.expectedCurrentStatus ?? '',
    reason: (input.reason ?? '').trim(),
  })
}

function newKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `ui-${crypto.randomUUID()}`
  }
  // Only reached in environments without the Web Crypto UUID helper.
  return `ui-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

function read(): BatchKeyRecord | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    if (!raw) {
      return null
    }
    const parsed = JSON.parse(raw) as Partial<BatchKeyRecord>
    if (typeof parsed.key !== 'string' || typeof parsed.signature !== 'string') {
      return null
    }
    return { key: parsed.key, signature: parsed.signature }
  } catch {
    // A malformed or unavailable store must not break the page; it just means
    // no key can be restored, so the caller starts a new batch.
    return null
  }
}

function write(record: BatchKeyRecord): void {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(record))
  } catch {
    // Storage may be full or blocked. The key still works for this page load;
    // only the refresh-restore guarantee is lost.
  }
}

export function readPendingBatchKey(): BatchKeyRecord | null {
  return read()
}

export function clearPendingBatchKey(): void {
  try {
    sessionStorage.removeItem(STORAGE_KEY)
  } catch {
    // Nothing to do: the record is already unusable if the store rejects.
  }
}

/**
 * Resolve the key to use for a request with this signature.
 *
 * - nothing stored: mint a key and remember it;
 * - stored and same signature: hand back the stored key (refresh, retry);
 * - stored but a different signature: return ``conflict`` and **do not** mint
 *   anything. Silently starting a new batch would let the user submit a request
 *   that looks like the pending one while carrying a new identity, so the UI has
 *   to ask before discarding the stored key.
 */
export function resolveBatchKey(signature: string): BatchKeyResolution {
  const pending = read()
  if (pending === null) {
    const key = newKey()
    write({ key, signature })
    return { status: 'new', key }
  }
  if (pending.signature === signature) {
    return { status: 'reused', key: pending.key }
  }
  return { status: 'conflict', pendingKey: pending.key }
}

/** Discard the pending key and mint one for the request now on screen. */
export function startNewBatch(signature: string): string {
  const key = newKey()
  write({ key, signature })
  return key
}

export interface BatchKeyApi {
  resolve: (signature: string) => BatchKeyResolution
  startNew: (signature: string) => string
  clear: () => void
  peek: () => BatchKeyRecord | null
}

/**
 * Hook wrapper so components depend on one object instead of the module
 * functions directly; it also keeps the storage access in a single place.
 */
export function useBatchKey(): BatchKeyApi {
  return {
    resolve: useCallback((signature: string) => resolveBatchKey(signature), []),
    startNew: useCallback((signature: string) => startNewBatch(signature), []),
    clear: useCallback(() => clearPendingBatchKey(), []),
    peek: useCallback(() => readPendingBatchKey(), []),
  }
}
