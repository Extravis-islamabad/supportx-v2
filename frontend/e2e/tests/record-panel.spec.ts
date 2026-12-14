import { expect, test, type Page } from '@playwright/test';

import {
  closeAppearance,
  expectAccessible,
  expectTextContrast,
  openAppearance,
  resetLanguage,
  signInAs,
} from './helpers';

/**
 * The record panel's field patterns (QA 12-12, Haider: the side panel read as plain black text):
 * status and SLA as tags and countdown badges in a first card, people with avatars, places and
 * categories with icons, impact and urgency as level meters. Checked on an incident in English
 * and in Arabic: the panel mirrors (avatars and icons on the start side, which is the right in
 * RTL), every value stays readable text, and axe finds nothing serious.
 *
 * Suite-owned data only: the incident is named "E2E …" and goes to the trash at the end;
 * global-teardown hard-deletes it.
 */

interface Me {
  csrf_token: string;
  user: { id: string };
}

async function call(page: Page, method: string, path: string, body?: unknown, version?: number) {
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const headers: Record<string, string> = { 'X-CSRF-Token': me.csrf_token };
  if (version !== undefined) headers['If-Match'] = `"${String(version)}"`;
  return page.request.fetch(`/api/v1${path}`, { method, data: body, headers });
}

test('the incident panel shows status, SLA, people and levels visually, in English and Arabic', async ({
  page,
}) => {
  await signInAs(page, 'admin', '/');
  const me = (await (await page.request.get('/api/v1/auth/me')).json()) as Me;
  const created = await call(page, 'POST', '/incidents', {
    subject: `E2E Panel ${String(Date.now()).slice(-7)}`,
    requester_id: me.user.id,
    impact: 'team',
    urgency: 'high',
  });
  expect(created.status(), await created.text()).toBe(201);
  const item = (await created.json()) as { id: string; version: number };
  try {
    await page.goto(`/incidents/${item.id}`);
    const status = page.getByTestId('inc-panel-status');
    await expect(status).toBeVisible();
    await expect(page.getByTestId('inc-glance-status')).toBeVisible();
    // Either the two targets as badges, or one line saying no SLA applies: never empty rows.
    const targets = page.locator(
      '[data-testid="inc-glance-response"], [data-testid="inc-glance-resolution"]',
    );
    if ((await targets.count()) > 0) {
      await expect(targets.first().locator('[data-tone]')).toBeVisible();
    } else {
      await expect(status).toContainText('No SLA applies');
    }

    const properties = page.getByTestId('inc-properties');
    const requester = properties.locator('[data-person="named"]').first();
    await expect(requester.locator('.ant-avatar')).toHaveAttribute('aria-hidden', 'true');
    await expect(properties.locator('[data-level="2"]')).toContainText('A team');
    await expect(properties.locator('[data-level="3"]')).toBeVisible(); // urgency: high
    await expectAccessible(page, 'incident record panel');

    // Arabic: right to left, the avatar on the start (right) side of the name.
    await openAppearance(page);
    await page.getByTestId('language-select').click();
    await page.locator('.ant-select-item-option[title="العربية"]').click();
    await closeAppearance(page);
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl');
    const avatar = await requester.locator('.ant-avatar').boundingBox();
    const name = await requester.locator('bdi').boundingBox();
    expect(avatar && name && avatar.x > name.x, 'the avatar sits right of the name in RTL').toBe(
      true,
    );
    const text = (await page.getByTestId('inc-panel-status').textContent()) ?? '';
    expect(text).not.toMatch(/\b(running|warning|breached|paused|in_progress|new)\b/);
    await expectAccessible(page, 'incident record panel (Arabic, RTL)');
    // axe skips contrast on Arabic text: measured directly on the panel's cards.
    await expectTextContrast(page, 'incident panel (Arabic)', {
      root: '[data-testid="inc-panel-status"], [data-testid="inc-properties"]',
    });
  } finally {
    await resetLanguage(page);
    const found = await call(page, 'GET', `/incidents/${item.id}`);
    if (found.status() === 200) {
      const { version } = (await found.json()) as { version: number };
      await call(page, 'DELETE', `/incidents/${item.id}`, undefined, version);
    }
  }
});
