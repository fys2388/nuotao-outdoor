import React from 'react'
import ReactDOM from 'react-dom/client'
import { ConfigProvider } from 'antd'
import App from './App'
import './index.css'

// Phase 1B-Static Gate 1: route-based hydration (Owner-approved three modes).
//
// 1. PRERENDER CAPTURE — dedicated local capture browser (Playwright, via
//    scripts/prerender.mjs). The pipeline injects the capture flag through
//    addInitScript BEFORE app scripts run. Empty #root; createRoot renders
//    the full tree so the pipeline can capture static HTML.
// 2. PRODUCTION HYDRATION — production origin serving a Gate-1 route
//    (/about, /cooperation) with a valid prerender artifact: #root is
//    non-empty AND carries data-prerendered-route matching the pathname.
//    hydrateRoot reuses the captured DOM. Missing/mismatched marker or
//    empty #root → fail-closed: no createRoot (which would wipe the
//    prerendered content); an init error is logged instead.
// 3. DEVELOPMENT / CSR — Vite dev and every non-Gate-1 route keep the
//    original createRoot behavior.
//
// Safety guards (Owner requirements): the capture flag is never set from a
// URL query parameter and never persists into production HTML; production
// origins can never enter capture mode (local-origin check); the marker
// check alone is not sufficient — route, marker and root content must all
// agree before hydrateRoot is allowed.

const GATE1_ROUTES = new Set(['about', 'cooperation'])
const CAPTURE_FLAG = '__NUOTAO_PRERENDER_CAPTURE__'

function firstSegment(): string {
  const p = window.location.pathname.replace(/^\//, '')
  return p === '' ? 'home' : p.split('/')[0]
}

function isLocalOrigin(): boolean {
  const h = window.location.hostname
  return h === 'localhost' || h === '127.0.0.1' || h === '0.0.0.0' || h === '[::1]'
}

function isCaptureMode(): boolean {
  // Only the dedicated local capture browser: local origin AND the flag
  // injected by the pipeline. Production hostnames always fail the origin
  // check, so the flag alone can never enable capture mode.
  return isLocalOrigin() && (window as unknown as Record<string, unknown>)[CAPTURE_FLAG] === true
}

const rootEl = document.getElementById('root')!
const app = (
  <React.StrictMode>
    <ConfigProvider
      theme={{
        token: {
          colorPrimary: '#1677ff',
          borderRadius: 6,
        },
      }}
    >
      <App />
    </ConfigProvider>
  </React.StrictMode>
)

if (isCaptureMode()) {
  // Mode 1: build-time capture — render the full tree for HTML capture.
  ReactDOM.createRoot(rootEl).render(app)
} else if (!isLocalOrigin() && GATE1_ROUTES.has(firstSegment())) {
  // Mode 2: production Gate-1 hydration — fail-closed.
  const expected = '/' + firstSegment()
  const marker = rootEl.getAttribute('data-prerendered-route')
  const rootHasContent = rootEl.innerHTML.trim().length > 0
  if (marker === expected && rootHasContent) {
    ReactDOM.hydrateRoot(rootEl, app)
  } else {
    console.error(
      `[nuotao-b2b] Gate-1 prerender artifact invalid at ${window.location.pathname} ` +
        `(data-prerendered-route=${JSON.stringify(marker)}, rootHasContent=${rootHasContent}). ` +
        'Failing closed: static content is preserved and React does not take over the tree.',
    )
  }
} else {
  // Mode 3: development and all non-Gate-1 routes — original behavior.
  ReactDOM.createRoot(rootEl).render(app)
}
