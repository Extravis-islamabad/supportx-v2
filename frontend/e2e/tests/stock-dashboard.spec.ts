import { expect, test, type Request } from '@playwright/test';

import { signInAs } from './helpers';

/**
 * BID-056 end to end: the built-in "Stock and inventory" dashboard opens with its key numbers and
 * stock reports, and the filter bar's site makes it one stockroom: every stock tile asks again,
 * narrowed to that site (the console ANDs `site_id = <site>` into each widget's report).
 *
 * Read-only: nothing is created or changed, so the run is the same on any seeded stack.
 */

const LIVE = { timeout: 8_000 };

interface RunBody {
  definition?: { entity?: string; filter?: unknown };
}

function bodyOf(request: Request): RunBody {
  try {
    return (request.postDataJSON() ?? {}) as RunBody;
  } catch {
    return {};
  }
}

test('the stock dashboard shows its tiles and one stockroom by the site filter', async ({
  page,
}) => {
  test.setTimeout(90_000);
  await signInAs(page, 'admin', '/dashboards/builtin%3Astock');
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  await expect(page.getByTestId('dashboard-title')).toHaveText('Stock and inventory');
  for (const id of [
    'stock_below_minimum_count',
    'stock_units_total',
    'assets_total',
    'report_stock_below_minimum',
    'report_stock_by_product_and_site',
    'report_assets_by_product_and_state',
  ]) {
    await expect(page.getByTestId(`widget-${id}`)).toBeVisible(LIVE);
  }

  // Pick a site in the filter bar: the stock tiles ask again, each narrowed to it.
  const asked: RunBody[] = [];
  page.on('request', (request) => {
    if (request.method() === 'POST' && request.url().includes('/api/v1/reports/run')) {
      asked.push(bodyOf(request));
    }
  });
  await page.getByTestId('dashboard-filter-site').click();
  const list = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden)').last();
  await list.locator('.ant-select-item-option').first().click();
  await expect
    .poll(
      () =>
        asked.filter(
          (b) =>
            b.definition?.entity === 'consumable_stock' &&
            JSON.stringify(b.definition.filter ?? null).includes('"site_id"'),
        ).length,
      LIVE,
    )
    .toBeGreaterThanOrEqual(2); // the below-minimum and units-in-stock tiles at least
  await expect(page.getByTestId('widget-stock_units_total')).toBeVisible();
});
