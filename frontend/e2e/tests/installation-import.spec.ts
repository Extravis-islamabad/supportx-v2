import { expect, test, type Page } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

/**
 * BID-002: installed software comes in by import. An admin uploads a file of what is installed
 * on a fresh laptop; the asset's Software tab lists the title as "Imported", and the catalogue's
 * Unidentified view lists the new title. Suite data only: every name carries a stamp.
 */

const LIVE = { timeout: 5_000 };
const WORKER = { timeout: 60_000 }; // the core's worker picks a queued run up within its tick

async function headersFor(page: Page): Promise<Record<string, string>> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as { csrf_token: string };
  return { 'X-CSRF-Token': me.csrf_token };
}

test('installed software from a file: on the asset as imported, in the Unidentified view', async ({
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
  const product = await page.request.post('/api/v1/assets/products', {
    data: { product_type_id: laptop?.id, name: `E2E install laptop ${stamp}` },
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(product.status(), await product.text()).toBe(201);
  const asset = await page.request.post('/api/v1/assets', {
    data: {
      name: `E2E install ${stamp}`,
      product_id: ((await product.json()) as { id: string }).id,
      serial_number: `E2E-IN-${stamp}`,
    },
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(asset.status(), await asset.text()).toBe(201);
  const assetId = ((await asset.json()) as { id: string }).id;

  const title = `E2E Editor ${stamp}`;
  const csv = `Device,Software,Version\nE2E-IN-${stamp},${title},3.2\n`;
  const query = new URLSearchParams({
    target: 'assets.installation',
    name: `e2e-installations-${stamp}.csv`,
    mode: 'add',
    dry_run: 'false',
  });
  for (const key of ['device', 'title', 'version']) query.append('mapping', key);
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

  await page.goto(`/assets/${assetId}?tab=software`);
  const software = page.getByTestId('asset-software');
  await expect(software).toContainText(title, LIVE);
  await expect(software).toContainText('Imported');
  await expectAccessible(page, "an asset's imported software");

  await page.goto('/software?tab=titles');
  await page.getByTestId('software-views').getByText('Unidentified').click();
  await expect(page.getByText(title)).toBeVisible(LIVE);
});
