/**
 * Phase 1-B3-D full acceptance — first and second delivery batch.
 *
 * Real backend, real frontend, no route mocking for the batch submit path: the
 * point is that the browser sends the key it kept, which a mock cannot prove.
 *
 * Two states cannot be produced on demand against a healthy backend, so they use
 * a controlled response and say so: a B2B row in the unified list (the B2B table
 * is out of scope for this phase's seed) and the 413 export ceiling (it needs
 * more than 10,000 items). Everything else runs against the live API.
 *
 * Requires: backend on :8000 with the disposable e2e SQLite database (105 created
 * B2C orders + admin), frontend on :3000. Rebuild the database between runs.
 */
import { expect, test, type Page } from '@playwright/test'

const BASE_URL = 'http://127.0.0.1:3000'
const ADMIN_PASSWORD = process.env.B3D_ADMIN_PASSWORD || 'E2eAdmin@2026'

test.use({
  baseURL: BASE_URL,
  channel: 'chrome',
  viewport: { width: 1440, height: 1000 },
})

test.describe.configure({ mode: 'serial' })

async function login(page: Page): Promise<void> {
  await page.goto('/login')
  await page.getByLabel('邮箱').fill('admin@nuotao.com')
  await page.getByLabel('密码').fill(ADMIN_PASSWORD)
  const submit = page.locator('form button[type="submit"]')
  await expect(submit).toBeVisible({ timeout: 15000 })
  await submit.click()
  await expect(page).toHaveURL(/\/dashboard/, { timeout: 25000 })
}

async function openOrders(page: Page): Promise<void> {
  await page.goto('/oms/orders')
  await expect(page.getByText('统一订单')).toBeVisible()
  await expect(page.locator('tbody tr.ant-table-row').first()).toBeVisible({
    timeout: 20000,
  })
}

async function selectRows(page: Page, count: number, startAt = 0): Promise<void> {
  for (let index = startAt; index < startAt + count; index += 1) {
    const checkbox = page
      .locator('tbody tr.ant-table-row')
      .nth(index)
      .locator('input[type="checkbox"]')
    await expect(checkbox).toBeEnabled()
    await checkbox.check()
  }
}

async function pickTargetStatus(page: Page, status: string): Promise<void> {
  const select = page.locator('.ant-modal .ant-select').nth(1)
  await select.click()
  await page.locator('.ant-select-item-option', { hasText: status }).first().click()
}

async function confirmAndSubmit(page: Page): Promise<void> {
  await page
    .locator('.ant-modal')
    .getByLabel('我确认这些订单都将变更为所选目标状态')
    .check()
  await page.locator('.ant-modal form button[type="submit"]').click()
}

function pendingKey(page: Page): Promise<string | null> {
  return page.evaluate(() => sessionStorage.getItem('oms.batch.pending'))
}

test('1. submit without the confirmation checkbox sends no request', async ({
  page,
}) => {
  const posts: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/oms/orders/batch/status')) {
      posts.push(request.method())
    }
  })

  await login(page)
  await openOrders(page)
  await selectRows(page, 2)
  await page.getByRole('button', { name: /批量变更/ }).click()
  await pickTargetStatus(page, 'confirmed')

  await page.locator('.ant-modal form button[type="submit"]').click()
  await expect(
    page.locator('.ant-modal').getByText('必须确认后才能提交'),
  ).toBeVisible()
  expect(posts).toEqual([])
})

test('2. a B2C batch succeeds, clears its key, and appears in the list', async ({
  page,
}) => {
  await login(page)
  await openOrders(page)
  await selectRows(page, 2)
  await page.getByRole('button', { name: /批量变更/ }).click()
  await pickTargetStatus(page, 'confirmed')

  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes('/oms/orders/batch/status') &&
      response.request().method() === 'POST',
  )
  await confirmAndSubmit(page)
  const response = await responsePromise
  expect(response.status()).toBe(200)
  expect(response.request().headers()['idempotency-key']).toBeTruthy()

  await expect(page.locator('.ant-modal').getByText('成功').first()).toBeVisible()
  expect(await pendingKey(page)).toBeNull()

  // The batch shows up in the operation list.
  await page.goto('/oms/batches')
  await expect(page.getByRole('heading', { name: '批次记录' })).toBeVisible()
  await expect(page.locator('tbody tr.ant-table-row').first()).toBeVisible({
    timeout: 20000,
  })
})

test('3. a failed submit keeps the key and the retry reuses it', async ({ page }) => {
  const keys: Array<string | undefined> = []
  await page.route('**/oms/orders/batch/status', async (route) => {
    if (route.request().method() !== 'POST') {
      await route.continue()
      return
    }
    keys.push(route.request().headers()['idempotency-key'])
    if (keys.length === 1) {
      await route.abort('failed')
      return
    }
    await route.continue()
  })

  await login(page)
  await openOrders(page)
  await selectRows(page, 1)
  await page.getByRole('button', { name: /批量变更/ }).click()
  await pickTargetStatus(page, 'confirmed')
  await confirmAndSubmit(page)

  await expect(page.locator('.ant-modal').getByText(/网络或服务异常/)).toBeVisible()
  const kept = await pendingKey(page)
  expect(kept, 'the pending key survives a failed attempt').not.toBeNull()

  await page.locator('.ant-modal form button[type="submit"]').click()
  await expect(page.locator('.ant-modal').getByText('成功').first()).toBeVisible({
    timeout: 15000,
  })
  expect(keys.length).toBeGreaterThanOrEqual(2)
  expect(keys[1]).toBe(keys[0])
})

