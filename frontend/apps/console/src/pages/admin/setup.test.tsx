import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeEntitlements, fakeSession, type FakeRoute } from '@supportx/api-client/testing';
import { en } from '@supportx/labels';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { routes } from '../../router';
import { consoleApi } from '../../test/api';
import { fold, matches, SETUP_GROUPS, SETUP_PAGES } from './setupMap';

// WP-042 session 1: the setup home, menu and search (REQ-ADM-106–108), the licence page (109).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ADMIN = fakeSession({ roles: ['tenant_admin', 'technician'] });

function api(routes: Record<string, FakeRoute> = {}, me = ADMIN) {
  const fake = consoleApi({ me, routes });
  restore = fake.restore;
  return fake;
}

describe('the setup map', () => {
  it('holds every admin route, once', () => {
    const admin = routes[0]?.children?.find((route) => route.path === 'admin');
    const paths = (admin?.children ?? [])
      .map((route) => route.path?.split('/')[0])
      .filter((path): path is string => path !== undefined);
    const keys = SETUP_PAGES.map((page) => page.key);
    // Sub-pages of a setup page (integrations/directories) share its key.
    expect([...new Set(paths)].sort()).toEqual([...new Set(keys)].sort());
    expect(new Set(keys).size).toBe(keys.length);
  });

  it('every page and group has its labels in English', () => {
    const missing = [
      ...SETUP_GROUPS.map((group) => `setup.group.${group}`),
      ...SETUP_PAGES.flatMap((page) => [
        page.labelKey,
        `setup.page.${page.key}.description`,
        `setup.page.${page.key}.keywords`,
      ]),
    ].filter((key) => !(key in en));
    expect(missing).toEqual([]);
  });

  it('search folds case, punctuation and Arabic letter forms', () => {
    expect(fold('Sign-In')).toBe('signin');
    expect(fold('أمان')).toBe(fold('امان'));
    expect(matches('pass word', ['Password policy'])).toBe(true); // every word, anywhere
    expect(matches('mfa sso', ['Password, MFA'])).toBe(false);
    expect(matches('password', ['Sign-in', 'Password, MFA'])).toBe(true);
    expect(matches('', ['anything'])).toBe(true);
  });
});

describe('Setup home and menu', () => {
  it('groups the pages this person may open, each with its explanation', async () => {
    window.history.pushState({}, '', '/admin');
    api();
    render(<App />);
    const home = await screen.findByTestId('setup-home');
    expect(within(home).getByRole('heading', { name: 'People and access' })).toBeDefined();
    expect(within(home).getByTestId('setup-page-users').textContent).toBe('People');
    expect(home.textContent).toContain('Add people, change their type and status');
    // The test window is narrow: the sections open in a drawer, mounted only when opened.
    fireEvent.click(await screen.findByTestId('admin-sections-button'));
    const menu = await screen.findByTestId('admin-sections');
    expect(within(menu).getByTestId('admin-sections-home').getAttribute('aria-current')).toBe(
      'page',
    );
    expect(within(menu).getByTestId('admin-sections-licence')).toBeDefined();
  });

  it('a technician sees no setup page they may not open: setup home says no access', async () => {
    // Coverage §17 (b): view rights list no setup page; setup home has nothing to show them.
    window.history.pushState({}, '', '/admin');
    api({}, fakeSession());
    render(<App />);
    expect(await screen.findByText(/ask your administrator/i)).toBeDefined();
    expect(screen.queryByTestId('admin-sections-button')).toBeNull();
    expect(screen.queryByTestId('setup-home')).toBeNull();
  });

  it('a page this person may not open says no access instead of failing (coverage §17 item 2)', async () => {
    window.history.pushState({}, '', '/admin/branding');
    api({}, fakeSession());
    render(<App />);
    expect(await screen.findByText(/ask your administrator/i)).toBeDefined();
    expect(screen.queryByTestId('branding-save')).toBeNull();
  });

  it('QA10-P3-06: a page opened with a view right says it is read-only, and why', async () => {
    window.history.pushState({}, '', '/admin/users');
    api({}, fakeSession());
    render(<App />);
    const banner = await screen.findByTestId('setup-read-only');
    expect(banner.textContent).toContain('You can view this page but not change it.');
    expect(banner.textContent).toContain('needs a manage right');
  });

  it('QA10-P3-06: an administrator sees no read-only banner', async () => {
    window.history.pushState({}, '', '/admin/users');
    api();
    render(<App />);
    await screen.findByTestId('admin-sections-button');
    expect(screen.queryByTestId('setup-read-only')).toBeNull();
  });

  it('finds a page by a synonym, and says when nothing matches', async () => {
    window.history.pushState({}, '', '/admin');
    api();
    render(<App />);
    const search = await screen.findByTestId('setup-search');
    fireEvent.change(search.querySelector('input') ?? search, { target: { value: '2fa' } });
    const home = screen.getByTestId('setup-home');
    expect(within(home).getByTestId('setup-page-security')).toBeDefined();
    expect(within(home).queryByTestId('setup-page-users')).toBeNull();
    fireEvent.change(search.querySelector('input') ?? search, { target: { value: 'zzzz' } });
    expect(await within(home).findByTestId('setup-no-results')).toBeDefined();
  });
});

