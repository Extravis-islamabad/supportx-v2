import { expect, test, type Browser, type Page } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

/**
 * WP-065 B3 demo journey (the DIBPL bid, 8 Jan): a software purchase order, ordered, is received
 * in the console's receive dialog, and the licence it makes is named in the result. A second
 * screen on the order sees "Received" without a refresh (rule c).
 *
 * Suite data only: a fresh vendor, software title and order through the public API; the order is
 * submitted (approved at once until B2) and marked ordered through the API too, so the journey
 * spends its time on what the demo shows: receiving.
 */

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

/** An ordered purchase order for 50 seats of a fresh software title; its ID. */
async function orderedSoftware(page: Page, stamp: string): Promise<string> {
  const vendor = await post(page, '/procurement/vendors', { name: `E2E Microsoft ${stamp}` });
  const title = await post(page, '/software/titles', { name: `E2E Microsoft 365 ${stamp}` });
  const order = await post(page, '/procurement/purchase-orders', {
    title: `E2E licences ${stamp}`,
    vendor_id: vendor.body.id,
    lines: [
      {
        kind: 'software',
        item_text: `Microsoft 365 E3 ${stamp}`,
        product_id: title.body.id,
        quantity: 50,
        unit_cost: '7000',
      },
    ],
  });
  const id = String(order.body.id);
  const submitted = await post(page, `/procurement/purchase-orders/${id}/submit`, {}, order.etag);
  await post(page, `/procurement/purchase-orders/${id}/mark_ordered`, {}, submitted.etag);
  return id;
}

test('purchase order: software received in the dialog makes its licence, live elsewhere', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const stamp = String(Date.now());
  const store = await open(browser, '/purchasing');
  try {
    const id = await orderedSoftware(store.page, stamp);
    const watcher = await open(browser, `/purchasing/orders/${id}`);
    try {
      await store.page.goto(`/purchasing/orders/${id}`);
      await expect(store.page.getByTestId('purchase-order-header-status')).toHaveText('Ordered');

      await store.page.getByTestId('purchase-order-receive').click();
      const dialog = store.page.getByTestId('purchase-order-receive-dialog');
      await expect(dialog.getByTestId('purchase-order-receive-line')).toContainText(
        '50 of 50 still to come',
      );
      await expectAccessible(store.page, 'receive goods dialog');
      await store.page.getByTestId('purchase-order-receive-save').click();

      const result = store.page.getByTestId('purchase-order-receive-result');
      await expect(result.getByTestId('purchase-order-receive-made')).toHaveText('Licences made');
      await expect(result.getByTestId('purchase-order-receive-licence')).toContainText('50 seats');
      await store.page.getByTestId('purchase-order-receive-close').click();
      await expect(store.page.getByTestId('purchase-order-header-status')).toHaveText('Received');

      // The other screen follows without a refresh.
      await expect(watcher.page.getByTestId('purchase-order-header-status')).toHaveText(
        'Received',
        LIVE,
      );
    } finally {
      await watcher.context.close();
    }
  } finally {
    await store.context.close();
  }
});