test('4. a different request does not silently replace the stored key', async ({
  page,
}) => {
  // Leave a pending key behind by failing the first attempt. Only the first
  // POST is failed: the later "start a new batch" attempt must reach the API.
  let failedOnce = false
  await page.route('**/oms/orders/batch/status', async (route) => {
    if (route.request().method() === 'POST' && !failedOnce) {
      failedOnce = true
      await route.abort('failed')
      return
    }
    await route.continue()
  })

  await login(page)
  await openOrders(page)
  await selectRows(page, 1)
  await page.getByRole('button', { name: /批量变更/ }).click()
  await pickTargetStatus(page, 'confirmed')
  await confirmAndSubmit(page)
  await expect(page.locator('.ant-modal').getByText(/网络或服务异常/)).toBeVisible()
  const before = await pendingKey(page)
  expect(before).not.toBeNull()

  // Change the target status: a different signature.
  await page.locator('.ant-modal').getByRole('button', { name: /取\s*消/ }).click()
  await page.getByRole('button', { name: /批量变更/ }).click()
  await pickTargetStatus(page, 'cancelled')
  await confirmAndSubmit(page)

  // A conflict notice appears and the stored key is untouched.
  await expect(page.locator('.ant-modal').getByText('检测到未完成的批次')).toBeVisible()
  await expect(
    page.locator('.ant-modal').getByText(/不会撤销后端已经执行或仍在执行的旧批次/),
  ).toBeVisible()
  expect(await pendingKey(page)).toBe(before)

  // Only the explicit action replaces it.
  await page
    .locator('.ant-modal')
    .getByRole('button', { name: '放弃旧批次并提交' })
    .click()
  await expect(page.locator('.ant-modal').getByText('成功').first()).toBeVisible({
    timeout: 15000,
  })
})

test('5. a B2B row cannot be selected', async ({ page }) => {
  // Controlled response: the seed has no B2B rows, and the unified view mixes
  // both tables, so this is the only way to prove the checkbox is disabled.
  await page.route('**/oms/orders?*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        total: 2,
        limit: 20,
        offset: 0,
        partial: false,
        items: [
          {
            order_key: 'b2c_order:11111111-1111-1111-1111-111111111111',
            workspace_id: '00000000-0000-0000-0000-000000000001',
            source_type: 'b2c_order',
            source_id: '11111111-1111-1111-1111-111111111111',
            business_model: 'B2C',
            order_number: 'B2C-1',
            channel: 'woocommerce',
            country: 'US',
            currency: 'USD',
            subtotal: '10.00',
            shipping_total: '0.00',
            discount_total: '0.00',
            total: '10.00',
            order_status: 'created',
            order_status_raw: 'created',
            payment_status: 'unpaid',
            payment_status_raw: 'unpaid',
            fulfillment_status: 'unfulfilled',
            fulfillment_status_raw: 'unfulfilled',
            created_at: '2026-12-15T00:00:00Z',
            updated_at: '2026-12-15T00:00:00Z',
            tracking_number: null,
            customer_ref: null,
            items: [],
            mapping_version: 'v1',
            degraded_sources: [],
          },
          {
            order_key: 'b2b_order:22222222-2222-2222-2222-222222222222',
            workspace_id: '00000000-0000-0000-0000-000000000001',
            source_type: 'b2b_order',
            source_id: '22222222-2222-2222-2222-222222222222',
            business_model: 'B2B',
            order_number: 'B2B-1',
            channel: 'b2b',
            country: 'US',
            currency: 'USD',
            subtotal: '10.00',
            shipping_total: '0.00',
            discount_total: '0.00',
            total: '10.00',
            order_status: 'created',
            order_status_raw: 'created',
            payment_status: 'unpaid',
            payment_status_raw: 'unpaid',
            fulfillment_status: 'unfulfilled',
            fulfillment_status_raw: 'unfulfilled',
            created_at: '2026-12-15T00:00:00Z',
            updated_at: '2026-12-15T00:00:00Z',
            tracking_number: null,
            customer_ref: null,
            items: [],
            mapping_version: 'v1',
            degraded_sources: [],
          },
        ],
      }),
    })
  })

  await login(page)
  await openOrders(page)

  const b2cBox = page
    .locator('tbody tr.ant-table-row')
    .nth(0)
    .locator('input[type="checkbox"]')
  const b2bBox = page
    .locator('tbody tr.ant-table-row')
    .nth(1)
    .locator('input[type="checkbox"]')

  await expect(b2cBox).toBeEnabled()
  await expect(b2bBox).toBeDisabled()

  // Selecting everything must not pull the B2B row into the batch set.
  await page
    .locator('thead input[type="checkbox"]')
    .first()
    .check()
  await expect(page.getByRole('button', { name: /批量变更（1）/ })).toBeVisible()
})

