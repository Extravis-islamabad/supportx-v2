import { expect, type Page, test } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

/**
 * WP-065 I1 and I3 (ADR-059): an admin adds a REST source (its address and sign-in), sets its
 * credential (never shown again), and runs it. The run acts as the source's own identity; its
 * address is on a test host that never resolves, so it fails with a label, arriving live, and
 * changes nothing.
 *
 * Suite data only: the source's name carries a stamp, so reruns never meet each other.
 */

const LIVE = { timeout: 5_000 };
const WORKER = { timeout: 60_000 }; // the core's worker picks a queued run up within its tick

/**
 * The open dropdown's option, by its exact label. antd also renders a hidden accessibility
 * listbox whose `option` nodes are never visible, and `getByRole('option')` resolves to one
 * (#1069's Stack smoke timed out on it; erasures.spec.ts has the same note). The last match:
 * a dropdown still closing keeps its option for a moment, and the newest one is appended last.
 */
function option(page: Page, label: string) {
  return page
    .locator(
      `.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option[title="${label}"]`,
    )
    .last();
}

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
  await dialog
    .getByTestId('import-source-url')
    .fill('https://graph.example.test/v1.0/deviceManagement/managedDevices?$top=100');
  await dialog.getByTestId('import-source-target').click();
  await option(page, 'Assets').click();
  await dialog.getByTestId('import-source-column-0').click();
  await option(page, 'Serial number').click();
  await dialog.getByTestId('import-source-match').click();
  await option(page, 'Serial number').click();
  await dialog.getByTestId('import-source-schedule').click();
  await option(page, 'Every hour').click();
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

  // Run now: queued as the source's identity, then failed with a label (the host never resolves).
  await drawer.getByTestId('import-source-run').click();
  const runs = drawer.getByTestId('import-source-runs');
  await expect(runs).toContainText("The API couldn't be reached.", WORKER);
  await expect(runs).not.toContainText('import_rest_');
  await expectAccessible(page, 'import source drawer');
});
