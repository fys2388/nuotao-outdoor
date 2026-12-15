/**
 * Phase 1-B3-D batch operations — first delivery batch (D-1, D-2, D-5).
 *
 * Runs against a real backend and a real frontend (no route mocking): the point
 * of these cases is that the request the browser sends carries the key the
 * browser kept, so a mocked backend would prove nothing.
 *
 * Requires a backend on 127.0.0.1:8000 backed by the disposable e2e SQLite
 * database, an admin (INITIAL_ADMIN_PASSWORD) and at least two `created` B2C
 * orders. Rebuild the database between runs; the cases change order status.
 */
import { expect, test, type Page } from '@playwright/test'

const BASE_URL = 'http://127.0.0.1:3000'
const ADMIN_PASSWORD = process.env.B3D_ADMIN_PASSWORD || 'E2eAdmin@2026'

test.use({
  baseURL: BASE_URL,
  channel: 'chrome',
  viewport: { width: 1440, height: 1000 },
})

async function login(page: Page): Promise<void> {
  await page.goto('/login')
  // The /login route is the unified sign-in page, which asks for an email.
  await page.getByLabel('邮箱').fill('admin@nuotao.com')
  await page.getByLabel('密码').fill(ADMIN_PASSWORD)

  // The submit button is inside the antd form; selecting it by type avoids
  // depending on how the label text is wrapped.
  const submit = page.locator('form button[type="submit"]')
  await expect(submit).toBeVisible({ timeout: 15000 })
  await submit.click()

  // The page tries the B2B portal first (expected 401 here) and then falls back
  // to the admin login, which ends with a full page navigation.
  await expect(page).toHaveURL(/\/dashboard/, { timeout: 25000 })
}

/** Open the OMS order list and wait for rows. */
async function openOrders(page: Page): Promise<void> {
  await page.goto('/oms/orders')
  await expect(page.getByText('统一订单')).toBeVisible()
  // antd renders a hidden measurement row first; only .ant-table-row holds data.
  await expect(page.locator('tbody tr.ant-table-row').first()).toBeVisible({
    timeout: 20000,
  })
}

/** Tick the first `count` selectable rows. */
async function selectRows(page: Page, count: number): Promise<void> {
  for (let index = 0; index < count; index += 1) {
    const checkbox = page
      .locator('tbody tr.ant-table-row')
      .nth(index)
      .locator('input[type="checkbox"]')
    await expect(checkbox).toBeEnabled()
    await checkbox.check()
  }
}

async function pickTargetStatus(page: Page, status: string): Promise<void> {
  // The target field is the second combobox in the batch form (dimension first).
  const select = page.locator('.ant-modal .ant-select').nth(1)
  await select.click()
  await page.locator('.ant-select-item-option', { hasText: status }).first().click()
}

test('batch panel refuses to submit without the confirmation checkbox', async ({
  page,
}) => {
  const requests: string[] = []
  page.on('request', (request) => {
    if (request.url().includes('/oms/orders/batch/status')) {
      requests.push(request.method())
    }
  })

  await login(page)
  await openOrders(page)
  await selectRows(page, 2)

  await page.getByRole('button', { name: /批量变更/ }).click()
  await expect(page.locator('.ant-modal')).toBeVisible()
  await pickTargetStatus(page, 'confirmed')

  // Submit without ticking the confirmation box: the form must block it.
  await page.locator('.ant-modal form button[type="submit"]').click()
  await expect(
    page.locator('.ant-modal').getByText('必须确认后才能提交'),
  ).toBeVisible()

  // Nothing may reach the backend: a request here would mean the guard is
  // cosmetic.
  expect(requests).toEqual([])
  await expect(page.locator('.ant-modal')).toBeVisible()
})

test('a batch runs, reports success and clears its key', async ({ page }) => {
  await login(page)
  await openOrders(page)
  await selectRows(page, 2)

  await page.getByRole('button', { name: /批量变更/ }).click()
  await pickTargetStatus(page, 'confirmed')
  await page
    .locator('.ant-modal')
    .getByLabel('我确认这些订单都将变更为所选目标状态')
    .check()

  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes('/oms/orders/batch/status') &&
      response.request().method() === 'POST',
  )
  await page.locator('.ant-modal form button[type="submit"]').click()

  const response = await responsePromise
  expect(response.status()).toBe(200)
  const key = response.request().headers()['idempotency-key']
  expect(key, 'the browser must send the Idempotency-Key header').toBeTruthy()

  await expect(page.locator('.ant-modal').getByText('成功').first()).toBeVisible()
  await expect(page.locator('.ant-modal').getByText('批次标识').first()).toBeVisible()

  // The batch reached a final state, so its key must not be kept for reuse.
  const stored = await page.evaluate(() =>
    sessionStorage.getItem('oms.batch.pending'),
  )
  expect(stored).toBeNull()
})

test('a retried request reuses the same batch key', async ({ page }) => {
  const keys: Array<string | undefined> = []

  // Fail the first submission after the browser has sent it: that is exactly
  // the "response was lost" case where a new key would re-run the batch.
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
  await page
    .locator('.ant-modal')
    .getByLabel('我确认这些订单都将变更为所选目标状态')
    .check()

  // First attempt: the network fails, so the panel reports the error.
  await page.locator('.ant-modal form button[type="submit"]').click()
  await expect(page.locator('.ant-modal').getByText(/网络或服务异常/)).toBeVisible()

  // The key survives the failure: retrying must reuse it, not mint a new one.
  const stored = await page.evaluate(() =>
    sessionStorage.getItem('oms.batch.pending'),
  )
  expect(stored, 'the pending key must survive a failed attempt').not.toBeNull()

  // Second attempt with the same selection and target.
  await page.locator('.ant-modal form button[type="submit"]').click()
  await expect(page.locator('.ant-modal').getByText('成功').first()).toBeVisible({
    timeout: 15000,
  })

  expect(keys.length).toBeGreaterThanOrEqual(2)
  expect(keys[0]).toBeTruthy()
  expect(keys[1]).toBe(keys[0])
})
