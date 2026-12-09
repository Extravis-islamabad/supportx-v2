import { expect, test, type Page } from '@playwright/test';

import { USERS } from '../stack';
import { clickAction, expectAccessible, openSelect, signInAs } from './helpers';

// ADM-024 (C), REQ-ADM-024: on a record, an admin asks whether a person may open it, and why.
// The verdict is the server's own check; the drawer names roles and permissions, never a code.

const made: string[] = [];
const stamp = () => new Date().toISOString().slice(11, 19);

async function call(page: Page, method: string, path: string, body?: unknown, version?: number) {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as { csrf_token: string };
  const headers: Record<string, string> = { 'X-CSRF-Token': me.csrf_token };
  if (version !== undefined) headers['If-Match'] = `"${String(version)}"`;
  return page.request.fetch(`/api/v1${path}`, { method, data: body, headers });
}

test.afterAll(async ({ browser }) => {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, 'admin');
  for (const id of made) {
    const found = await call(page, 'GET', `/incidents/${id}`);
    if (found.status() !== 200) continue;
    const { version } = (await found.json()) as { version: number };
    await call(page, 'DELETE', `/incidents/${id}`, undefined, version);
  }
  await context.close();
});

// By name: names are always shown (D-180/181), whereas e-mail may be masked for the viewer, so the
// test never depends on seeing a contact. Only people with a SupportX account are listed (an e2e
// Keycloak user gets one at first sign-in).
async function check(page: Page, name: string) {
  const list = await openSelect(page, 'access-check-person');
  await page.keyboard.type(name);
  await list.getByText(name, { exact: false }).first().click();
}

test("ADM-024: check someone's access on an incident, with the reason in words @smoke", async ({
  browser,
  page,
}) => {
  test.setTimeout(150_000);
  // The requester-only e2e user gets their SupportX account at first sign-in: sign them in once
  // (their own browser), so the people search can list them.
  const limited = await browser.newContext();
  await signInAs(await limited.newPage(), 'limited', '/');
  await limited.close();
  await signInAs(page, 'admin', '/incidents');
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as {
    user: { id: string };
  };
  const created = await call(page, 'POST', '/incidents', {
    subject: `E2E access ${stamp()}`,
    requester_id: me.user.id,
  });
  expect(created.status(), await created.text()).toBe(201);
  const item = (await created.json()) as { id: string };
  made.push(item.id);
  await page.goto(`/incidents/${item.id}`);

  await clickAction(page, 'op-check-access');
  const drawer = page.getByTestId('access-check');
  await expect(drawer).toBeVisible();

  // A requester-only person: no staff view at all, said in words.
  await check(page, `${USERS.limited.first} ${USERS.limited.last}`);
  await expect(drawer.getByTestId('access-check-refused')).toContainText(
    'They do not hold this permission',
  );

  // The admin themselves: a tenant administrator may, on every record.
  await check(page, `${USERS.admin.first} ${USERS.admin.last}`);
  await expect(drawer.getByTestId('access-check-allowed')).toBeVisible();
  await expect(drawer).toContainText('Tenant administrator');
  // No raw code anywhere in the answer.
  await expect(drawer).not.toContainText('incidents.view');
  await expectAccessible(page, 'access check drawer');
});
