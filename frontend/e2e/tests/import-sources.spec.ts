import { expect, test, type Page } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

const LIVE = { timeout: 5_000 };
// The core's import job picks a queued run up every 30 s (system__imports): allow three turns.
const RUN = { timeout: 90_000 };

interface Me {
  csrf_token: string;
}

interface Source {
  id: string;
}

/** A REST import source of the suite's own (no credential), made through the public API. */
async function newSource(page: Page, name: string): Promise<Source> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const made = await page.request.post('/api/v1/discovery/sources', {
    data: {
      name,
      connector: 'rest',
      target: 'assets.asset',
      mode: 'add_update',
      match_key: 'serial_number',
      mapping: ['serial_number', 'name'],
      schedule_minutes: null,
    },
    headers: { 'X-CSRF-Token': me.csrf_token, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
  return (await made.json()) as Source;
}

/**
 * WP-065 I1 journey (ADR-059): an admin opens an import source, runs it now, and the run shows up
 * live with a human failure label. No connector reads yet (I2 file drops, I3 REST), so the run
 * fails as "connection can't read yet", never a raw code.
 */
test('import sources: run a source now, the failed run is labelled live', async ({ page }) => {
  test.setTimeout(180_000);
  const name = `E2E source ${String(Date.now())}`;
  await signInAs(page, 'admin', '/admin/import-sources');
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  const source = await newSource(page, name);

  const row = page.getByTestId(`import-source-${source.id}`);
  await expect(row).toBeVisible(LIVE); // live: made through the API, no reload
  await expect(page.getByTestId('import-sources')).not.toContainText('assets.asset'); // a label
  await expectAccessible(page, 'import sources');

  await row.click();
  const drawer = page.getByTestId('import-source-drawer');
  await expect(drawer).toBeVisible();
  await drawer.getByTestId('import-source-run').click();

  const runs = drawer.getByTestId('import-source-runs');
  await expect(runs).toContainText('Failed', RUN);
  await expect(runs).toContainText("This source's connection can't read yet.");
  await expect(runs).not.toContainText('import_connector_unavailable');
});
