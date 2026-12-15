import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from './App';

// The portal's top navigation: real links (QA 12-13 P-01) that never put a focusable element
// inside antd's hidden overflow copies (axe aria-hidden-focus; Stack smoke on #898, 12-14).

const ME = fakeSession({ user_type: 'requester', roles: ['requester'] });
const SUMMARY = { open_by_status: [], open_by_type: [], approvals: 0, tasks: 0 };

const BASE = {
  'GET /api/v1/auth/me': { body: ME },
  'GET /api/v1/entitlements': { body: fakeEntitlements() },
  'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
  'GET /api/v1/service-requests/my-approvals': { body: { items: [], people: {} } },
};

/** What a keyboard can reach: links and buttons not taken out of the tab order. */
const FOCUSABLE =
  'a[href]:not([tabindex="-1"]), button:not([disabled]):not([tabindex="-1"]), [tabindex]:not([tabindex="-1"])';

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  window.sessionStorage.clear();
  setDefaultClientFactory(inertClientFactory);
  vi.unstubAllGlobals();
});

/** The menu entries' names, in order. */
async function entries(): Promise<string[]> {
  const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
  await waitFor(() => {
    expect(within(nav).getAllByRole('link').length).toBeGreaterThan(1);
  });
  return within(nav)
    .getAllByRole('menuitem')
    .map((item) => item.textContent);
}

/** A 390 px wide screen, as antd's breakpoints measure it. */
function phone() {
  vi.stubGlobal('matchMedia', (query: string) => {
    const min = /min-width:\s*([\d.]+)px/.exec(query);
    const max = /max-width:\s*([\d.]+)px/.exec(query);
    const matches =
      (min === null || 390 >= Number(min[1])) && (max === null || 390 <= Number(max[1]));
    return {
      matches,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    };
  });
}

describe('portal: top navigation', () => {
  it('hidden overflow copies hold nothing focusable; the items are still links', async () => {
    window.history.pushState({}, '', '/approvals');
    const fake = fakeApi(BASE);
    restore = fake.restore;
    render(<App />);
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
    await waitFor(() => {
      expect(within(nav).getAllByRole('link').length).toBeGreaterThan(1);
    });
    for (const hidden of Array.from(nav.querySelectorAll('[aria-hidden="true"]'))) {
      expect(hidden.querySelectorAll(FOCUSABLE)).toHaveLength(0);
    }
    // Links keep their address (new tab, copy link) but are not a second tab stop.
    for (const link of within(nav).getAllByRole('link')) {
      expect(link.getAttribute('href')).not.toBeNull();
      expect(link.getAttribute('tabindex')).toBe('-1');
    }
  });

  it('Enter on a menu item goes there (the keyboard way)', async () => {
    window.history.pushState({}, '', '/approvals');
    const fake = fakeApi(BASE);
    restore = fake.restore;
    render(<App />);
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
    const link = await within(nav).findByRole('link', { name: 'Announcements' });
    const item = link.closest('li');
    if (item === null) throw new Error('no menu item');
    fireEvent.keyDown(item, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13 });
    await waitFor(() => {
      expect(window.location.pathname).toBe('/announcements');
    });
  });

  it('G1: one "My requests" over issues, service requests and changes, as tabs', async () => {
    window.history.pushState({}, '', '/service-requests');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/summary': { body: SUMMARY },
      'GET /api/v1/portal/service-requests': {
        body: { items: [], next_cursor: null, has_more: false },
      },
    });
    restore = fake.restore;
    render(<App />);
    const names = await entries();
    expect(names.filter((n) => n === 'My requests')).toHaveLength(1);
    expect(names).not.toContain('My service requests');
    expect(names).not.toContain('My changes');
    // A service request's list is a tab of My requests, which the menu marks.
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const mine = within(nav).getByRole('link', { name: 'My requests' }).closest('li');
    expect(mine?.className).toContain('ant-menu-item-selected');
    const tabs = await screen.findByTestId('portal-my-requests-tabs');
    expect(
      within(tabs)
        .getAllByRole('tab')
        .map((tab) => tab.textContent),
    ).toEqual(['Issues', 'Service requests', 'Changes']);
    expect(within(tabs).getByRole('tab', { selected: true }).textContent).toBe('Service requests');
    fireEvent.click(within(tabs).getByRole('tab', { name: 'Issues' }));
    await waitFor(() => {
      expect(window.location.pathname).toBe('/requests');
    });
  });

  it('G2: Tasks and Surveys show only while there are some, and arrive live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/announcements');
    let summary = SUMMARY;
    let surveys: unknown[] = [];
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/summary': () => ({ body: summary }),
      'GET /api/v1/portal/surveys': () => ({ body: surveys }),
    });
    restore = fake.restore;
    render(<App />);
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/portal/summary').length).toBeGreaterThan(0);
    });
    let names = await entries();
    expect(names).not.toContain('Your tasks');
    expect(names).not.toContain('Your surveys');
    summary = { ...SUMMARY, tasks: 2 };
    surveys = [{ invite_id: 'i-1' }];
    act(() => {
      realtime.publish(`:user:${ME.user.id}`, {
        type: 'work_items.my_surveys_changed',
        ids: ['i-1'],
      });
    });
    await waitFor(async () => {
      names = await entries();
      expect(names).toContain('Your tasks');
      expect(names).toContain('Your surveys');
    });
  });

  it('names an approver as one while approvals wait, with the count in the menu', async () => {
    window.history.pushState({}, '', '/announcements');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/summary': { body: { ...SUMMARY, approvals: 3 } },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('portal-nav-approvals-count')).textContent).toBe('3');
    expect(screen.getByTestId('user-role').textContent).toBe('Requester · Approver');
  });

  it('G2: on a phone the menu is a drawer, main destinations first', async () => {
    phone();
    window.history.pushState({}, '', '/announcements');
    const fake = fakeApi({ ...BASE, 'GET /api/v1/portal/summary': { body: SUMMARY } });
    restore = fake.restore;
    render(<App />);
    const button = await screen.findByTestId('nav-menu-button');
    expect(button.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(button);
    const drawer = await screen.findByTestId('portal-nav-drawer');
    const names = within(drawer)
      .getAllByRole('menuitem')
      .map((item) => item.textContent);
    expect(names.slice(0, 4)).toEqual(['Home', 'Service catalogue', 'My requests', 'Approvals']);
    expect(names).toContain('Announcements');
    fireEvent.click(within(drawer).getByRole('link', { name: 'Home' }));
    await waitFor(() => {
      expect(window.location.pathname).toBe('/');
    });
  });
});
