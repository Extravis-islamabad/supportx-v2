import { expect, test, type Browser, type Page } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

const LIVE = { timeout: 5_000 };

interface Me {
  csrf_token: string;
}

async function open(browser: Browser, path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, 'admin', path);
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  return { context, page };
}

/** A fresh vendor (suite data only), made through the public API. */
async function newVendor(page: Page, name: string): Promise<void> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const made = await page.request.post('/api/v1/procurement/vendors', {
    data: { name },
    headers: { 'X-CSRF-Token': me.csrf_token, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
}

/** A fresh live cost centre (suite data only, D-231), made through the public API. */
async function newCostCentre(page: Page, code: string): Promise<void> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const made = await page.request.post('/api/v1/organization/cost-centres', {
    data: { code, names: { en: `E2E branch ${code}` } },
    headers: { 'X-CSRF-Token': me.csrf_token, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
}

/**
 * WP-065 B1 journey (PUR-005..008; the bid's mock 09): a buyer raises a purchase order with 18 %
 * sales tax, adds an item with its price (line total, subtotal, tax and total follow), submits it
 * (approved at once: no approval stages until B2), and a second screen on the list sees the order
 * and its new status without a refresh.
 */
test('purchase order: raised, priced with sales tax, submitted, live on the list', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const stamp = String(Date.now());
  const vendor = `E2E Dell ${stamp}`;
  const title = `E2E laptops for the Lahore branch ${stamp}`;
  const buyer = await open(browser, '/purchasing');
  const watcher = await open(browser, '/purchasing');
  try {
    await newVendor(buyer.page, vendor);
    // 0271: the order names a real cost centre, picked by ID (the bid's spend by cost centre).
    const centre = `E2E-${stamp}`;
    await newCostCentre(buyer.page, centre);

    // A new order: its fields, then the record opens.
    await buyer.page.getByTestId('purchase-orders-new').click();
    const form = buyer.page.getByTestId('purchase-order-form');
    await form.getByTestId('purchase-order-form-title').fill(title);
    await form.getByTestId('purchase-order-form-vendor').click();
    await buyer.page.keyboard.type(vendor);
    await buyer.page.locator('.ant-select-item-option', { hasText: vendor }).click();
    await form.getByTestId('purchase-order-form-tax').fill('18');
    await form.getByTestId('purchase-order-form-cost-centre').click();
    await buyer.page.keyboard.type(centre);
    await buyer.page.locator('.ant-select-item-option', { hasText: centre }).click();
    await buyer.page.getByTestId('purchase-order-save').click();
    await expect(buyer.page.getByTestId('purchase-order-header-status')).toHaveText('Draft');
    await expect(buyer.page.getByTestId('purchase-order-title')).toHaveText(title);
    await expect(buyer.page.getByTestId('purchase-order-panel')).toContainText(centre);

    // The watcher's list shows it without a refresh (rule c).
    await watcher.page.getByTestId('purchase-orders-search').fill(stamp);
    const row = watcher.page.getByTestId('purchase-orders-table').locator('tr', { hasText: title });
    await expect(row).toBeVisible(LIVE);

    // An item with its price: the totals follow (20 x 350,000 + 18 %).
    await buyer.page.getByTestId('purchase-order-line-add').click();
    const dialog = buyer.page.getByTestId('purchase-order-line-dialog');
    await dialog.getByTestId('purchase-order-line-item').fill('Dell Latitude 5450 laptop');
    await dialog.getByTestId('purchase-order-line-quantity').fill('20');
    await dialog.getByTestId('purchase-order-line-price').fill('350000');
    await buyer.page.getByTestId('purchase-order-line-save').click();
    const lines = buyer.page.getByTestId('purchase-order-lines');
    await expect(lines.getByText('Dell Latitude 5450 laptop')).toBeVisible();
    await expect(lines.getByTestId('purchase-order-line-received')).toHaveText('0 of 20');
    await expect(buyer.page.getByTestId('purchase-order-total')).toContainText('8,260,000');
    await expectAccessible(buyer.page, 'purchase order record');

    // Submitted: approved at once (no stages until B2); the watcher's row follows live.
    await buyer.page.getByTestId('purchase-order-submit').click();
    await expect(buyer.page.getByTestId('purchase-order-header-status')).toHaveText('Approved');
    await expect(row.getByText('Approved')).toBeVisible(LIVE);
  } finally {
    await buyer.context.close();
    await watcher.context.close();
  }
});