test('6. uncertain shows no retry affordance', async ({ page }) => {
  // Controlled response: an unknown commit outcome cannot be produced on demand.
  await page.route('**/oms/batch-operations/*/items?*', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        operation_id: '33333333-3333-3333-3333-333333333333',
        total: 1,
        page: 1,
        page_size: 20,
        items: [
          {
            item_id: '44444444-4444-4444-4444-444444444444',
            order_id: '55555555-5555-5555-5555-555555555555',
            outcome: 'uncertain',
            error_code: 'COMMIT_OUTCOME_UNKNOWN',
            http_status: null,
            detail: null,
            retryable: true,
            from_status: null,
            to_status: null,
            history_id: null,
            replayed: false,
            created_at: '2026-12-15T00:00:00Z',
            updated_at: '2026-12-15T00:00:00Z',
          },
        ],
      }),
    })
  })
  await page.route('**/oms/batch-operations/*', async (route) => {
    if (route.request().url().includes('/items')) {
      await route.continue()
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        operation_id: '33333333-3333-3333-3333-333333333333',
        batch_id: 'b_uncertain',
        operation_type: 'order_status_transition',
        dimension: 'order',
        target_status: 'confirmed',
        expected_current_status: null,
        status: 'aborted',
        total: 1,
        processed: 1,
        succeeded: 0,
        failed: 0,
        uncertain: 1,
        skipped: 0,
        not_executed: 0,
        abort_reason: 'COMMIT_OUTCOME_UNKNOWN',
        actor_id: 'admin',
        actor_type: 'user',
        source: 'api',
        parent_operation_id: null,
        trace_id: null,
        created_at: '2026-12-15T00:00:00Z',
        completed_at: '2026-12-15T00:00:01Z',
        children: [],
        retryable_count: 0,
      }),
    })
  })

  await login(page)
  await page.goto('/oms/batches/33333333-3333-3333-3333-333333333333')
  await expect(page.getByText('需人工核实')).toBeVisible({ timeout: 20000 })
  await expect(page.getByText(/必须先核实是否已生效/)).toBeVisible()
  // The retry button is present but disabled, because nothing is retryable.
  await expect(page.getByRole('button', { name: /重提/ })).toBeDisabled()
})

test('7. the item list pages and filters on the server', async ({ page }) => {
  await login(page)
  await page.goto('/oms/batches')
  await expect(page.locator('tbody tr.ant-table-row').first()).toBeVisible({
    timeout: 20000,
  })

  // Open the first batch, then check that the filter reaches the API.
  const listRequests: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/items?')) {
      listRequests.push(request.url())
    }
  })

  await page.locator('tbody tr.ant-table-row').first().getByRole('button', { name: '详情' }).click()
  await expect(page.getByRole('heading', { name: '批次详情' })).toBeVisible()
  await expect(page.locator('tbody tr.ant-table-row').first()).toBeVisible({
    timeout: 20000,
  })

  await page.locator('.ant-select').filter({ hasText: '按结果筛选' }).click()
  await page.locator('.ant-select-item-option', { hasText: '成功' }).first().click()
  await expect
    .poll(() => listRequests.some((url) => url.includes('outcome=succeeded')), {
      timeout: 15000,
    })
    .toBe(true)
})

test('8. exporting downloads a CSV, and a 413 is reported as a failure', async ({
  page,
}) => {
  // The row ceiling needs more than 10,000 items, which the seed cannot
  // produce, so the second export gets a controlled 413 answer. The route is
  // registered up front: registering it after the first download would race
  // with the request the click is about to make.
  let exportCalls = 0
  await page.route('**/items/export', async (route) => {
    exportCalls += 1
    if (exportCalls === 1) {
      await route.continue()
      return
    }
    await route.fulfill({
      status: 413,
      contentType: 'application/json',
      body: JSON.stringify({
        detail: { code: 'EXPORT_LIMIT_EXCEEDED', message: 'too many rows' },
      }),
    })
  })

  await login(page)
  await page.goto('/oms/batches')
  await page.locator('tbody tr.ant-table-row').first().getByRole('button', { name: '详情' }).click()
  await expect(page.getByRole('heading', { name: '批次详情' })).toBeVisible({ timeout: 20000 })

  const downloadPromise = page.waitForEvent('download', { timeout: 20000 })
  await page.getByRole('button', { name: '导出 CSV' }).click()
  const download = await downloadPromise
  expect(download.suggestedFilename()).toMatch(/^batch-operation-.*\.csv$/)

  // The 413 must surface as a failure; nothing may be downloaded.
  await page.getByRole('button', { name: '导出 CSV' }).click()
  await expect(page.getByText(/超出导出上限/)).toBeVisible({ timeout: 15000 })
  expect(exportCalls).toBeGreaterThanOrEqual(2)
})