describe('Licence and plan', () => {
  it('shows the edition, state, limits with usage and features, in labels', async () => {
    window.history.pushState({}, '', '/admin/licence');
    api({
      'GET /api/v1/entitlements': {
        body: fakeEntitlements({
          limits: [{ key: 'technicians', limit: 25, used: 7, remaining: 18 }],
        }),
      },
    });
    render(<App />);
    const page = await screen.findByTestId('licence-page');
    expect(within(page).getByTestId('licence-edition').textContent).toBe('Enterprise');
    expect(within(page).getByTestId('licence-limits').textContent).toContain('Technicians');
    expect(within(page).getByTestId('licence-limits').textContent).toContain('7 of 25');
    expect(within(page).getByTestId('licence-features').textContent).toContain(
      'Incident Management',
    );
    expect(page.textContent).not.toMatch(/technicians|enterprise|incident_management/);
  });

  it('refetches the usage when a technician is added elsewhere', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/admin/licence');
    let used = 7;
    const fake = api({
      'GET /api/v1/entitlements': () => ({
        body: fakeEntitlements({
          limits: [{ key: 'technicians', limit: 25, used, remaining: 25 - used }],
        }),
      }),
    });
    render(<App />);
    const limits = await screen.findByTestId('licence-limits');
    expect(limits.textContent).toContain('7 of 25');
    used = 8;
    await waitFor(() => {
      expect(realtime.channels().some((name) => name.endsWith(':broadcast'))).toBe(true);
    });
    act(() => {
      realtime.publish(':broadcast', { type: 'entitlements.usage_changed', ids: [] });
    });
    await waitFor(() => {
      expect(screen.getByTestId('licence-limits').textContent).toContain('8 of 25');
    });
    expect(fake.find('GET', '/api/v1/entitlements').length).toBeGreaterThan(1);
  });
});

describe('Licence and plan, QA 12-14 (R4-22, R4-23, admin V1)', () => {
  it("counts read in the locale's grouping, and the term shows days, never a clock time", async () => {
    window.history.pushState({}, '', '/admin/licence');
    api({
      'GET /api/v1/entitlements': {
        body: fakeEntitlements({
          limits: [{ key: 'technicians', limit: 50000, used: 7, remaining: 49993 }],
        }),
      },
    });
    render(<App />);
    const page = await screen.findByTestId('licence-page');
    expect(within(page).getByTestId('licence-limits').textContent).toContain('7 of 50,000');
    // The term starts on 1 Jan 2026 (UTC midnight): a day, not "05:00" in the reader's zone.
    expect(page.textContent).toContain('Valid from1 Jan 2026Valid until');
  });

  it('a plan change elsewhere shows live (entitlements.changed)', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/admin/licence');
    let edition: 'enterprise' | 'professional' = 'enterprise';
    api({ 'GET /api/v1/entitlements': () => ({ body: fakeEntitlements({ edition }) }) });
    render(<App />);
    expect((await screen.findByTestId('licence-edition')).textContent).toBe('Enterprise');
    edition = 'professional';
    await waitFor(() => {
      expect(realtime.channels().some((name) => name.endsWith(':broadcast'))).toBe(true);
    });
    act(() => {
      realtime.publish(':broadcast', { type: 'entitlements.changed', ids: [] });
    });
    await waitFor(() => {
      expect(screen.getByTestId('licence-edition').textContent).toBe('Professional');
    });
  });
});

describe('Setup in the command palette (REQ-ADM-107)', () => {
  it('finds a setup page by a keyword once something is typed', async () => {
    window.history.pushState({}, '', '/');
    api();
    render(<App />);
    await screen.findByTestId('user-name');
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    const input = await screen.findByRole('combobox', { name: 'Type a page name…' });
    expect(screen.queryByText('Setup › Sign-in and security')).toBeNull(); // not before typing
    fireEvent.change(input, { target: { value: '2fa' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    await waitFor(() => {
      expect(window.location.pathname).toBe('/admin/security');
    });
  });
});

describe('QA6S-SHELL-02: no "Setup" heading above a settings page', () => {
  it('keeps "Setup" as the hidden level 1, the page names itself', async () => {
    window.history.pushState({}, '', '/admin/api-keys');
    api();
    render(<App />);
    const top = await screen.findByTestId('admin-header');
    expect(top.tagName).toBe('H1');
    expect(top.className).toContain('sx-visually-hidden');
  });
});

describe('QA9-V-16: every setup page starts with its header', () => {
  it('the shell heads a page with no header of its own, and not one that has it', async () => {
    window.history.pushState({}, '', '/admin/licence');
    api();
    render(<App />);
    const header = await screen.findByTestId('admin-page-header');
    expect(within(header).getByRole('heading', { name: 'Licence and plan' })).toBeDefined();
    expect(header.textContent).toContain(en['setup.page.licence.description']);
  });

  it('people keep their own header, once', async () => {
    window.history.pushState({}, '', '/admin/users');
    api();
    render(<App />);
    await screen.findByTestId('admin-header'); // the setup shell is up
    expect(screen.queryByTestId('admin-page-header')).toBeNull();
  });
});
