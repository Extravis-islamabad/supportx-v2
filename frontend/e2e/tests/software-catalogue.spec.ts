import { expect, test, type Browser } from '@playwright/test';

import { expectAccessible, signInAs } from './helpers';

const LIVE = { timeout: 5_000 };

async function open(browser: Browser, path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, 'admin', path);
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  return { context, page };
}

/**
 * WP-065 L1 journey (REQ-SAM-001..003): an admin adds a manufacturer and a title, which a second
 * open screen shows without a refresh; the title is changed to Prohibited and appears in the
 * Prohibited view, again live on the other screen.
 */
test('software catalogue: add a manufacturer and a title, make it prohibited, all live', async ({
  browser,
}) => {
  test.setTimeout(180_000);
  const stamp = String(Date.now());
  const maker = `E2E Maker ${stamp}`;
  const name = `E2E Tool ${stamp}`;
  const editor = await open(browser, '/software');
  const watcher = await open(browser, '/software');
  try {
    // The manufacturer.
    await editor.page.getByRole('tab', { name: 'Manufacturers' }).click();
    await editor.page.getByTestId('software-manufacturer-add').click();
    await editor.page.getByTestId('software-manufacturer-name').fill(maker);
    await editor.page
      .getByTestId('software-manufacturer-dialog')
      .getByRole('button', { name: 'Save' })
      .click();
    await expect(editor.page.getByText(maker)).toBeVisible();

    // The title, unidentified until classified.
    await editor.page.getByRole('tab', { name: 'Titles' }).click();
    await editor.page.getByTestId('software-title-add').click();
    await editor.page.getByTestId('software-title-name').fill(name);
    await editor.page.getByTestId('software-title-manufacturer').click();
    await editor.page.locator('.ant-select-dropdown:visible').getByTitle(maker).click();
    await editor.page
      .getByTestId('software-title-dialog')
      .getByRole('button', { name: 'Save' })
      .click();
    const row = editor.page.locator('tr').filter({ hasText: name });
    await expect(row).toBeVisible();
    await expect(row).toContainText(maker);
    await expectAccessible(editor.page, 'software titles');

    // The other screen shows it with no refresh (rule 5c).
    // Licences is the Software page's first tab since WP-065 L2: the catalogue is on Titles.
    await watcher.page.getByRole('tab', { name: 'Titles' }).click();
    await watcher.page.getByTestId('software-search').fill(name);
    await watcher.page.getByTestId('software-search').press('Enter');
    await expect(watcher.page.locator('tr').filter({ hasText: name })).toBeVisible(LIVE);
    await watcher.page.getByTestId('software-views').getByText('Prohibited').click();
    await expect(watcher.page.locator('tr').filter({ hasText: name })).toHaveCount(0);

    // Classified as prohibited: into the Prohibited view, live there too.
    await row.getByRole('button', { name }).click();
    // The select's wrapper, not its input: a chosen value ("Unidentified") covers the input.
    await editor.page.getByTestId('software-title-type').click();
    await editor.page.locator('.ant-select-dropdown:visible').getByTitle('Prohibited').click();
    await editor.page
      .getByTestId('software-title-dialog')
      .getByRole('button', { name: 'Save' })
      .click();
    await expect(row).toContainText('Prohibited');
    await expect(watcher.page.locator('tr').filter({ hasText: name })).toBeVisible(LIVE);
  } finally {
    await editor.context.close();
    await watcher.context.close();
  }
});
