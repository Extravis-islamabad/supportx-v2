import { expect, test, type Page } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

/**
 * BID-047 (D-246): a row an asset import held for a person is decided on its own page. Two
 * assets exist; a file row carries the first one's serial with the second one's name, so the
 * import holds it. The admin opens the run's rows, reads why in words, and applies the row to
 * the asset holding the serial (the only target offered); the row reads as applied and none
 * remain. Suite data only: every name and serial carries a stamp.
 */

const LIVE = { timeout: 5_000 };
const WORKER = { timeout: 60_000 }; // the core's worker picks a queued run up within its tick

interface Me {
  csrf_token: string;
}

async function headersFor(page: Page): Promise<Record<string, string>> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  return { 'X-CSRF-Token': me.csrf_token };
}

async function newAsset(
  page: Page,
  productId: string,
  name: string,
  serial: string,
): Promise<{ id: string; tag: string }> {
  const made = await page.request.post('/api/v1/assets', {
    data: { name, product_id: productId, serial_number: serial },
    headers: { ...(await headersFor(page)), 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
  return (await made.json()) as { id: string; tag: string };
}

test('rows to review: a serial conflict is read in words and applied to its asset', async ({
  page,
}) => {
  test.setTimeout(180_000);
  const stamp = String(Date.now());
  await signInAs(page, 'admin', '/assets');
  const headers = await headersFor(page);
  const types = (await (await page.request.get('/api/v1/assets/product-types')).json()) as {
    id: string;
    api_name: string;
  }[];
  const laptop = types.find((x) => x.api_name === 'laptop');
  expect(laptop, 'the catalogue has the laptop type').toBeDefined();
  const productName = `E2E review laptop ${stamp}`;
  const product = await page.request.post('/api/v1/assets/products', {
    data: { product_type_id: laptop?.id, name: productName },
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(product.status(), await product.text()).toBe(201);
  const productId = ((await product.json()) as { id: string }).id;
  const alpha = await newAsset(page, productId, `E2E Alpha ${stamp}`, `E2E-A-${stamp}`);
  await newAsset(page, productId, `E2E Beta ${stamp}`, `E2E-B-${stamp}`);

  // The file: Beta's name with Alpha's serial, which the import holds for a person.
  const csv = `Name,Product,Serial number\nE2E Beta ${stamp},${productName},E2E-A-${stamp}\n`;
  const query = new URLSearchParams({
    target: 'assets.asset',
    name: `e2e-review-${stamp}.csv`,
    mode: 'add_update',
    match_key: 'serial_number',
    dry_run: 'false',
  });
  for (const key of ['name', 'product', 'serial_number']) query.append('mapping', key);
  const started = await page.request.post(`/api/v1/imports/runs?${query.toString()}`, {
    data: csv,
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID(), 'Content-Type': 'text/csv' },
  });
  expect(started.status(), await started.text()).toBe(201);
  const runId = ((await started.json()) as { id: string }).id;
  await expect
    .poll(
      async () =>
        (
          (await (await page.request.get(`/api/v1/imports/runs/${runId}`)).json()) as {
            status: string;
          }
        ).status,
      WORKER,
    )
    .toBe('done');

  await page.goto(`/admin/import-sources/runs/${runId}/review`);
  const rows = page.getByTestId('import-review-rows');
  await expect(rows).toContainText(
    'The serial matches one asset but the name matches another',
    LIVE,
  );
  await expect(rows).toContainText('Holds this serial');
  await expect(rows).not.toContainText('import_review_serial_name_conflict');
  await expect(page.getByTestId('import-review-left')).toHaveText('1 left to decide');
  await expectAccessible(page, 'rows to review');

  // Only the asset holding the serial is offered, so it is chosen already.
  await page.getByTestId('import-review-merge').click();
  await expect(rows).toContainText('Applied', LIVE);
  await expect(page.getByTestId('import-review-left')).toHaveText('All rows decided', LIVE);

  // The asset holding the serial took the row's name.
  const after = (await (await page.request.get(`/api/v1/assets/${alpha.id}`)).json()) as {
    name: string;
  };
  expect(after.name).toBe(`E2E Beta ${stamp}`);
});
