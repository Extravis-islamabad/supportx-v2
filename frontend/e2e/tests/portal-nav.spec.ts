import { expect, test } from '@playwright/test';

import { PORTAL_URL } from '../stack';
import { expectAccessible, signInAs } from './helpers';

/**
 * Haider's portal pass, G1/G2: the portal's navigation, end to end.
 *
 * 1. One "My requests" in the menu; issues, service requests and changes are tabs on its page,
 *    and a tab's address selects My requests in the menu.
 * 2. On a phone the menu is a drawer behind a menu button, main destinations first, and it
 *    passes axe open.
 *
 * Read-only: no record is created or changed.
 */

const LIVE = { timeout: 3_000 };

test('one "My requests" with its kinds as tabs', async ({ page }) => {
  await signInAs(page, 'limited', `${PORTAL_URL}/requests`);
  const nav = page.getByRole('navigation', { name: 'Main navigation' });
  await expect(nav.getByRole('link', { name: 'My requests' })).toHaveCount(1, LIVE);
  await expect(nav.getByRole('link', { name: 'My service requests' })).toHaveCount(0);
  const tabs = page.getByTestId('portal-my-requests-tabs');
  await expect(tabs.getByRole('tab', { name: 'Issues', selected: true })).toBeVisible(LIVE);
  await tabs.getByRole('tab', { name: 'Service requests' }).click();
  await expect(page).toHaveURL(/\/service-requests$/);
  await expect(tabs.getByRole('tab', { name: 'Service requests', selected: true })).toBeVisible();
  await expect(nav.locator('.ant-menu-item-selected')).toContainText('My requests');
  await expectAccessible(page, 'portal my requests tabs');
});

test('on a phone the menu is a drawer, main destinations first', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signInAs(page, 'limited', `${PORTAL_URL}/announcements`);
  const button = page.getByTestId('nav-menu-button');
  await expect(button).toBeVisible(LIVE);
  await expect(button).toHaveAttribute('aria-expanded', 'false');
  await button.click();
  // R-01: the console's shell draws the phone menu now (AppShell's drawer, same on both apps).
  const drawer = page.getByTestId('nav-drawer');
  await expect(drawer).toBeVisible(LIVE);
  const names = await drawer.getByRole('menuitem').allTextContents();
  expect(names.slice(0, 3)).toEqual(['Home', 'Service catalogue', 'My requests']);
  // No page scrolls sideways at phone width.
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow).toBeLessThanOrEqual(0);
  await expectAccessible(page, 'portal phone navigation');
  await drawer.getByRole('link', { name: 'My requests' }).click();
  await expect(page).toHaveURL(/\/requests$/);
  await expect(drawer).toBeHidden(LIVE);
});
