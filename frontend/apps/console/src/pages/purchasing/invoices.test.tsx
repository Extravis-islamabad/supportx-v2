import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// WP-065 B5 (PUR-011, PUR-012): an order's invoices and the three-way match on the order page.
// Money: no section without purchase_orders.view_costs. A flagged invoice is accepted or
// disputed with a reason, never by the person who entered it.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ORDER = 'a0000000-0000-7000-8000-0000000000f1';
const LINE = 'a0000000-0000-7000-8000-0000000000f2';
const INVOICE = 'a0000000-0000-7000-8000-0000000000f3';
const CLERK = 'a0000000-0000-7000-8000-0000000000f4';
const FINANCE = 'a0000000-0000-7000-8000-0000000000f5';
const now = new Date().toISOString();

const order = {
  id: ORDER,
  display_id: 'PO-2027-0002',
  title: 'On-site setup',
  status: 'partly_received',
  vendor_id: null,
  contract_id: null,
  requester_id: CLERK,
  cost_centre: null,
  cost_centre_id: null,
  deliver_site_id: null,
  deliver_note: null,
  needed_by: null,
  currency: 'PKR',
  tax_rate: '0.00',
  subtotal: '500.00',
  tax_amount: '0.00',
  total: '500.00',
  notes: null,
  status_changed_at: null,
  created_at: now,
  created_by: CLERK,
  updated_at: now,
  deleted_at: null,
  version: 6,
  lines: [
    {
      id: LINE,
      position: 0,
      kind: 'service',
      item_text: 'Setup day',
      product_id: null,
      quantity: 5,
      received_quantity: 2,
      unit_cost: '100.00',
      line_total: '500.00',
    },
  ],
  line_count: 1,
  actions: [],
  names: {},
};

const flagged = {
  id: INVOICE,
  purchase_order_id: ORDER,
  number: 'INV-3',
  received_on: '2027-01-11',
  due_on: null,
  amount: '300.00',
  comments: null,
  remind: false,
  reminded_on: null,
  match_state: 'flagged',
  match_reasons: ['over_invoiced'],
  decided_by: null,
  decided_by_name: null,
  decided_at: null,
  decision_reason: null,
  created_at: now,
  created_by: CLERK,
  created_by_name: 'Omar Farooq',
  lines: [{ line_id: LINE, quantity: 3, unit_cost: '100.00' }],
  may_accept: true,
  may_dispute: true,
};

const listing = (invoices: object[]) => ({
  invoices,
  invoiced_total: '300.00',
  outstanding: '200.00',
  currency: 'PKR',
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

function routes(invoices: () => object) {
  return {
    [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
      body: order,
      headers: { ETag: '"6"' },
    },
    [`GET /api/v1/procurement/purchase-orders/${ORDER}/receipts`]: { body: [] },
    [`GET /api/v1/procurement/purchase-orders/${ORDER}/invoices`]: () => ({ body: invoices() }),
    [`GET /api/v1/files/records/purchase_order/${ORDER}`]: { body: [] },
  };
}

describe('an order’s invoices (B5)', () => {
  it('shows a flagged invoice with its reason, and finance accepts it with a reason', async () => {
    let shown: object = listing([flagged]);
    const accepted = {
      ...flagged,
      match_state: 'accepted',
      decided_by: FINANCE,
      decided_by_name: 'Nadia Iqbal',
      decided_at: now,
      decision_reason: 'Third day agreed',
      may_accept: false,
      may_dispute: false,
    };
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['technician'] },
        {
          permissions: [
            ...fakePermissions('technician'),
            grant('purchase_orders.view'),
            grant('purchase_orders.view_costs'),
            grant('purchase_orders.match_invoices'),
          ],
        },
      ),
      routes: {
        ...routes(() => shown),
        [`POST /api/v1/procurement/purchase-orders/${ORDER}/invoices/${INVOICE}/accept`]: () => {
          shown = listing([accepted]);
          return { body: shown };
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    const section = await screen.findByTestId('purchase-order-invoices');
    const row = await within(section).findByTestId('purchase-order-invoice');
    expect(within(row).getByTestId('invoice-match-state').textContent).toBe('Flagged');
    expect(within(row).getByTestId('invoice-match-reasons').textContent).toContain(
      'More billed than received',
    );
    expect(within(section).getByTestId('purchase-order-invoiced').textContent).toContain('300');
    fireEvent.click(within(row).getByTestId('purchase-order-invoice-accept'));
    const dialog = await screen.findByTestId('purchase-order-invoice-decision');
    fireEvent.change(within(dialog).getByTestId('purchase-order-invoice-reason'), {
      target: { value: 'Third day agreed' },
    });
    fireEvent.click(screen.getByTestId('purchase-order-invoice-decide'));
    await waitFor(() => {
      expect(
        fake.find(
          'POST',
          `/api/v1/procurement/purchase-orders/${ORDER}/invoices/${INVOICE}/accept`,
        ),
      ).toHaveLength(1);
    });
    const [sent] = fake.find(
      'POST',
      `/api/v1/procurement/purchase-orders/${ORDER}/invoices/${INVOICE}/accept`,
    );
    expect(sent?.headers.get('If-Match')).toBe('"6"');
    expect(sent?.body).toEqual({ reason: 'Third day agreed' });
    const decision = await screen.findByTestId('invoice-decision');
    expect(decision.textContent).toContain('Nadia Iqbal');
    expect(decision.textContent).toContain('Third day agreed');
  });

  it('offers no accept to the one who entered it, and says why', async () => {
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['technician'] },
        {
          permissions: [
            grant('purchase_orders.view'),
            grant('purchase_orders.view_costs'),
            grant('purchase_orders.match_invoices'),
          ],
        },
      ),
      routes: routes(() => listing([{ ...flagged, may_accept: false }])),
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    const row = await screen.findByTestId('purchase-order-invoice');
    expect(within(row).queryByTestId('purchase-order-invoice-accept')).toBeNull();
    expect(within(row).getByTestId('purchase-order-invoice-dispute')).toBeTruthy();
    expect(row.textContent).toContain('someone else must accept it');
  });

  it('has no invoices section without the cost right, and never asks for them', async () => {
    const fake = consoleApi({
      me: fakeSession({ roles: ['technician'] }, { permissions: [grant('purchase_orders.view')] }),
      routes: routes(() => listing([flagged])),
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    await screen.findByTestId('purchase-order-items'); // the order has loaded
    expect(screen.queryByTestId('purchase-order-invoices')).toBeNull();
    expect(fake.find('GET', `/api/v1/procurement/purchase-orders/${ORDER}/invoices`)).toHaveLength(
      0,
    );
  });
});
