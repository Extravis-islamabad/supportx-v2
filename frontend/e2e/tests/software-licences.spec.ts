import { expect, test, type Page } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

const LIVE = { timeout: 5_000 };

interface Me {
  csrf_token: string;
}

/** A software title of its own (suite data only), made through the public API. */
async function newTitle(page: Page, name: string): Promise<void> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const made = await page.request.post('/api/v1/software/titles', {
    data: { name },
    headers: { 'X-CSRF-Token': me.csrf_token, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
}

/**
 * WP-065 L2 journey (REQ-SAM-010, -011): an admin adds a volume licence with a key; the list shows
 * the key only as a count; revealing it shows the key once, in a dialog (audited on the server).
 */
test('software licences: add a licence with a key, masked in the list, revealed once', async ({
  page,
  browser,
}) => {
  test.setTimeout(180_000);
  const name = `E2E Suite ${String(Date.now())}`;
  const key = `E2E-${String(Date.now()).slice(-8)}-KEY`;
  await signInAs(page, 'admin', '/software');
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  await newTitle(page, name);

  await page.getByTestId('licence-add').click();
  await page.getByTestId('licence-title').click();
  await page.locator('#licence-title').fill(name); // the server searches titles by name
  await page.locator('.ant-select-dropdown:visible').getByTitle(name).click();
  await page.getByTestId('licence-type').click();
  await page.locator('.ant-select-dropdown:visible').getByTitle('Volume').click();
  await page.locator('#licence-quantity').fill('25');
  await page.getByTestId('licence-keys').fill(key);
  await page.getByTestId('licence-dialog').getByRole('button', { name: 'Save' }).click();

  const row = page.locator('tr').filter({ hasText: name });
  await expect(row).toBeVisible(LIVE);
  await expect(row).toContainText('25');
  await expect(row).toContainText('1 key');
  await expect(row).not.toContainText(key); // never in the list (REQ-SAM-011 AC1)
  await expectAccessible(page, 'software licences');

  await row.getByRole('button', { name: 'Reveal' }).click();
  const shown = page.getByTestId('licence-revealed');
  await expect(shown).toContainText(key);
  await shown.getByRole('button', { name: 'Close' }).click();
  await expect(page.getByText(key)).toHaveCount(0); // gone with the dialog

  // QA-1221-5 / QA-1222: a technician (software.view only) opens the licence read-only, in a
  // real browser where CSS applies: no Save at all, Close only, every field off, no key.
  const viewer = await browser.newContext();
  const tech = await viewer.newPage();
  try {
    await signInAs(tech, 'tech', '/software');
    const techRow = tech.locator('tr').filter({ hasText: name });
    await expect(techRow).toBeVisible(LIVE);
    await expect(techRow.getByRole('button', { name: 'Reveal' })).toHaveCount(0);
    await techRow.getByRole('button', { name }).click();
    const dialog = tech.getByRole('dialog').filter({ has: tech.getByTestId('licence-keys') });
    await expect(dialog).toBeVisible(LIVE);
    await expect(dialog.getByRole('button', { name: 'Save' })).toHaveCount(0);
    await expect(dialog.getByTestId('licence-close')).toBeVisible();
    await expect(dialog.getByTestId('licence-keys')).toBeDisabled();
    await expect(dialog.locator('#licence-quantity')).toBeDisabled();
    await expect(dialog).toContainText('1 key'); // kept keys as a count, never the key
    await expect(dialog).not.toContainText(key);
    await dialog.getByTestId('licence-close').click();
    await expect(dialog).toHaveCount(0);
  } finally {
    await viewer.close();
  }
});
