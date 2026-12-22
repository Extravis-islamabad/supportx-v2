import { act, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// Demo step 5 (the coordinator's option 2, 12-22): the order shows what came in and the
// licences made from it, live, so the asset manager goes PO → RCV-n → licence from the order.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ORDER = 'a0000000-0000-7000-8000-0000000000e1';
const LINE = 'a0000000-0000-7000-8000-0000000000e2';
const LICENCE = 'a0000000-0000-7000-8000-0000000000e3';
const PERSON = 'a0000000-0000-7000-8000-0000000000e4';
const now = new Date().toISOString();

const order = {
  id: ORDER,
  display_id: 'PO-2027-0001',
  title: 'Office 2024 seats',
  status: 'ordered',
  vendor_id: null,
  contract_id: null,
  requester_id: PERSON,
  cost_centre: null,
  cost_centre_id: null,
  deliver_site_id: null,
  deliver_note: null,
  needed_by: null,
  currency: 'PKR',
  tax_rate: '0.00',
  subtotal: '210000.00',
  tax_amount: '0.00',
  total: '210000.00',
  notes: null,
  status_changed_at: null,
  created_at: now,
  created_by: PERSON,
  updated_at: now,
  deleted_at: null,
  version: 4,
  lines: [
    {
      id: LINE,
      position: 0,
      kind: 'software',
      item_text: 'Office 2024',
      product_id: null,
      quantity: 5,
      received_quantity: 0,
      unit_cost: '42000.00',
      line_total: '210000.00',
    },
  ],
  line_count: 1,
  actions: [],
  names: { [PERSON]: { label: 'Sadia Asset Manager', restricted: false, gone: false } },
};

const receipt = {
  id: 'a0000000-0000-7000-8000-0000000000e5',
  display_id: 'RCV-1',
  received_by: PERSON,
  received_by_name: 'Sadia Asset Manager',
  received_at: now,
  note: null,
  site_id: null,
  lines: [{ line_id: LINE, quantity: 5, serials: [] }],
};

const licence = { id: LICENCE, display_id: 'LIC-12', quantity: 5 };
const page = (items: object[]) => ({
  items,
  next_cursor: null,
  has_more: false,
  estimated_total: items.length,
});

const grant = (key: string) => ({
  key,
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
});

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

describe('the order shows what came in (demo step 5)', () => {
  it('lists its receipts and licences, each opening the licence, and updates live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    let receipts: object[] = [];
    let licences: object[] = [];
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['technician'] },
        {
          permissions: [
            ...fakePermissions('technician'),
            grant('purchase_orders.view'),
            grant('software.view'),
          ],
        },
      ),
      routes: {
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: order,
          headers: { ETag: '"4"' },
        },
        [`GET /api/v1/procurement/purchase-orders/${ORDER}/receipts`]: () => ({ body: receipts }),
        'GET /api/v1/software/licences': () => ({ body: page(licences) }),
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    await screen.findByTestId('purchase-order-items');
    expect(screen.queryByTestId('purchase-order-received')).toBeNull(); // nothing in yet
    await waitFor(() => {
      expect(realtime.channels()).toContain(`t:${fakeSession().tenant.id}:purchase_order:${ORDER}`);
    });
    // A delivery is taken in elsewhere: the order changes on its channel, the licence list on
    // the tenant's. No reload.
    receipts = [receipt];
    licences = [licence];
    act(() => {
      realtime.publish(`:purchase_order:${ORDER}`, {
        type: 'procurement.purchase_order.changed',
        ids: [ORDER],
      });
      realtime.publish(':broadcast', { type: 'assets.software_changed', ids: [] });
    });
    const card = await screen.findByTestId('purchase-order-received');
    const row = within(card).getByTestId('purchase-order-receipt');
    expect(row.textContent).toContain('RCV-1');
    // Who took it in, by name (lane B's received_by_name).
    expect(within(row).getByTestId('purchase-order-receipt-by').textContent).toBe(
      'Sadia Asset Manager',
    );
    const made = await within(card).findByTestId('purchase-order-received-licence');
    expect(made.textContent).toContain('5 seats');
    expect(within(made).getByRole('link', { name: 'LIC-12' }).getAttribute('href')).toBe(
      `/software?tab=licences&order=${ORDER}&licence=${LICENCE}`,
    );
    expect(
      fake
        .find('GET', '/api/v1/software/licences')
        .some((c) => c.url.searchParams.get('purchase_order_id') === ORDER),
    ).toBe(true);
  });

  it('leaves the licences out for a reader without software.view', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['technician'] },
        { permissions: [grant('purchase_orders.view'), grant('purchase_orders.receive')] },
      ),
      routes: {
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: order,
          headers: { ETag: '"4"' },
        },
        // A receiver with no name to show reads as null: the row leaves the name out.
        [`GET /api/v1/procurement/purchase-orders/${ORDER}/receipts`]: {
          body: [{ ...receipt, received_by_name: null }],
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    const card = await screen.findByTestId('purchase-order-received');
    expect(card.textContent).toContain('RCV-1');
    expect(within(card).queryByTestId('purchase-order-receipt-by')).toBeNull();
    expect(within(card).queryByTestId('purchase-order-received-licences')).toBeNull();
    expect(fake.find('GET', '/api/v1/software/licences')).toHaveLength(0);
  });
});
