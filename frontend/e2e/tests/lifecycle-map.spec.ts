import { expect, test, type Page } from '@playwright/test';

import { expectAccessible, resetLanguage, signInAs } from './helpers';

/**
 * WP-048a S4 (REQ-WF-007): Admin › Incidents › Life cycle shows the draft's moves as a diagram
 * beside the table, axe clean, and mirrored right to left in Arabic.
 *
 * Suite-owned data only: when the tenant has no draft, the suite starts one (a copy of the
 * published version) and throws it away afterwards. A draft an admin already has is used as it
 * is and never changed. The language is put back by resetLanguage.
 */

const BASE = '/incidents/settings/lifecycles/standard';

interface Versions {
  settings_version: number;
  items: { number: number; state: string }[];
}

async function call(page: Page, method: string, path: string, body?: unknown, version?: number) {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as { csrf_token: string };
  const headers: Record<string, string> = { 'X-CSRF-Token': me.csrf_token };
  if (version !== undefined) headers['If-Match'] = `"${String(version)}"`;
  return page.request.fetch(`/api/v1${path}`, { method, data: body, headers });
}

async function versions(page: Page): Promise<Versions> {
  return (await (await page.request.get(`/api/v1${BASE}/versions`)).json()) as Versions;
}

async function openDiagram(page: Page, label: string) {
  await page.goto('/admin/incidents/lifecycle');
  await expect(
    page.getByTestId('lifecycle-draft'),
    'no draft life cycle to show: the suite could neither find one nor start one',
  ).toBeVisible();
  await page.getByTestId('lifecycle-show-map').click();
  await expect(page.getByText(label, { exact: true })).toBeVisible();
  const map = page.getByTestId('lifecycle-map');
  await expect(map).toBeVisible();
  await expect(map.locator('.react-flow__node').first()).toBeVisible();
  expect(Number(await map.getAttribute('data-moves'))).toBeGreaterThan(0);
  return map;
}

test('REQ-WF-007: the life cycle diagram is axe clean, and mirrored in Arabic', async ({
  browser,
}) => {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, 'admin', '/admin/incidents/lifecycle');
  let started = false;
  try {
    const now = await versions(page);
    if (!now.items.some((v) => v.state === 'draft')) {
      const made = await call(page, 'POST', `${BASE}/versions`, undefined, now.settings_version);
      expect(made.status(), `could not start a draft: ${await made.text()}`).toBe(201);
      started = true;
    }
    await openDiagram(page, 'Show the diagram');
    await expectAccessible(page, 'life cycle diagram');

    const me = (await (await page.request.get('/api/v1/auth/me')).json()) as {
      user: { id: string };
    };
    const user = (await (await page.request.get(`/api/v1/users/${me.user.id}`)).json()) as {
      version: number;
    };
    const arabic = await call(
      page,
      'PATCH',
      `/users/${me.user.id}`,
      { ui_locale: 'ar' },
      user.version,
    );
    expect(arabic.status(), await arabic.text()).toBe(200);
    await openDiagram(page, 'إظهار المخطط');
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expectAccessible(page, 'life cycle diagram (Arabic)');
  } finally {
    await resetLanguage(page);
    if (started) {
      const left = await versions(page);
      const gone = await call(page, 'DELETE', `${BASE}/draft`, undefined, left.settings_version);
      expect([204, 404]).toContain(gone.status());
    }
    await context.close();
  }
});
