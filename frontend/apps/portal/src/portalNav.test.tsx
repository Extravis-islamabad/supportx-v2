import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  fakeApi,
  fakeEntitlements,
  fakeNotification,
  fakePortalInbox,
  fakeSession,
} from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from './App';

// The portal's top navigation: real links (QA 12-13 P-01) that never put a focusable element
// inside antd's hidden overflow copies (axe aria-hidden-focus; Stack smoke on #898, 12-14).

const ME = fakeSession({ user_type: 'requester', roles: ['requester'] });
const SUMMARY = {
  open_by_status: [],
  open_by_type: [],
  approvals: 0,
  tasks: 0,
  may_approve: false,
  decided_recently: 0,
};

const BASE = {
  'GET /api/v1/auth/me': { body: ME },
  'GET /api/v1/entitlements': { body: fakeEntitlements() },
  'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
  'GET /api/v1/service-requests/my-approvals': { body: { items: [], people: {} } },
  'GET /api/v1/portal/approvals': {
    body: fakePortalInbox({ service_requests: { items: [], people: {} } }),
  },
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
    expect((await screen.findByTestId('nav-approvals-count')).textContent).toBe('3');
    expect(screen.getByTestId('user-role').textContent).toBe('Requester · Approver');
  });

  it('Haider 12-16: the badge, the tile and the inbox are one exact count, live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/approvals');
    const order = (id: string, link: string | null) => ({
      approval_id: `a-${id}`,
      approval_version: 1,
      subject_kind: 'purchase_order',
      subject_id: id,
      display_id: id,
      title: 'Laptops',
      requester_id: ME.user.id,
      for_id: null,
      on_behalf_of_id: null,
      stage: 1,
      round: 1,
      origin: 'named',
      comments_required: false,
      created_at: '2026-12-16T08:00:00Z',
      state: 'pending',
      decided_at: null,
      summary: {
        title: 'Laptops',
        icon: 'cart',
        console_link: `/purchasing/${id}`,
        portal_link: link,
        amount: '1020.00',
        currency: 'PKR',
        lines: [],
      },
    });
    let summary = { ...SUMMARY, approvals: 2, approvals_capped: false, may_approve: true };
    let inbox = fakePortalInbox({
      subjects: { items: [order('PO-1', '/orders/PO-1'), order('PO-2', null)], people: {} },
    });
    const secondPage = fakePortalInbox({
      subjects: { items: [order('PO-201', '/orders/PO-201')], people: {} },
      count: 250,
    });
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/summary': () => ({ body: summary }),
      'GET /api/v1/portal/approvals': (call) => ({
        body: call.url.searchParams.get('cursor') === 'page-2' ? secondPage : inbox,
      }),
      'GET /api/v1/service-requests/my-approvals/decided': { body: { items: [], people: {} } },
    });
    restore = fake.restore;
    render(<App />);
    await waitFor(() => {
      expect(screen.getByTestId('nav-approvals-count').textContent).toBe('2');
      expect(screen.getByTestId('portal-approvals-kpi-waiting').textContent).toContain('2');
    });
    // Lane B: the portal's own link, never the console's; none when the kind has no portal page.
    const linked = await screen.findByTestId('portal-approval-other-link-PO-1');
    expect(linked.getAttribute('href')).toBe('/orders/PO-1');
    expect(screen.queryByTestId('portal-approval-other-link-PO-2')).toBeNull();
    expect(document.querySelector('a[href^="/purchasing/"]')).toBeNull();
    // D-184: the approver sees the amount of what they approve.
    expect(screen.getByTestId('portal-approval-other-amount-PO-1').textContent).toContain('1,020');
    // A decision elsewhere: all the counts drop together, live.
    summary = { ...summary, approvals: 1 };
    inbox = fakePortalInbox({ subjects: { items: [order('PO-1', '/orders/PO-1')], people: {} } });
    act(() => {
      realtime.publish(`:user:${ME.user.id}`, { type: 'work_items.my_approvals_changed', ids: [] });
    });
    await waitFor(() => {
      expect(screen.getByTestId('nav-approvals-count').textContent).toBe('1');
      expect(screen.getByTestId('portal-approvals-kpi-waiting').textContent).toContain('1');
    });
    // More wait than the first page: the count stays the exact total, the page says how many
    // it shows, and "Load more" reaches the rest (every approval is reachable).
    summary = { ...summary, approvals: 250, approvals_capped: true };
    inbox = fakePortalInbox({
      subjects: { items: [order('PO-1', '/orders/PO-1')], people: {} },
      count: 250,
      next_cursor: 'page-2',
    });
    act(() => {
      realtime.publish(`:user:${ME.user.id}`, { type: 'work_items.my_approvals_changed', ids: [] });
    });
    await waitFor(() => {
      expect(screen.getByTestId('nav-approvals-count').textContent).toBe('250');
      expect(screen.getByTestId('portal-approvals-kpi-waiting').textContent).toContain('250');
      expect(screen.getByTestId('portal-approvals-more').textContent).toContain('Showing 1 of 250');
    });
    fireEvent.click(screen.getByTestId('portal-approvals-load-more'));
    expect(await screen.findByTestId('portal-approval-other-PO-201')).toBeDefined();
    expect(screen.getByTestId('portal-approval-other-PO-1')).toBeDefined(); // the first page stays
  });

  it('R-02: the bell is in the portal header too, and an entry opens its portal page', async () => {
    window.history.pushState({}, '', '/announcements');
    const entry = fakeNotification({
      record_type: 'service_request',
      display_id: 'SR-19',
      title: 'SR-19 was approved: New laptop',
      // The server stores the portal path for a requester (REQ-PRT-024): never a console one.
      link: '/service-requests/01900000-0000-7000-8000-0000000005r1',
    });
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/notifications': {
        body: { items: [entry], next_cursor: null, unread: 1 },
      },
      'POST /api/v1/notifications/read': { body: { changed: 1, unread: 0 } },
    });
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('notifications-bell'));
    const drawer = await screen.findByTestId('notifications-drawer');
    fireEvent.click(await within(drawer).findByTestId('notification-item'));
    await waitFor(() => {
      expect(window.location.pathname).toBe(entry.link);
    });
  });

  it('R-02: the header search opens the portal search (button and Ctrl+K), never a palette', async () => {
    window.history.pushState({}, '', '/announcements');
    const fake = fakeApi(BASE);
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByTestId('open-palette'));
    await waitFor(() => {
      expect(window.location.pathname).toBe('/search');
    });
    expect(screen.queryByRole('dialog')).toBeNull(); // the console palette opens as a dialog
    window.history.pushState({}, '', '/announcements');
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    await waitFor(() => {
      expect(window.location.pathname).toBe('/search');
    });
  });

  it('R-03: the requester sees their own text size, as in the console (one design)', async () => {
    window.history.pushState({}, '', '/announcements');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/auth/me': {
        body: fakeSession({ user_type: 'requester', roles: ['requester'], text_scale: 130 }),
      },
    });
    restore = fake.restore;
    render(<App />);
    await waitFor(() => {
      expect(document.documentElement.dataset.textScale).toBe('130');
    });
  });

  it('G2: on a phone the menu is a drawer, main destinations first', async () => {
    phone();
    window.history.pushState({}, '', '/announcements');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/summary': { body: { ...SUMMARY, may_approve: true } },
    });
    restore = fake.restore;
    render(<App />);
    const button = await screen.findByTestId('nav-menu-button');
    expect(button.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(button);
    // The console's shell (R-01): its phone drawer, with the requester's menu only.
    const drawer = await screen.findByTestId('nav-drawer');
    const names = (await within(drawer).findAllByRole('menuitem')).map((item) => item.textContent);
    expect(names.slice(0, 4)).toEqual(['Home', 'Service catalogue', 'My requests', 'Approvals']);
    expect(names).toContain('Announcements');
    fireEvent.click(within(drawer).getByRole('link', { name: 'Home' }));
    await waitFor(() => {
      expect(window.location.pathname).toBe('/');
    });
  });

  // Haider, 12-15: Approvals only for someone who approves, by any of four paths.
  it.each([
    ['nothing waits, may not approve, decided nothing', {}, false],
    ['something waits now', { approvals: 1 }, true],
    ['may approve (named, a group, a manager…)', { may_approve: true }, true],
    ['decided one in the last 30 days', { decided_recently: 2 }, true],
  ])('Approvals in the menu and on the home: %s', async (_name, change, shown) => {
    window.history.pushState({}, '', '/');
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/summary': { body: { ...SUMMARY, ...change } },
      'GET /api/v1/catalog/items': { body: [] },
      'GET /api/v1/catalog/items/popular': { body: [] },
    });
    restore = fake.restore;
    render(<App />);
    await screen.findByTestId('portal-summary');
    const names = await entries();
    expect(names.some((n) => n.startsWith('Approvals'))).toBe(shown); // with its count
    expect(screen.queryByTestId('portal-summary-approvals') !== null).toBe(shown);
  });

  it('arriving from an approval mail shows Approvals for the browser session', async () => {
    window.history.pushState({}, '', '/service-requests/sr-1?from=approvals');
    const fake = fakeApi({ ...BASE, 'GET /api/v1/portal/summary': { body: SUMMARY } });
    restore = fake.restore;
    const view = render(<App />);
    expect(await entries()).toContain('Approvals');
    view.unmount();
    // Elsewhere later in the same session, it stays.
    window.history.pushState({}, '', '/announcements');
    render(<App />);
    expect(await entries()).toContain('Approvals');
  });

  it('fix 4/5: a service request card says what it waits on; the tab searches', async () => {
    window.history.pushState({}, '', '/service-requests');
    const row = (id: string, display: string, waiting: unknown) => ({
      id,
      display_id: display,
      subject: `Laptop ${display}`,
      portal_status: 'awaiting_approval',
      reach: 'own',
      requester_id: ME.user.id,
      answers: {},
      created_at: '2026-12-14T09:00:00Z',
      updated_at: '2026-12-15T09:00:00Z',
      version: 1,
      waiting_on: waiting,
    });
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/portal/summary': { body: SUMMARY },
      'GET /api/v1/portal/service-requests': {
        body: {
          items: [
            row('a', 'SR-1', { kind: 'approval', names: ['Tariq Mehmood'], administrators: false }),
            row('b', 'SR-2', { kind: 'approval', names: [], administrators: true }),
            row('e', 'SR-5', {
              kind: 'approval',
              names: ['Tariq Mehmood', 'Sara Khan', 'Bilal Hussain', 'Ali Raza'],
              administrators: false,
            }),
            row('c', 'SR-3', { kind: 'step', names: [], step: 'Install', position: 2, total: 3 }),
            row('d', 'SR-4', { kind: 'step', names: [], step: null, position: 1, total: 2 }),
          ],
          next_cursor: null,
          has_more: false,
        },
      },
    });
    restore = fake.restore;
    render(<App />);
    const text = async (display: string) =>
      within(await screen.findByTestId(`portal-service-request-${display}`)).getByTestId(
        'portal-service-request-waiting',
      ).textContent;
    expect(await text('SR-1')).toBe('Waiting for approval by Tariq Mehmood');
    expect(await text('SR-2')).toBe('Waiting for approval by the approval administrators');
    expect(await text('SR-5')).toBe('Waiting for approval by Tariq Mehmood, Sara Khan +2');
    expect(await text('SR-3')).toBe('Step 2 of 3 · Install');
    expect(await text('SR-4')).toBe('Step 1 of 2 · Fulfilment'); // an internal step stays unnamed
    expect(
      within(screen.getByTestId('portal-service-request-SR-1')).getByText(/^Raised /),
    ).toBeDefined();
    const box = screen.getByTestId('portal-service-requests-search');
    const input = box instanceof HTMLInputElement ? box : box.querySelector('input');
    if (input === null) throw new Error('no search input');
    fireEvent.change(input, { target: { value: 'laptop' } });
  });
});
