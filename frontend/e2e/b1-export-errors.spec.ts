/**
 * B1 order export error messages — technical-debt fix, separate delivery.
 *
 * The export threw `ApiError(String(detail))`, so a structured backend error
 * showed the operator `[object Object]`. These cases pin the readable message
 * for each documented failure and assert that a failed response never starts a
 * download. The backend is not involved: this is the client's handling of an
 * error response, so a controlled response is the right tool.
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
  await page.locator('form button[type="submit"]').click()
  await expect(page).toHaveURL(/\/dashboard/, { timeout: 25000 })
}

async function openOrders(page: Page): Promise<void> {
  await page.goto('/oms/orders')
  await expect(page.locator('tbody tr.ant-table-row').first()).toBeVisible({
    timeout: 20000,
  })
}

async function exportWith(
  page: Page,
  status: number,
  body: unknown,
): Promise<void> {
  await page.route('**/oms/orders/export*', async (route) => {
    await route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
    })
  })
  await openOrders(page)
  await page.getByRole('button', { name: /导出/ }).click()
}

/** The raw object must never reach the operator. */
async function expectNoRawObject(page: Page): Promise<void> {
  await expect(page.getByText('[object Object]')).toHaveCount(0)
}

test('403 shows the permission wording and the backend message', async ({ page }) => {
  let downloaded = false
  page.on('download', () => {
    downloaded = true
  })

  await login(page)
  await exportWith(page, 403, {
    detail: { code: 'FORBIDDEN', message: '需要导出权限' },
  })

  await expect(page.getByText(/无权导出/)).toBeVisible()
  await expect(page.getByText(/需要导出权限/)).toBeVisible()
  await expectNoRawObject(page)
  expect(downloaded, 'a failed export must not download').toBe(false)
})

test('400 (row ceiling) shows the limit wording and the backend message', async ({
  page,
}) => {
  await login(page)
  await exportWith(page, 400, {
    detail: { code: 'EXPORT_LIMIT_EXCEEDED', message: '超过 10000 行上限' },
  })

  await expect(page.getByText(/导出超出上限/)).toBeVisible()
  await expect(page.getByText(/超过 10000 行上限/)).toBeVisible()
  await expectNoRawObject(page)
})

test('413 is reported readably rather than as a raw object', async ({ page }) => {
  await login(page)
  await exportWith(page, 413, {
    detail: { code: 'EXPORT_LIMIT_EXCEEDED', message: '批次超出导出上限' },
  })

  // No status-specific wording exists for 413, so the code leads the message.
  await expect(page.getByText(/EXPORT_LIMIT_EXCEEDED/)).toBeVisible()
  await expect(page.getByText(/批次超出导出上限/)).toBeVisible()
  await expectNoRawObject(page)
})

test('a plain structured error still shows its message', async ({ page }) => {
  await login(page)
  await exportWith(page, 500, {
    detail: { code: 'INTERNAL_ERROR', message: '订单来源暂不可用' },
  })

  await expect(page.getByText(/INTERNAL_ERROR/)).toBeVisible()
  await expect(page.getByText(/订单来源暂不可用/)).toBeVisible()
  await expectNoRawObject(page)
})
