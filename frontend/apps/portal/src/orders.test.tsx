import { render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { ServiceRequestOrder } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';

import { App } from './App';

// WP-047b S4b (REQ-SR-013): an order of several items, as the portal shows it, and the strip on
// one of its requests that leads there.

const ORDER = '01a1a2b3-0000-7000-8000-00000000d001';
const LAPTOP = '01a1a2b3-0000-7000-8000-00000000c601';
const MONITOR = '01a1a2b3-0000-7000-8000-00000000c602';
const BASE = {
  'GET /api/v1/auth/me': { body: fakeSession({ user_type: 'requester', roles: ['requester'] }) },
  'GET /api/v1/entitlements': { body: fakeEntitlements() },
  'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
};

function anOrder(over: Partial<ServiceRequestOrder> = {}): ServiceRequestOrder {
  return {
    id: ORDER,
    display_id: 'ORD-12',
    status: 'open',
    source: 'cart',
    bundle_item_id: null,
    requester_id: '01a1a2b3-0000-7000-8000-0000000000aa',
    created_at: '2026-12-16T09:00:00Z',
    closed_at: null,
    version: 1,
    requests: [
      {
        id: LAPTOP,
        display_id: 'SR-31',
        subject: 'New laptop',
        catalog_item_id: null,
        status: 'in_progress',
        status_category: 'open',
        part: 'in_progress',
      },
      {
        id: MONITOR,
        display_id: 'SR-32',
        subject: 'Second monitor',
        catalog_item_id: null,
        status: 'rejected',
        status_category: 'closed',
        part: 'rejected',
      },
    ],
    hidden: 0,
    progress: [
      { part: 'in_progress', count: 1 },
      { part: 'fulfilled', count: 0 },
      { part: 'closed', count: 0 },
      { part: 'rejected', count: 1 },
      { part: 'canceled', count: 0 },
    ],
    ...over,
  };
}

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

describe('portal: an order of several items', () => {
  it('shows its requests, how they stand, and links each to its page', async () => {
    window.history.pushState({}, '', `/service-requests/orders/${ORDER}`);
    const fake = fakeApi({
      ...BASE,
      [`GET /api/v1/service-requests/orders/${ORDER}`]: { body: anOrder() },
    });
    restore = fake.restore;
    render(<App />);
    expect((await screen.findByTestId('portal-order-id')).textContent).toBe('ORD-12');
    expect(screen.getByTestId('portal-order-status').textContent).toBe('Open');
    const progress = screen.getByTestId('portal-order-progress');
    expect(within(progress).getByTestId('portal-order-part-in_progress').textContent).toBe(
      'In progress: 1',
    );
    expect(within(progress).getByTestId('portal-order-part-rejected').textContent).toBe(
      'Rejected: 1',
    );
    // Parts with none are left out rather than shown as 0.
    expect(within(progress).queryByTestId('portal-order-part-closed')).toBeNull();
    const links = screen.getAllByTestId('portal-order-request');
    expect(links.map((a) => a.getAttribute('href'))).toEqual([
      `/service-requests/${LAPTOP}`,
      `/service-requests/${MONITOR}`,
    ]);
    expect(screen.queryByTestId('portal-order-hidden')).toBeNull(); // none hidden
  });

  it('counts the requests not shown only when the server tells this reader', async () => {
    window.history.pushState({}, '', `/service-requests/orders/${ORDER}`);
    const fake = fakeApi({
      ...BASE,
      [`GET /api/v1/service-requests/orders/${ORDER}`]: { body: anOrder({ hidden: 2 }) },
    });
    restore = fake.restore;
    const { unmount } = render(<App />);
    expect((await screen.findByTestId('portal-order-hidden')).textContent).toBe(
      '2 more requests in this order are not shown to you.',
    );
    unmount();
    restore();
    const told = fakeApi({
      ...BASE,
      [`GET /api/v1/service-requests/orders/${ORDER}`]: { body: anOrder({ hidden: null }) },
    });
    restore = told.restore;
    render(<App />);
    await screen.findByTestId('portal-order-id');
    await waitFor(() => {
      expect(told.find('GET', `/api/v1/service-requests/orders/${ORDER}`)).toHaveLength(1);
    });
    expect(screen.queryByTestId('portal-order-hidden')).toBeNull(); // null: say nothing
  });

  it('says not found when the order is not theirs to see', async () => {
    window.history.pushState({}, '', `/service-requests/orders/${ORDER}`);
    const fake = fakeApi({ ...BASE });
    restore = fake.restore;
    render(<App />);
    expect(
      await screen.findByText('This order does not exist or is not yours to see.'),
    ).toBeDefined();
  });

  it('a failure other than not found offers to try again, never "not found"', async () => {
    window.history.pushState({}, '', `/service-requests/orders/${ORDER}`);
    const fake = fakeApi({
      ...BASE,
      [`GET /api/v1/service-requests/orders/${ORDER}`]: {
        status: 503,
        body: { type: 'about:blank', title: 'Unavailable', status: 503, code: 'unavailable' },
      },
    });
    restore = fake.restore;
    render(<App />);
    expect(await screen.findByTestId('portal-order-retry')).toBeDefined();
    expect(screen.queryByText('This order does not exist or is not yours to see.')).toBeNull();
  });

  it('a request of an order leads to the order', async () => {
    const me = fakeSession({ user_type: 'requester', roles: ['requester'] });
    window.history.pushState({}, '', `/service-requests/${LAPTOP}`);
    const fake = fakeApi({
      ...BASE,
      'GET /api/v1/auth/me': { body: me },
      [`GET /api/v1/portal/service-requests/${LAPTOP}`]: {
        body: {
          id: LAPTOP,
          display_id: 'SR-31',
          subject: 'New laptop',
          portal_status: 'in_progress',
          reach: 'own',
          requester_id: me.user.id,
          on_behalf_of_id: null,
          catalog_item_id: null,
          order_id: ORDER,
          answers: {},
          approval_status: null,
          created_at: '2026-12-16T09:00:00Z',
          updated_at: '2026-12-16T09:00:00Z',
          resolution: null,
          version: 2,
        },
      },
      [`GET /api/v1/service-requests/orders/${ORDER}`]: { body: anOrder() },
    });
    restore = fake.restore;
    render(<App />);
    const strip = await screen.findByTestId('portal-request-order');
    expect(strip.textContent).toContain('Part of order');
    expect(within(strip).getByRole('link').getAttribute('href')).toBe(
      `/service-requests/orders/${ORDER}`,
    );
    expect(within(strip).getByRole('link').textContent).toBe('ORD-12');
  });
});
