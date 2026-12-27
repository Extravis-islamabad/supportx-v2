import { expect, test } from '@playwright/test';

import { signInAs } from './helpers';

/**
 * D-226: desks (ESM) are hidden for the POC behind the release flag `esm`, off by default. The
 * suite's stack runs with the defaults, so here the flag is off: no Desks tab, no desk in a
 * record's crumbs, and the server refuses a desk write as if the route didn't exist. Nothing is
 * deleted: the IT desk stays in the readable list.
 */
test('with esm off, desks are hidden in the console and refused by the server (D-226)', async ({
  page,
}) => {
  await signInAs(page, 'admin', '/admin/organization/desks');

  const flags = (await (await page.request.get('/api/v1/release-flags')).json()) as Record<
    string,
    boolean
  >;
  expect(flags.esm).toBe(false);

  // The Desks tab isn't offered, and its address falls back to the first tab.
  await expect(page).toHaveURL(/\/admin\/organization\/(?!desks)[a-z]+$/);
  await expect(page.getByRole('tab', { name: 'Sites' })).toBeVisible();
  await expect(page.getByRole('tab', { name: 'Desks' })).toHaveCount(0);

  // The server hides the writes too (not only the screen).
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as { csrf_token: string };
  const added = await page.request.post('/api/v1/organization/desks', {
    data: { code: 'e2e_hr' },
    headers: { 'X-CSRF-Token': me.csrf_token, 'Idempotency-Key': crypto.randomUUID() },
  });
  expect(added.status()).toBe(404);
  expect(((await added.json()) as { code: string }).code).toBe('not_found');

  // Nothing deleted: the readable list still holds the IT desk.
  const desks = (await (await page.request.get('/api/v1/organization/desks')).json()) as {
    is_default: boolean;
  }[];
  expect(desks.some((d) => d.is_default)).toBe(true);
});
