import { expect, test, type Page } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

/**
 * BID-046: a licence held by the whole organisation goes to the trash and comes back as it was.
 * The admin opens a fresh licence, marks it "Whole organisation", saves, moves it to the trash,
 * finds it in the Trash view and restores it: back in the list with its number. Suite data only:
 * the title carries a stamp, so reruns never meet each other.
 */

const LIVE = { timeout: 5_000 };

async function headersFor(page: Page): Promise<Record<string, string>> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as { csrf_token: string };
  return { 'X-CSRF-Token': me.csrf_token };
}

test('a licence: whole organisation, to the trash and restored as it was', async ({ page }) => {
  test.setTimeout(120_000);
  const stamp = String(Date.now());
  await signInAs(page, 'admin', '/software');
  const headers = await headersFor(page);
  const title = await page.request.post('/api/v1/software/titles', {
    data: { name: `E2E licence title ${stamp}` },
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(title.status(), await title.text()).toBe(201);
  const types = (await (await page.request.get('/api/v1/software/licence-types')).json()) as {
    id: string;
    code: string | null;
  }[];
  const volume = types.find((x) => x.code === 'volume');
  expect(volume, 'the built-in volume type').toBeDefined();
  const made = await page.request.post('/api/v1/software/licences', {
    data: {
      title_id: ((await title.json()) as { id: string }).id,
      licence_type_id: volume?.id,
      quantity: 3,
    },
    headers: { ...headers, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
  const licence = (await made.json()) as { id: string; display_id: string };

  await page.goto('/software?tab=licences');
  await page.getByTestId(`licence-${licence.id}`).click();
  const dialog = page.getByTestId('licence-dialog');
  await dialog.getByTestId('licence-org-wide').check();
  await dialog.getByRole('button', { name: 'Save' }).click();
  await expect(dialog).toBeHidden(LIVE);

  await page.getByTestId(`licence-${licence.id}`).click();
  await page.getByTestId('licence-delete').click();
  await page.getByRole('tooltip').getByRole('button', { name: 'Move to trash' }).click();
  await expect(page.getByTestId(`licence-${licence.id}`)).toHaveCount(0, LIVE);

  await page.getByTestId('licences-view').getByText('Trash').click();
  await expect(page.getByTestId('licences-trash-notice')).toBeVisible(LIVE);
  await expectAccessible(page, 'licences trash');
  await page.getByTestId(`licence-restore-${licence.id}`).click();
  await expect(page.getByTestId(`licence-restore-${licence.id}`)).toHaveCount(0, LIVE);

  await page.getByTestId('licences-view').getByText('Licences').click();
  await expect(page.getByTestId(`licence-${licence.id}`)).toBeVisible(LIVE);
  const back = (await (
    await page.request.get(`/api/v1/software/licences/${licence.id}`)
  ).json()) as {
    display_id: string;
    quantity: number;
    org_wide: boolean;
  };
  expect([back.display_id, back.quantity, back.org_wide]).toEqual([licence.display_id, 3, true]);
});
