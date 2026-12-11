import { expect, test } from '@playwright/test';

import { passwordOf, PORTAL_URL, USERS } from '../stack';
import { signIn } from './helpers';

/** A tenant's own address beside the portal's: demo.localhost:5174 on the dev stack. */
function tenantPortal(slug: string): string {
  const url = new URL(PORTAL_URL);
  url.hostname = `${slug}.${url.hostname}`;
  return url.origin;
}

test('signing out on a tenant host lands on a working sign-in, and signing in again works (QA P3-07) @signin', async ({
  page,
}) => {
  // QA 2026-12-09, P3-07: after a sign-out on a tenant host the portal goes back to sign-in on
  // that host, which needs the host's callback registered on the portal client (the D-190 job,
  // or the suite's setup); without it Keycloak answered "Invalid parameter: redirect_uri".
  const demo = tenantPortal('demo');
  const home = new RegExp(`^${demo.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}/`);
  // The English requester, signed in on the tenant host itself (signInAs resets preferences
  // through the main address, where this browser has no session).
  await signIn(page, USERS.limited.email, passwordOf('limited'), `${demo}/`);
  await expect(page).toHaveURL(home);

  await page.getByTestId('user-menu').click();
  // auth.sign_out in English, exactly: never "Sign out everywhere else" or another item.
  await page.getByRole('menuitem', { name: 'Sign out', exact: true }).click();
  await expect(page).toHaveURL(/\/realms\/supportx\/protocol\/openid-connect\/auth/);
  await expect(page.getByText(/invalid parameter/i)).toHaveCount(0);
  await expect(page.getByLabel(/username or email/i)).toBeVisible();
  const sentBack = new URL(page.url()).searchParams.get('redirect_uri') ?? '';
  expect(sentBack.startsWith(`${demo}/`)).toBe(true); // back to the tenant host, not the main one

  await signIn(page, USERS.limited.email, passwordOf('limited'), `${demo}/`);
  await expect(page).toHaveURL(home);
});
