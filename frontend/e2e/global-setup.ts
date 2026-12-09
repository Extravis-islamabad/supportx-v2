import { randomBytes } from 'node:crypto';

import { chromium } from '@playwright/test';

import {
  CONSOLE_URL,
  fixtures,
  keycloakAdmin,
  keycloakUserId,
  tenantAddressCallbacks,
  USERS,
  type E2eUser,
} from './stack';
import { signIn } from './tests/helpers';

/**
 * Before the suite: make sure the e2e users exist in Keycloak (Demo Company, with their roles),
 * give each a fresh random password for this run (never stored), and create the scroll-test
 * user rows. Only records with reserved e2e names are created or changed.
 */
export default async function globalSetup(): Promise<void> {
  const admin = await keycloakAdmin();
  const orgs = (await (await admin('/organizations?search=Demo%20Company&exact=true')).json()) as {
    id: string;
  }[];
  const org = orgs[0];
  if (org === undefined)
    throw new Error('Demo Company organization is missing (make dev-up imports it)');

  for (const key of Object.keys(USERS) as E2eUser[]) {
    const user = USERS[key];
    let id = await keycloakUserId(admin, user.email);
    if (id === null) {
      await admin('/users', {
        method: 'POST',
        body: JSON.stringify({
          username: user.email,
          email: user.email,
          emailVerified: true,
          enabled: true,
          firstName: user.first,
          lastName: user.last,
          attributes: { locale: ['en'] },
        }),
      });
      id = await keycloakUserId(admin, user.email);
    }
    if (id === null) throw new Error(`could not create ${user.email}`);
    const roles = await Promise.all(
      user.roles.map(async (role) => (await (await admin(`/roles/${role}`)).json()) as unknown),
    );
    await admin(`/users/${id}/role-mappings/realm`, {
      method: 'POST',
      body: JSON.stringify(roles),
    });
    await admin(`/organizations/${org.id}/members`, { method: 'POST', body: JSON.stringify(id) });
    // 'Aa1!' satisfies the realm's character classes; the hex part makes it unique per run.
    const password = `${randomBytes(12).toString('hex')}Aa1!`;
    await admin(`/users/${id}/reset-password`, {
      method: 'PUT',
      body: JSON.stringify({ type: 'password', value: password, temporary: false }),
    });
    process.env[`SUPPORTX_E2E_PASSWORD_${key.toUpperCase()}`] = password;
  }
  // The tenant-address journey (WP-017) signs in on demo.localhost and other.localhost.
  await tenantAddressCallbacks(admin, 'add');
  fixtures('create');
  await signEachInOnce();
}

/**
 * A SupportX account is made at a person's first sign-in (JIT, from Keycloak). Sign every e2e user
 * in once here, through the real BFF and Keycloak flow (no test-only path in the app), so each
 * account exists before any spec runs. Without this, a spec that picks a person (a requester, an
 * access check) passed only if an earlier spec in its shard had signed them in, and adding or
 * moving a spec file reshuffled the shards (lane C's #844, 2026-12-09).
 */
async function signEachInOnce(): Promise<void> {
  const browser = await chromium.launch();
  try {
    for (const key of Object.keys(USERS) as E2eUser[]) {
      const context = await browser.newContext({ baseURL: CONSOLE_URL });
      const page = await context.newPage();
      const password = process.env[`SUPPORTX_E2E_PASSWORD_${key.toUpperCase()}`] ?? '';
      try {
        // A requester-only user is sent on to the portal (D-129); its shell has the user menu too.
        await signIn(page, USERS[key].email, password, '/');
        // Sign out again (lane B): no live SupportX or Keycloak session is left behind for a
        // session list, the security overview or a concurrent-session rule to count.
        const me = (await (await page.request.get('/api/v1/auth/me')).json()) as {
          csrf_token: string;
        };
        const out = await page.request.post('/api/v1/auth/logout', {
          headers: { 'X-CSRF-Token': me.csrf_token },
        });
        if (!out.ok()) throw new Error(`sign-out answered ${String(out.status())}`);
      } catch (error) {
        // Loudly, by name (lane B): a broken setup never shows up later as "Nobody found".
        throw new Error(
          `global setup: signing ${key} (${USERS[key].email}) in once failed at ${page.url()}: ${String(error)}`,
          { cause: error },
        );
      } finally {
        await context.close();
      }
    }
  } finally {
    await browser.close();
  }
}
