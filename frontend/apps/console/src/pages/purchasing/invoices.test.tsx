import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { formatMoney } from './look';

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

// QA-1223-7/8: the Add invoice form. The total is the printed one, typed, never prefilled; the
// expected figure beside it follows the ticked lines with the order's tax (the server's rule), and
// the difference is said in words. Line inputs group thousands and name their line; a phone
// stacks each line (the test setup's matchMedia matches nothing: a phone by default).
describe('the Add invoice form (QA-1223-7/8)', () => {
  const CABLES = 'a0000000-0000-7000-8000-0000000000f6';
  const taxed = {
    ...order,
    tax_rate: '17.00',
    lines: [
      order.lines[0],
      {
        id: CABLES,
        position: 1,
        kind: 'consumable',
        item_text: 'Cables',
        product_id: null,
        quantity: 10,
        received_quantity: 0,
        unit_cost: '1250.50',
        line_total: '12505.00',
      },
    ],
    line_count: 2,
  };
  const narrowMedia = Object.getOwnPropertyDescriptor(window, 'matchMedia');
  afterEach(() => {
    if (narrowMedia !== undefined) Object.defineProperty(window, 'matchMedia', narrowMedia);
  });
  const wide = () => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: (query: string) => ({
        matches: query.includes('min-width'),
        media: query,
        onchange: null,
        addListener: () => undefined,
        removeListener: () => undefined,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
        dispatchEvent: () => false,
      }),
    });
  };
  const ADD = `/api/v1/procurement/purchase-orders/${ORDER}/invoices`;

  async function openForm(locale: 'en' | 'ar' = 'en') {
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['technician'], locale },
        {
          permissions: [
            ...fakePermissions('technician'),
            grant('purchase_orders.view'),
            grant('purchase_orders.view_costs'),
            grant('purchase_orders.edit'),
          ],
        },
      ),
      routes: {
        ...routes(() => listing([])),
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: taxed,
          headers: { ETag: '"6"' },
        },
        [`POST ${ADD}`]: () => ({ status: 201, body: listing([flagged]) }),
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-invoice-add'));
    const dialog = await screen.findByTestId('purchase-order-invoice-dialog');
    return { fake, dialog };
  }
  const typeIn = (input: HTMLElement, value: string) => {
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value } });
    fireEvent.blur(input);
  };
  const amountInput = (dialog: HTMLElement) =>
    within(dialog).getByTestId<HTMLInputElement>('purchase-order-invoice-amount');
  // What a reader sees: no-break spaces as spaces, no direction marks or isolates.
  const plain = (text: string | null | undefined) =>
    (text ?? '').replace(/\u00a0/g, ' ').replace(/[\u200e\u200f\u2066-\u2069]/g, '');
  const expected = (dialog: HTMLElement) =>
    plain(within(dialog).getByTestId('purchase-order-invoice-expected-amount').textContent);
  const difference = (dialog: HTMLElement) =>
    plain(within(dialog).getByTestId('purchase-order-invoice-difference').textContent);

  it('starts the printed total empty, and will not save without it', async () => {
    const { fake, dialog } = await openForm();
    expect(within(dialog).getByText('Invoice total (as printed)')).toBeTruthy();
    expect(amountInput(dialog).value).toBe('');
    expect(within(dialog).queryByText(/copy/i)).toBeNull();
    typeIn(within(dialog).getByTestId('purchase-order-invoice-number'), 'INV-9');
    fireEvent.click(screen.getByTestId('purchase-order-invoice-save'));
    expect(await within(dialog).findByText('Type the total printed on the invoice.')).toBeTruthy();
    expect(fake.find('POST', ADD)).toHaveLength(0);
  });

  it('works out the expected figure from the ticked lines with the order’s tax, live', async () => {
    const { dialog } = await openForm();
    // Setup day ticked (2 received × 100) + 17% = 234.
    await waitFor(() => {
      expect(expected(dialog)).toBe('PKR 234');
    });
    expect(dialog.textContent).toContain('Includes tax at 17%');
    // Ticking Cables (1 × 1,250.50): 1,450.50 + 246.59 (246.585 rounded half up) = 1,697.09.
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Bill Cables' }));
    await waitFor(() => {
      expect(expected(dialog)).toBe('PKR 1,697.09');
    });
    // Three setup days: 1,550.50 + 263.59 = 1,814.09.
    typeIn(within(dialog).getByLabelText('Quantity billed for Setup day'), '3');
    await waitFor(() => {
      expect(expected(dialog)).toBe('PKR 1,814.09');
    });
    const totals = within(dialog).getAllByTestId('purchase-order-invoice-line-total');
    expect(totals.map((el) => plain(el.textContent))).toEqual(['PKR 300', 'PKR 1,250.50']);
    // Nothing ticked: said so, no figure.
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Bill Cables' }));
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Bill Setup day' }));
    await waitFor(() => {
      expect(expected(dialog)).toBe('No lines ticked');
    });
  });

  it('says under by, over by or matches in words, politely to screen readers', async () => {
    const { dialog } = await openForm();
    const said = within(dialog).getByTestId('purchase-order-invoice-difference');
    expect(said.getAttribute('aria-live')).toBe('polite');
    expect(said.textContent).toBe(''); // nothing typed yet
    typeIn(amountInput(dialog), '200');
    await waitFor(() => {
      expect(difference(dialog)).toBe('Under by PKR 34');
    });
    typeIn(amountInput(dialog), '300');
    await waitFor(() => {
      expect(difference(dialog)).toBe('Over by PKR 66');
    });
    typeIn(amountInput(dialog), '234');
    await waitFor(() => {
      expect(difference(dialog)).toBe('Matches');
    });
  });

  it('names each line on its inputs, groups thousands, and sends plain figures', async () => {
    const { fake, dialog } = await openForm();
    expect(within(dialog).getByLabelText('Quantity billed for Setup day')).toBeTruthy();
    expect(within(dialog).getByLabelText('Unit price billed for Setup day')).toBeTruthy();
    expect(within(dialog).getByLabelText('Quantity billed for Cables')).toBeTruthy();
    const cablesPrice = within(dialog).getByLabelText('Unit price billed for Cables');
    expect((cablesPrice as HTMLInputElement).value).toBe('1,250.50');
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Bill Cables' }));
    typeIn(within(dialog).getByLabelText('Quantity billed for Cables'), '1200');
    typeIn(within(dialog).getByTestId('purchase-order-invoice-number'), 'INV-9');
    typeIn(amountInput(dialog), '1755824.09');
    await waitFor(() => {
      expect(amountInput(dialog).value).toBe('1,755,824.09');
    });
    expect(
      within(dialog).getByLabelText<HTMLInputElement>('Quantity billed for Cables').value,
    ).toBe('1,200');
    fireEvent.click(screen.getByTestId('purchase-order-invoice-save'));
    await waitFor(() => {
      expect(fake.find('POST', ADD)).toHaveLength(1);
    });
    const [sent] = fake.find('POST', ADD);
    expect(sent?.body).toMatchObject({
      number: 'INV-9',
      amount: '1755824.09',
      lines: [
        { line_id: LINE, quantity: 2, unit_cost: '100.00' },
        { line_id: CABLES, quantity: 1200, unit_cost: '1250.50' },
      ],
    });
  });

  it('stacks each line at phone width, and lays them out in columns when wide', async () => {
    const { dialog } = await openForm();
    const stacked = within(dialog).getByTestId('purchase-order-invoice-lines-stacked');
    const groups = within(stacked).getAllByRole('group');
    expect(groups.map((g) => g.getAttribute('aria-label'))).toEqual(['Setup day', 'Cables']);
    const [first] = groups;
    if (first === undefined) throw new Error('no line shown');
    expect(within(first).getByText('Quantity billed')).toBeTruthy();
    expect(within(first).getByText('Unit price billed')).toBeTruthy();
    expect(within(dialog).queryByTestId('purchase-order-invoice-lines-table')).toBeNull();
  });

  it('shows column headers when wide', async () => {
    wide();
    const { dialog } = await openForm();
    const headers = await within(dialog).findByTestId('purchase-order-invoice-line-headers');
    expect(headers.textContent).toContain('Quantity billed');
    expect(headers.textContent).toContain('Unit price billed');
    expect(headers.textContent).toContain('Line total');
    expect(within(dialog).queryByTestId('purchase-order-invoice-lines-stacked')).toBeNull();
  });

  it('reads right to left in Arabic, stacked at phone width, with no raw codes', async () => {
    const { dialog } = await openForm('ar');
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
    await waitFor(() => {
      expect(dialog.textContent).toContain('إجمالي الفاتورة (كما هو مطبوع)');
    });
    expect(dialog.textContent).toContain('المتوقع من البنود المحددة');
    expect(within(dialog).getByTestId('purchase-order-invoice-lines-stacked')).toBeTruthy();
    expect(within(dialog).getByLabelText(/^الكمية المفوترة لـ \W*Setup day\W*$/)).toBeTruthy();
    typeIn(amountInput(dialog), '200');
    await waitFor(() => {
      expect(difference(dialog)).toBe(`أقل بمقدار ${plain(formatMoney('ar', 'PKR', '34.00'))}`);
    });
    expect(dialog.textContent).not.toMatch(/purchase_order\.|[a-z]+_[a-z]+/);
  });
});
