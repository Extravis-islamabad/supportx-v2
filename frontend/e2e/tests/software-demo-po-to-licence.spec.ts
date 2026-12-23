import { expect, test, type Page } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

/**
 * DIBPL demo, 8 Jan (WP-065), steps 4 and 5: a software purchase order is received, and one
 * click from the receive result opens the licence it made: its seats, the purchase order it came
 * from, and its agreement document (Annexure B item 24), uploaded, scanned and ready live.
 *
 * Suite data only: a fresh vendor, title and order through the public API, submitted and marked
 * ordered there too, so the journey spends its time on what the demo shows.
 */

const LIVE = { timeout: 5_000 };
const SCAN = { timeout: 60_000 }; // ClamAV checks every upload before it is offered

interface Me {
  csrf_token: string;
}

async function post(page: Page, path: string, data: object, ifMatch?: string) {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const made = await page.request.post(`/api/v1${path}`, {
    data,
    headers: {
      'X-CSRF-Token': me.csrf_token,
      'Idempotency-Key': crypto.randomUUID(),
      ...(ifMatch === undefined ? {} : { 'If-Match': ifMatch }),
    },
  });
  expect(made.status(), await made.text()).toBeLessThan(300);
  return { body: (await made.json()) as Record<string, unknown>, etag: made.headers().etag };
}

/** An ordered purchase order for 5 Office seats; its ID and display ID. */
async function orderedOffice(page: Page, stamp: string) {
  const vendor = await post(page, '/procurement/vendors', { name: `E2E Dell ${stamp}` });
  const title = await post(page, '/software/titles', { name: `E2E Office 2024 ${stamp}` });
  const order = await post(page, '/procurement/purchase-orders', {
    title: `E2E Office licences ${stamp}`,
    vendor_id: vendor.body.id,
    lines: [
      {
        kind: 'software',
        item_text: `Office 2024 ${stamp}`,
        product_id: title.body.id,
        quantity: 5,
        unit_cost: '42000',
      },
    ],
  });
  const id = String(order.body.id);
  const submitted = await post(page, `/procurement/purchase-orders/${id}/submit`, {}, order.etag);
  // Approved at once only while the e2e tenant has no approval limits in PKR (lane B, B2): fail
  // here, clearly, rather than at a receive that never comes.
  expect(submitted.body.status).toBe('approved');
  await post(page, `/procurement/purchase-orders/${id}/mark_ordered`, {}, submitted.etag);
  return { id, displayId: String(order.body.display_id) };
}

test('demo: received software opens its licence in one click, with the order and its agreement', async ({
  page,
}) => {
  test.setTimeout(240_000);
  const stamp = String(Date.now());
  await signInAs(page, 'admin', '/purchasing');
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  const order = await orderedOffice(page, stamp);

  // Step 4: receive.
  await page.goto(`/purchasing/orders/${order.id}`);
  await page.getByTestId('purchase-order-receive').click();
  await page.getByTestId('purchase-order-receive-save').click();
  const result = page.getByTestId('purchase-order-receive-result');
  await expect(result.getByTestId('purchase-order-receive-made')).toHaveText('Licences made');
  const made = result.getByTestId('purchase-order-receive-licence');
  await expect(made).toContainText('5 seats');

  // Step 5: one click to the licence, no reload.
  await made.getByRole('link').click();
  await expect(page).toHaveURL(/\/software\?tab=licences&order=.+&licence=.+/);
  await expect(page.getByTestId('purchase-order-receive-dialog')).toHaveCount(0);
  await expect(page.getByTestId('licences-order-filter')).toContainText(order.displayId);
  // The dialog by its role: AntD puts a modal's test ID on its root wrapper, which has no box
  // of its own, so `toBeVisible` on it never passes (rc-dialog's pickAttrs).
  const dialog = page.getByRole('dialog').filter({ has: page.getByTestId('licence-quantity') });
  await expect(dialog).toBeVisible(LIVE);
  await expect(dialog.getByTestId('licence-quantity')).toHaveValue('5');
  await expect(dialog.getByTestId('licence-order')).toContainText(order.displayId);

  // Item 24: the agreement, attached here, checked and ready without a reload.
  const documents = dialog.getByTestId('licence-documents');
  await expect(documents).toBeVisible();
  await documents
    .getByTestId('licence-documents-files-drop')
    .locator('input[type="file"]')
    .setInputFiles({
      name: 'office-agreement.txt',
      mimeType: 'text/plain',
      buffer: Buffer.from('Volume licence agreement, 5 seats\n'.repeat(50)),
    });
  await expect(
    documents.getByRole('button', { name: 'Download: office-agreement.txt' }),
  ).toBeVisible(SCAN);
  await expectAccessible(page, 'licence opened from a receipt');
});
