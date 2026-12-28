import { expect, test, type Browser, type Page } from '@playwright/test';

import { expectAccessible, resetLanguage, signInAs } from './helpers';

/**
 * Item 34 S2 (VMQA-84; Haider Q2): a vendor document with a type and an expiry date. The admin
 * adds a trade licence expiring in 10 days on the vendor page; it reads "Expires …", a second
 * screen on "Documents expiring" lists it without a refresh (rule c), and both pages are
 * accessible, in Arabic too.
 *
 * Suite data only: a fresh vendor through the public API.
 */

const LIVE = { timeout: 5_000 };

interface Me {
  csrf_token: string;
}

async function open(browser: Browser, path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, 'admin', path);
  await expect(page.locator('html')).toHaveAttribute('data-realtime-status', 'connected', LIVE);
  return { context, page };
}

async function aVendor(page: Page, name: string): Promise<string> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const made = await page.request.post('/api/v1/procurement/vendors', {
    data: { name },
    headers: { 'X-CSRF-Token': me.csrf_token, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
  return ((await made.json()) as { id: string }).id;
}

/** The day `days` from today as the date picker types it (YYYY-MM-DD). */
function inDays(days: number): string {
  const day = new Date(Date.now() + days * 86_400_000);
  return day.toISOString().slice(0, 10);
}

test('vendor documents: a licence expiring soon shows on the vendor and, live, in the expiring list', async ({
  browser,
}) => {
  test.setTimeout(150_000);
  const stamp = String(Date.now());
  const name = `E2E Vendor docs ${stamp}`;
  const admin = await open(browser, '/assets/vendors');
  try {
    const id = await aVendor(admin.page, name);
    const watcher = await open(browser, '/assets/vendors/documents-expiring');
    try {
      await expect(watcher.page.getByTestId('vendor-documents-expiring')).toBeVisible();
      await expect(watcher.page.getByText(name)).toHaveCount(0);

      await admin.page.goto(`/assets/vendors/${id}`);
      const card = admin.page.getByTestId('vendor-documents');
      await expect(card).toBeVisible();
      await card.getByTestId('vendor-document-add').click();
      const dialog = admin.page.getByRole('dialog');
      // Trade licence is the first type, already chosen.
      await dialog.getByTestId('vendor-document-reference').fill(`TL-${stamp}`);
      const expires = dialog.getByTestId('vendor-document-expires');
      await expires.click();
      await expires.fill(inDays(10));
      await expires.press('Enter');
      await expectAccessible(admin.page, 'the add document dialog');
      await dialog.getByRole('button', { name: 'Save' }).click();
      await expect(dialog).toBeHidden();

      await expect(card.getByText(`TL-${stamp}`)).toBeVisible();
      await expect(card.getByText(/^Expires /)).toBeVisible();

      // The other screen hears procurement.vendors_changed and lists it, no refresh.
      const row = watcher.page.getByRole('row').filter({ hasText: name });
      await expect(row).toBeVisible(LIVE);
      await expect(row).toContainText('Trade licence');
      await expect(row).toContainText(/Expires /);
      await expectAccessible(watcher.page, 'documents expiring');
      await row.getByRole('link', { name }).click();
      await expect(watcher.page).toHaveURL(new RegExp(`/assets/vendors/${id}$`));
    } finally {
      await watcher.context.close();
    }
  } finally {
    await admin.context.close();
  }
});

/** The signed-in user's language, as ai-incidents.spec.ts sets it (resetLanguage puts it back). */
async function arabic(page: Page): Promise<void> {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me & {
    user: { id: string };
  };
  const path = `/api/v1/users/${me.user.id}`;
  const { version } = (await (await page.request.get(path)).json()) as { version: number };
  const saved = await page.request.patch(path, {
    data: { ui_locale: 'ar' },
    headers: { 'If-Match': `"${String(version)}"`, 'X-CSRF-Token': me.csrf_token },
  });
  expect(saved.status(), await saved.text()).toBe(200);
}

test('vendor documents: the expiring list reads in Arabic, right to left', async ({ page }) => {
  await signInAs(page, 'admin', '/assets/vendors');
  try {
    await arabic(page);
    await page.goto('/assets/vendors/documents-expiring');
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    await expect(page.getByTestId('vendor-documents-expiring')).toBeVisible();
    await expect(page.getByText('مستندات تقترب من انتهاء صلاحيتها').first()).toBeVisible();
    await expectAccessible(page, 'documents expiring (Arabic)');
  } finally {
    await resetLanguage(page);
  }
});
