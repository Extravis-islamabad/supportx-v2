import { expect, test, type Page } from '@playwright/test';

import { FAKE, mockErasures, mockPeopleList } from './erasureMocks';
import { signInAs } from './helpers';

/**
 * QA 12-09 Majors in admin setup (part 1), as regressions: a fixed major must never come back
 * silently. Test names start with the QA report's IDs (2026-12-09-qa/part1-bugs.md).
 *
 * Suite-owned data only: the site is "E2E …" (global-teardown removes it). The erasure test runs
 * on the mocked erasure API (erasureMocks.ts) and cancels the confirmation: nothing is ever asked
 * for erasure on any server.
 */

const LIVE = { timeout: 8_000 };

async function call(page: Page, method: string, path: string, body?: unknown) {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as { csrf_token: string };
  const headers: Record<string, string> = { 'X-CSRF-Token': me.csrf_token };
  if (method === 'POST') headers['Idempotency-Key'] = crypto.randomUUID();
  return page.request.fetch(`/api/v1${path}`, { method, data: body, headers });
}

test('QA P1-03: closing an edited drawer asks first, and reopening shows the saved values', async ({
  page,
}) => {
  await signInAs(page, 'admin', '/');
  const name = `E2E Lahore lab ${String(Date.now()).slice(-7)}`;
  const made = await call(page, 'POST', '/organization/sites', { name });
  expect(made.status(), await made.text()).toBe(201);

  await page.goto('/admin/organization/sites');
  const table = page.getByTestId('sites-table');
  await table.getByText(name, { exact: true }).click();
  let editor = page.getByTestId('sites-editor');
  const region = () =>
    editor.locator('.ant-form-item').filter({ hasText: 'Region' }).locator('input').first();
  await expect(region()).toHaveValue('');
  await region().fill('E2E Punjab');

  // Closed with the X: asked before the typing is lost.
  await page.locator('.ant-drawer-open .ant-drawer-close').click();
  // The VISIBLE confirm, by its role and name: a hidden copy of the title can sit earlier in the
  // page (CI run 48525061815), and exactly one confirm may ask (lane C's #868 review).
  const discard = page.getByRole('dialog', { name: 'Discard your changes?' });
  await expect(discard).toBeVisible(LIVE);
  await expect(discard).toHaveCount(1);
  await page.getByRole('button', { name: 'Discard', exact: true }).click();
  await expect(editor).toHaveCount(0, LIVE);

  // Reopened: the saved (empty) Region, never the discarded input.
  await table.getByText(name, { exact: true }).click();
  editor = page.getByTestId('sites-editor');
  await expect(editor).toBeVisible();
  await expect(region()).toHaveValue('');

  // Nothing typed: it closes at once, without asking.
  await page.locator('.ant-drawer-open .ant-drawer-close').click();
  await expect(editor).toHaveCount(0, LIVE);
  await expect(page.getByText('Discard your changes?')).toHaveCount(0);
});

test('QA P1-06: "Confirm it is you" opens on top of the erase drawer, usable; cancelled, the form is kept', async ({
  page,
}) => {
  test.setTimeout(120_000);
  // Every erasure call is answered in this browser; the request itself is refused as a stale
  // sign-in is, so the confirmation opens. Nothing reaches a server, and it is cancelled anyway.
  await mockErasures(page, { exists: false });
  await mockPeopleList(page);
  let asked = 0;
  await page.route(`**/api/v1/people/${FAKE.person}/erasure`, (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    asked += 1;
    return route.fulfill({
      status: 403,
      contentType: 'application/problem+json',
      body: JSON.stringify({
        type: 'about:blank',
        title: 'Forbidden',
        status: 403,
        code: 'reauth_required',
        params: { max_age_minutes: 10 },
      }),
    });
  });

  await signInAs(page, 'admin', '/admin/users');
  await page.getByText('Noor Hassan').first().click();
  const drawer = page.getByTestId('person-drawer');
  await drawer.getByRole('tab', { name: 'Privacy' }).click();
  await drawer.getByTestId('person-erasure-ask').click();
  const ask = page.getByTestId('erasure-request');
  await ask.getByTestId('erasure-request-reason').click();
  await page.getByTitle('The person asked').click();
  await ask.getByTestId('erasure-request-successor').click();
  await page.keyboard.type('Samir');
  await page.locator('.ant-select-item-option').filter({ hasText: 'Samir Khan' }).click();
  await ask.getByTestId('erasure-request-name').fill('Noor Hassan');
  await ask.getByTestId('erasure-request-submit').click();

  // The confirmation is on top: the topmost element at its buttons is the button itself, not
  // the drawer's mask.
  const cancel = page.getByTestId('reauth-cancel');
  await expect(page.getByTestId('reauth-ask')).toBeVisible(LIVE);
  // Measured and hit-tested together, again until they agree: the dialog zooms in, so a box
  // read once mid-animation misses the button (CI run 48531157243). A dialog really under the
  // drawer still fails, as the hit is then the drawer at every moment.
  for (const button of [cancel, page.getByTestId('reauth-confirm')]) {
    await expect
      .poll(
        () =>
          button.evaluate((element) => {
            const box = element.getBoundingClientRect();
            const hit = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
            return hit !== null && element.contains(hit);
          }),
        { message: 'the confirmation sits above the drawer', ...LIVE },
      )
      .toBe(true);
  }

  // Usable: Cancel closes it (never "Sign in again", never a submitted erasure).
  await cancel.click();
  await expect(page.getByTestId('reauth-ask')).toHaveCount(0, LIVE);

  // The drawer and its filled form are still there.
  await expect(ask).toBeVisible();
  await expect(ask.getByTestId('erasure-request-name')).toHaveValue('Noor Hassan');
  await expect(ask).toContainText('Samir Khan');
  // Cancelled: the refused request is not sent again (and only ever reached this browser).
  expect(asked).toBe(1);
});
