import { expect, test } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

/**
 * WP-065 I1 (ADR-059): an admin adds an import source, sets its credential (never shown again),
 * and runs it. The run acts as the source's own identity; with no connector yet (I2/I3) it fails
 * with a label, arriving live, and changes nothing.
 *
 * Suite data only: the source's name carries a stamp, so reruns never meet each other.
 */

const LIVE = { timeout: 5_000 };
const WORKER = { timeout: 60_000 }; // the core's worker picks a queued run up within its tick

test('an import source: added, its credential kept write-only, a run labelled live', async ({
  page,
}) => {
  test.setTimeout(180_000);
  const name = `E2E EPM ${String(Date.now())}`;
  const secret = `e2e-token-${crypto.randomUUID()}`;
  await signInAs(page, 'admin', '/admin/import-sources');
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);

  // Add: a REST source into assets, matched by serial number, hourly.
  await page.getByTestId('import-source-add').click();
  const dialog = page.getByRole('dialog').filter({ has: page.getByTestId('import-source-name') });
  await expect(dialog).toBeVisible(LIVE);
  await dialog.getByTestId('import-source-name').fill(name);
  await dialog.getByTestId('import-source-target').click();
  await page.getByRole('option', { name: 'Assets' }).click();
  await dialog.getByTestId('import-source-column-0').click();
  await page.getByRole('option', { name: 'Serial number' }).click();
  await dialog.getByTestId('import-source-match').click();
  await page.getByRole('option', { name: 'Serial number' }).last().click();
  await dialog.getByTestId('import-source-schedule').click();
  await page.getByRole('option', { name: 'Every hour' }).click();
  await expectAccessible(page, 'import source dialog');
  await dialog.getByRole('button', { name: 'Save' }).click();
  const row = page.getByRole('row').filter({ hasText: name });
  await expect(row).toContainText('REST API', LIVE);
  await expect(row).toContainText('Assets');
  await expect(row).toContainText('Not set');

  // The credential goes in and never comes out.
  await row.getByRole('button', { name }).click();
  const drawer = page.getByRole('dialog').filter({ hasText: 'Recent runs' });
  await expect(drawer).toBeVisible(LIVE);
  await expect(drawer).toContainText('Runs act as this identity');
  await drawer.getByTestId('import-source-credential-value').fill(secret);
  await drawer.getByTestId('import-source-credential-save').click();
  await expect(drawer.getByTestId('import-source-credential-value')).toHaveValue('', LIVE);
  await expect(drawer.getByTestId('import-source-credential')).toContainText('API token', LIVE);
  await expect(page.locator('body')).not.toContainText(secret);

  // Run now: queued as the source's identity, then failed with a label (no connector yet).
  await drawer.getByTestId('import-source-run').click();
  const runs = drawer.getByTestId('import-source-runs');
  await expect(runs).toContainText("This source's connection can't read yet.", WORKER);
  await expect(runs).not.toContainText('import_connector_unavailable');
  await expectAccessible(page, 'import source drawer');
});
