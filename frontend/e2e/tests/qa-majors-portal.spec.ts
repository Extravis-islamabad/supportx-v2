import { expect, test, type Browser, type Page } from '@playwright/test';

import { PORTAL_URL } from '../stack';
import { signInAs } from './helpers';

/**
 * QA 12-09 Majors in the portal (part 3), as regressions: a fixed major must never come back
 * silently. Test names start with the QA report's IDs (2026-12-09-qa/part3-bugs.md).
 *
 * Suite-owned data only: the requester's incident is "E2E …" and goes to the trash at the end
 * (global-teardown removes it).
 */

const LIVE = { timeout: 8_000 };

async function open(browser: Browser, user: 'admin' | 'limited', path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, user, path);
  return { context, page };
}

/** The API as the page's signed-in user (same session cookie, CSRF header, If-Match). */
async function call(
  page: Page,
  method: string,
  path: string,
  { body, version }: { body?: unknown; version?: number } = {},
) {
  const base = new URL(page.url()).origin;
  const me = (await (await page.request.get(`${base}/api/v1/auth/me`)).json()) as {
    csrf_token: string;
  };
  const headers: Record<string, string> = { 'X-CSRF-Token': me.csrf_token };
  if (version !== undefined) headers['If-Match'] = `"${String(version)}"`;
  return page.request.fetch(`${base}/api/v1${path}`, { method, data: body, headers });
}

test('QA P3-02: portal search finds a request by two of its words, in any order @smoke', async ({
  browser,
}) => {
  test.setTimeout(90_000);
  const tag = `qa${String(Date.now()).slice(-7)}`;
  const subject = `E2E Printer on floor ${tag} not printing`;
  const requester = await open(browser, 'limited', `${PORTAL_URL}/`);
  const admin = await open(browser, 'admin', '/');
  let id = '';
  try {
    const page = requester.page;
    await page.goto(`${PORTAL_URL}/requests/new`);
    await page.getByTestId('portal-report-subject').fill(subject);
    await page.getByTestId('portal-report-send').click();
    await expect(page).toHaveURL(/\/requests\/[0-9a-f-]{36}$/, LIVE);
    id = page.url().split('/').at(-1) ?? '';

    // One word finds it (it always did).
    await page.goto(`${PORTAL_URL}/search?q=${encodeURIComponent(tag)}`);
    await expect(page.getByTestId('portal-search-requests')).toContainText(subject, LIVE);

    // Two words, both in the subject but not side by side, in either order.
    for (const words of [`printer ${tag}`, `${tag} floor`, `printing printer ${tag}`]) {
      await page.getByTestId('portal-search-input').fill(words);
      await expect(page.getByTestId('portal-search-requests'), `"${words}"`).toContainText(
        subject,
        LIVE,
      );
      await expect(page.getByTestId('portal-search-nothing')).toHaveCount(0);
    }
  } finally {
    if (id !== '') {
      const found = await call(admin.page, 'GET', `/incidents/${id}`);
      if (found.status() === 200) {
        const { version } = (await found.json()) as { version: number };
        await call(admin.page, 'DELETE', `/incidents/${id}`, { version });
      }
    }
    await Promise.all([requester.context.close(), admin.context.close()]);
  }
});
