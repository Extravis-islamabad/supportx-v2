import { expect, type Page, test } from '@playwright/test';

import { CONSOLE_URL, keycloakUrl, PORTAL_URL, SEEDED } from '../stack';
import { signIn } from './helpers';

/**
 * REQ-SEC-002 AC2: every host the page reaches (requests and WebSockets), and those outside the
 * install and the tenant's identity provider. The allowed hosts are the configured ones (console,
 * portal, Keycloak), compared exactly, never a pattern. By host name: the dev stack serves the
 * console, portal, API and Keycloak on localhost ports.
 */
function recordHosts(page: Page): { outside: () => string[] } {
  const allowed = new Set(
    [CONSOLE_URL, PORTAL_URL, keycloakUrl()].map((url) => new URL(url).hostname),
  );
  const reached = new Set<string>();
  const note = (url: string): void => {
    if (/^(https?|wss?):/.test(url)) reached.add(new URL(url).hostname);
  };
  page.on('request', (request) => {
    note(request.url());
  });
  page.on('websocket', (socket) => {
    note(socket.url());
  });
  return { outside: () => [...reached].filter((host) => !allowed.has(host)) };
}

test('a technician logs in to the console, sees name and tenant, and logs out @signin @smoke', async ({
  page,
}) => {
  // REQ-SEC-002 AC2: sign-in and sign-out reach only the install and the tenant's identity
  // provider, never a third party (no font or script CDN, no analytics, no outside account).
  const hosts = recordHosts(page);

  await signIn(page, SEEDED.tech.email, SEEDED.tech.password);
  await expect(page).toHaveURL(`${CONSOLE_URL}/`);
  await expect(page.getByTestId('user-name')).toHaveText('Tariq Technician');
  await expect(page.getByTestId('tenant-name')).toHaveText('Demo Company');
  const cookies = await page.context().cookies();
  const session = cookies.find((cookie) => cookie.name === 'supportx_session');
  expect(session?.httpOnly).toBe(true);
  expect(session?.sameSite).toBe('Lax');
  expect(await page.evaluate(() => document.cookie)).not.toContain('supportx_session');

  // Logout ends the BFF session and the Keycloak session: we are asked for credentials again.
  await page.getByTestId('user-menu').click();
  await page.getByText('Sign out').click();
  await expect(page).toHaveURL(/\/realms\/supportx\/protocol\/openid-connect\/auth/);
  await expect(page.getByLabel(/username or email/i)).toBeVisible();
  expect(
    (await page.context().cookies()).find((c) => c.name === 'supportx_session'),
  ).toBeUndefined();

  // The console sent us for credentials to the configured identity provider, and nothing,
  // page loads, scripts, fonts or WebSockets, went anywhere else.
  expect(new URL(page.url()).hostname).toBe(new URL(keycloakUrl()).hostname);
  expect(hosts.outside()).toEqual([]);
});

test('the outside-host guard catches a request the browser makes to another host @signin', async ({
  page,
}) => {
  // REQ-SEC-002 AC2, the guard itself: one real browser request to an outside host is recorded
  // and named by the same recorder. A stub answers it, so nothing leaves the runner; a blank page
  // (no app or identity-provider CSP) so the request is certainly made.
  await page.route('https://fonts.example.com/**', (route) =>
    route.fulfill({ status: 200, contentType: 'image/gif', body: '' }),
  );
  const hosts = recordHosts(page);
  expect(hosts.outside()).toEqual([]);
  const outside = page.waitForRequest('https://fonts.example.com/**');
  await page.setContent('<img alt="" src="https://fonts.example.com/probe.gif">');
  await outside;
  expect(hosts.outside()).toEqual(['fonts.example.com']);
});
