import { expect, test, type Page } from '@playwright/test';

import { signInAs } from './helpers';

/**
 * BID-001 end to end: an admin defines an asset custom field on screen (Admin › Assets ›
 * Custom fields, not only through the API); it shows on the new-asset form and, filled, on the
 * asset's record. Asset fields are never sensitive: the editor offers no such switch.
 *
 * Suite-owned data only: the field, product and asset are named "E2E …"; global-teardown
 * hard-deletes them (tooling/e2e_fixtures.py), and the field is removed here too.
 */

const LIVE = { timeout: 8_000 };
const stamp = () => String(Date.now()).slice(-7);

interface Me {
  csrf_token: string;
}

async function headers(page: Page): Promise<Record<string, string>> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  return { 'X-CSRF-Token': me.csrf_token };
}

/** Choose an option in an Ant Design select, by its exact text in the list that is open. */
async function pick(page: Page, testId: string, option: string) {
  await page.getByTestId(testId).click();
  const list = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)').last();
  await list
    .locator('.ant-select-item-option-content', { hasText: new RegExp(`^${option}$`) })
    .first()
    .click();
  await expect(list).toBeHidden();
}

/** A fresh asset of its own product with the field filled, through the public API. */
async function assetWith(page: Page, name: string, key: string, value: string) {
  const h = await headers(page);
  const types = (await (await page.request.get('/api/v1/assets/product-types')).json()) as {
    id: string;
    api_name: string;
  }[];
  const laptop = types.find((x) => x.api_name === 'laptop');
  expect(laptop, 'the catalogue has the laptop type').toBeDefined();
  const product = await page.request.post('/api/v1/assets/products', {
    data: { product_type_id: laptop?.id, name: `${name} model` },
    headers: { ...h, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(product.status(), await product.text()).toBe(201);
  const made = await page.request.post('/api/v1/assets', {
    data: {
      name,
      product_id: ((await product.json()) as { id: string }).id,
      custom: { [key]: value },
    },
    headers: { ...h, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
  return (await made.json()) as { id: string };
}

test('an admin adds an asset custom field on screen; it shows on the form and the record', async ({
  page,
}) => {
  test.setTimeout(120_000);
  const tag = stamp();
  const label = `E2E Rack slot ${tag}`;
  const key = `e2e_rack_slot_${tag}`;
  await signInAs(page, 'admin', '/admin/assets?tab=custom_fields');
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  try {
    // Admin › Assets › Custom fields: a text field, in two languages.
    await expect(page.getByText(/Fields your organisation adds to assets/)).toBeVisible();
    await page.getByTestId('cf-new').click();
    await pick(page, 'cf-type', 'Text');
    await page.getByTestId('cf-label-en').fill(label);
    await page.getByTestId('cf-label-ar').fill(`فتحة الرف ${tag}`);
    await expect(page.getByTestId('cf-sensitive')).toHaveCount(0); // never sealed (BID-001)
    await page.getByTestId('cf-save').click();
    await expect(page.getByTestId(`cf-name-${key}`)).toHaveText(label, LIVE);

    // The new-asset form offers it.
    await page.goto('/assets');
    await page.getByTestId('asset-add').click();
    await expect(page.getByTestId('asset-add-drawer')).toBeVisible();
    await expect(page.getByTestId(`asset-custom-${key}`)).toBeVisible(LIVE);

    // Filled, the asset's record shows it with its value.
    const asset = await assetWith(page, `E2E Racked ${tag}`, key, `R12-U${tag.slice(-2)}`);
    await page.goto(`/assets/${asset.id}`);
    await expect(page.getByText(label)).toBeVisible(LIVE);
    await expect(page.getByText(`R12-U${tag.slice(-2)}`)).toBeVisible();
  } finally {
    // The field goes now; the asset and product with the suite's teardown ("E2E …").
    const h = await headers(page);
    const fields = (await (
      await page.request.get('/api/v1/custom-fields', { params: { entity: 'asset' } })
    ).json()) as { id: string; key: string; version: number }[];
    const mine = fields.find((f) => f.key === key);
    if (mine) {
      await page.request.delete(`/api/v1/custom-fields/${mine.id}`, {
        headers: { ...h, 'If-Match': `"${String(mine.version)}"` },
      });
    }
  }
});
