import { expect, test, type Browser, type Page } from '@playwright/test';

import { USERS } from '../stack';
import { deleteE2eRoles, signInAs } from './helpers';

/**
 * QA 12-09 Majors on roles and access (part 1), as regressions: a fixed major must never come
 * back silently. Test names start with the QA report's IDs (2026-12-09-qa/part1-bugs.md).
 *
 * Suite-owned data only: the copied role is "E2E …" and is deleted in afterAll; the suite users
 * are only looked at.
 */

const LIVE = { timeout: 8_000 };

interface Grant {
  permission: string;
  scope: string;
}

interface Role {
  id: string;
  key: string;
  name: string;
  permissions: Grant[];
}

async function open(browser: Browser, user: 'admin' | 'tech', path: string) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await signInAs(page, user, path);
  return { context, page };
}

async function role(page: Page, id: string): Promise<Role> {
  const found = await page.request.get(`/api/v1/roles/${id}`);
  expect(found.status(), await found.text()).toBe(200);
  return (await found.json()) as Role;
}

test.afterAll(async ({ browser }) => {
  const admin = await open(browser, 'admin', '/');
  await deleteE2eRoles(admin.page);
  await admin.context.close();
});

test('QA P1-18: access explanations name a built-in role by its label, never the code "technician"', async ({
  browser,
}) => {
  const admin = await open(browser, 'admin', '/admin/users');
  try {
    const page = admin.page;
    await page.getByRole('searchbox', { name: 'Search by name or email' }).fill('e2e.tech');
    await page.getByText(`${USERS.tech.first} ${USERS.tech.last}`).first().click();
    await page.getByTestId('person-drawer').getByRole('tab', { name: 'Access' }).click();
    const grants = page.getByTestId('access-explained-grants');
    await expect(grants).toBeVisible(LIVE);
    // "Why they hold this": the incidents permissions, with where each comes from.
    await grants.getByText(/^Incidents \(\d+\)$/).click();
    const origins = grants.getByTestId('access-origins');
    await expect(origins.first()).toBeVisible();
    await expect(origins.filter({ hasText: 'Technician' }).first()).toBeVisible();
    for (const text of await origins.allInnerTexts()) {
      // Case-sensitive: the label "Technician" is right, the key "technician" is the bug.
      expect(text, 'a role chip shows the raw role code').not.toMatch(/\btechnician\b/);
    }
  } finally {
    await admin.context.close();
  }
});

test('QA P1-19: "Copy and customise" of Technician keeps the broadest reach and says what it dropped', async ({
  browser,
}) => {
  test.fixme(true, 'QA P1-19: enable when #887 is on main');
  const admin = await open(browser, 'admin', '/admin/roles');
  try {
    const page = admin.page;
    const roles = (await (await page.request.get('/api/v1/roles')).json()) as Role[];
    const technician = roles.find((r) => r.key === 'technician');
    if (technician === undefined) throw new Error('no technician role');
    const original = await role(page, technician.id);

    await page.getByTestId('role-row-technician').click();
    await page.getByTestId('copy-role').click();
    // A permission held with two reaches keeps one: the editor says which, before saving.
    await expect(page.getByTestId('role-copy-narrowed')).toBeVisible(LIVE);
    await expect(page.getByTestId('role-copy-narrowed')).toContainText('kept “Their groups”');
    const name = `E2E Technician copy ${String(Date.now()).slice(-7)}`;
    await page.getByTestId('role-name').fill(name);
    await page.getByTestId('save-role').click();
    await expect(page.getByText('The role was saved.')).toBeVisible(LIVE);

    // The copy reaches as far as the original: for every permission, its broadest scope.
    const rank: Record<string, number> = { all: 3, site: 2, group: 2, own: 1 };
    const broadest = new Map<string, string>();
    for (const grant of original.permissions) {
      const best = broadest.get(grant.permission);
      if (best === undefined || (rank[grant.scope] ?? 0) > (rank[best] ?? 0)) {
        broadest.set(grant.permission, grant.scope);
      }
    }
    const listed = (await (await page.request.get('/api/v1/roles')).json()) as Role[];
    const made = listed.find((r) => r.name === name);
    if (made === undefined) throw new Error('the copy was not saved');
    const copy = await role(page, made.id);
    const scopes = Object.fromEntries(copy.permissions.map((g) => [g.permission, g.scope]));
    expect(scopes).toEqual(Object.fromEntries(broadest));
    expect(scopes['incidents.view']).toBe('group');
  } finally {
    await admin.context.close();
  }
});

test('QA P1-20: a last sign-in the viewer may not see reads "Not shown to you", never "Never"', async ({
  browser,
}) => {
  // The admin signs in here, so their last sign-in is certainly set.
  const admin = await open(browser, 'admin', '/');
  const adminId = (
    (await (await admin.page.request.get('/api/v1/auth/me')).json()) as { user: { id: string } }
  ).user.id;
  await admin.context.close();

  const tech = await open(browser, 'tech', '/admin/users');
  try {
    const page = tech.page;
    const listed = await page.request.get('/api/v1/users', { params: { q: USERS.admin.email } });
    const person = (
      (await listed.json()) as { items: { id: string; withheld?: string[] }[] }
    ).items.find((p) => p.id === adminId);
    await page.getByRole('searchbox', { name: 'Search by name or email' }).fill('e2e.admin');
    const cell = page.getByTestId(`user-last-login-${adminId}`);
    await expect(cell).toBeVisible(LIVE);
    // They have signed in: "Never" would be a false fact, whatever this viewer may see.
    await expect(cell).not.toHaveText('Never');
    if (person?.withheld?.includes('last_login_at') === true) {
      await expect(cell).toHaveText('Not shown to you');
    }
  } finally {
    await tech.context.close();
  }
});
