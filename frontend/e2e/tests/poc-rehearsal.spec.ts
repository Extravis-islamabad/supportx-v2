import { randomBytes } from 'node:crypto';

import { expect, test, type Page } from '@playwright/test';

/**
 * The POC install rehearsal's browser smoke (deploy/rehearsal/ci-rehearsal.sh, `journeys`): on the
 * customer host the installer just set up, as the operator would check it by hand (POC runbook,
 * step 6). Runs only in the rehearsal, which hands over the first admin's one-time password
 * (masked in the job log); everywhere else it skips.
 *
 * The repository is public: no trace, video or screenshot here (a trace records every value typed,
 * the coordinator), and the new password is made in this process and never printed.
 */
const ADMIN = process.env.SUPPORTX_REHEARSAL_ADMIN ?? '';
const ONE_TIME = process.env.SUPPORTX_REHEARSAL_PASSWORD ?? '';
const PORTAL = `${process.env.SUPPORTX_CONSOLE_URL ?? ''}/portal`;
const SCANNED = { timeout: 120_000 };
const SIGNED_IN = { timeout: 60_000 };

test.use({ trace: 'off', video: 'off', screenshot: 'off', ignoreHTTPSErrors: true });
test.skip(!ADMIN || !ONE_TIME, 'only in the POC install rehearsal (it sets the first admin)');

async function call(page: Page, method: string, path: string, body?: unknown) {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as { csrf_token: string };
  return page.request.fetch(`/api/v1${path}`, {
    method,
    data: body,
    headers: { 'X-CSRF-Token': me.csrf_token },
  });
}

async function keycloakSignIn(page: Page, password: string): Promise<void> {
  // A first load on a freshly installed host: the app loads, asks /api/v1/auth/me, and only then
  // goes to sign-in (trial 16 gave up after Playwright's default 5 s).
  await expect(page).toHaveURL(/\/realms\/[^/]+\/protocol\/openid-connect\/auth/, SIGNED_IN);
  await page.locator('#username').fill(ADMIN);
  await page.locator('#kc-login').click();
  await page.locator('#password').fill(password);
  await page.locator('#kc-login').click();
}

test('POC rehearsal: first admin signs in, raises an incident, a file is scanned, sign-in pages work @rehearsal', async ({
  page,
}) => {
  test.setTimeout(300_000);

  // What the page itself says if it never reaches sign-in: its console errors, and /me's status
  // and problem code only (lane B, trial 16). Nothing typed is ever logged.
  const errors: string[] = [];
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text().slice(0, 300));
  });

  // 1. The first admin's first sign-in on the customer host: the one-time password, then the
  //    new password it must set (POC runbook: changed at first sign-in).
  const started = Date.now();
  await page.goto('/');
  try {
    await expect(page).toHaveURL(/\/realms\/[^/]+\/protocol\/openid-connect\/auth/, SIGNED_IN);
    // The coordinator: a fresh install's first impression; over ~5 s wants a loading state.
    console.log(`first load to sign-in: ${((Date.now() - started) / 1000).toFixed(1)} s`);
  } catch (error) {
    const me = await page.request.get('/api/v1/auth/me');
    const body = (await me.json().catch(() => ({}))) as { type?: string; code?: string };
    console.log(`auth/me: ${String(me.status())} ${body.type ?? ''} ${body.code ?? ''}`);
    console.log(`console errors: ${errors.join(' | ') || 'none'}`);
    throw error;
  }
  await keycloakSignIn(page, ONE_TIME);
  await expect(page.locator('#password-new')).toBeVisible(SIGNED_IN);
  const chosen = `Rh-${randomBytes(18).toString('base64url')}`;
  await page.locator('#password-new').fill(chosen);
  await page.locator('#password-confirm').fill(chosen);
  await page.locator('input[type=submit], button[type=submit]').first().click();
  await expect(page.getByTestId('user-menu')).toBeVisible(SIGNED_IN);

  // 2. An incident, raised through the same API the console uses.
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as { user: { id: string } };
  const created = await call(page, 'POST', '/incidents', {
    subject: `POC rehearsal ${String(Date.now()).slice(-7)}`,
    requester_id: me.user.id,
  });
  expect(created.status(), await created.text()).toBe(201);
  const incident = (await created.json()) as { id: string };

  // 3. A file attached on the record is scanned by ClamAV (online signatures), then ready.
  await page.goto(`/incidents/${incident.id}`);
  await page.getByRole('tab', { name: /^(Details|التفاصيل)$/ }).click();
  const files = page.getByTestId('inc-attachments');
  await expect(files).toBeVisible();
  await files
    .getByTestId('inc-attachments-drop')
    .locator('input[type="file"]')
    .setInputFiles({ name: 'rehearsal.txt', mimeType: 'text/plain', buffer: Buffer.from('POC\n') });
  await expect(files.getByRole('button', { name: 'Download: rehearsal.txt' })).toBeVisible(SCANNED);

  // 4. Sign out, then in again with the new password: the console's sign-in addresses for this
  //    host work both ways (QA P3-07).
  await page.getByTestId('user-menu').click();
  await page.getByRole('menuitem', { name: 'Sign out', exact: true }).click();
  await page.goto('/');
  await keycloakSignIn(page, chosen);
  await expect(page.getByTestId('user-menu')).toBeVisible(SIGNED_IN);

  // 5. The portal's sign-in page opens for this host (its callback registered by first-tenant):
  //    an unregistered one stops at Keycloak's "invalid redirect" page instead.
  const portal = await page.context().newPage();
  await portal.context().clearCookies();
  await portal.goto(PORTAL);
  await expect(portal).toHaveURL(/\/realms\/[^/]+\/protocol\/openid-connect\/auth/);
  await expect(portal.locator('#username')).toBeVisible();
});
