import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import {
  fakePermissions,
  fakeSession,
  problem,
  type FakeRoute,
} from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { openMoreActions } from '../../test/actions';
import { consoleApi } from '../../test/api';
import { formatMoney, statusTone } from './look';

// WP-065 B1 (PUR-005..008): the purchase order list, one order on the record pattern (the bid's
// mock 09: items with "x of y" received, the order and its totals), its actions as the server
// allows them, and money only for readers holding purchase_orders.view_costs (D-164).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ORDER = 'a0000000-0000-7000-8000-0000000000d1';
const CENTRE = '0193b6a0-0000-7000-8000-00000000c100'; // retired: not in the picker's list
const VENDOR = 'a0000000-0000-7000-8000-0000000000d2';
const REQUESTER = 'a0000000-0000-7000-8000-0000000000d3';
const LINE = 'a0000000-0000-7000-8000-0000000000d4';
const now = new Date().toISOString();

const line = {
  id: LINE,
  position: 0,
  kind: 'asset',
  item_text: 'Dell Latitude 5450 laptop',
  product_id: null,
  quantity: 20,
  received_quantity: 0,
  unit_cost: '350000.00',
  line_total: '7000000.00',
  makes_records: false, // free text: counted only (VMQA-62)
};

const order = {
  id: ORDER,
  display_id: 'PO-142',
  title: 'Laptops for the Lahore branch refresh',
  status: 'draft',
  vendor_id: VENDOR,
  contract_id: null,
  requester_id: REQUESTER,
  cost_centre: 'CC-4100',
  cost_centre_id: CENTRE,
  deliver_site_id: null,
  deliver_note: 'IT store room',
  needed_by: '2027-01-06',
  currency: 'PKR',
  tax_rate: '18.00',
  subtotal: '7000000.00',
  tax_amount: '1260000.00',
  total: '8260000.00',
  notes: null,
  status_changed_at: null,
  created_at: now,
  created_by: REQUESTER,
  updated_at: now,
  deleted_at: null,
  version: 4,
  lines: [line],
  line_count: 1,
  actions: [
    { action: 'submit', allowed: true, reason: null },
    { action: 'withdraw', allowed: false, reason: 'not_from_status' },
    { action: 'mark_ordered', allowed: false, reason: 'not_from_status' },
    { action: 'close', allowed: false, reason: 'not_from_status' },
    { action: 'cancel', allowed: true, reason: null },
  ],
  names: {
    [VENDOR]: { label: 'Dell Technologies', restricted: false, gone: false },
    [REQUESTER]: { label: 'Ayesha Siddiqui', restricted: false, gone: false },
  },
};

// The server's answer to a reader without the money right: the amounts are absent (D-164).
const MONEY = new Set(['subtotal', 'tax_amount', 'total', 'unit_cost', 'line_total']);
const withoutMoney = (value: object) =>
  Object.fromEntries(Object.entries(value).filter(([key]) => !MONEY.has(key)));
const orderWithoutMoney = { ...withoutMoney(order), lines: [withoutMoney(line)] };

// Intl puts a no-break space between the currency code and the amount.
const plain = (text: string | null | undefined) => (text ?? '').replace(/\u00a0/g, ' ');

function grants(rights: string[]) {
  return rights.map((right) => ({
    key: `purchase_orders.${right}`,
    scope: 'all' as const,
    scopes: ['all' as const],
    conditional: false,
  }));
}

const BUYER = fakeSession(
  { roles: ['tenant_admin'] },
  {
    permissions: [
      ...fakePermissions('tenant_admin'),
      ...grants(['view', 'create', 'edit', 'cancel', 'delete', 'view_costs']),
    ],
  },
);

const NO_PRICES = fakeSession(
  { roles: ['technician'] },
  { permissions: [...fakePermissions('technician'), ...grants(['view', 'edit'])] },
);

function api(me = BUYER, shown: object = order, extra: Record<string, FakeRoute> = {}) {
  const fake = consoleApi({
    me,
    routes: {
      'GET /api/v1/procurement/purchase-orders': {
        body: { items: [shown], next_cursor: null, has_more: false, estimated_total: 1 },
      },
      [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
        body: shown,
        headers: { ETag: '"4"' },
      },
      [`POST /api/v1/procurement/purchase-orders/${ORDER}/submit`]: {
        body: { ...shown, status: 'approved', version: 6 },
      },
      [`POST /api/v1/procurement/purchase-orders/${ORDER}/lines`]: {
        body: { ...shown, version: 5 },
      },
      [`PATCH /api/v1/procurement/purchase-orders/${ORDER}`]: {
        body: { ...shown, version: 5 },
      },
      'GET /api/v1/organization/cost-centres': { body: [] },
      ...extra,
    },
  });
  restore = fake.restore;
  return fake;
}

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

describe('Purchase orders (WP-065 B1)', () => {
  it('tones and money: waiting amber, received green; amounts in the order currency', () => {
    expect(statusTone('pending_approval')).toBe('warning');
    expect(statusTone('received')).toBe('success');
    expect(statusTone('draft')).toBe('default');
    expect(plain(formatMoney('en', 'PKR', '350000.00'))).toBe('PKR 350,000');
    expect(plain(formatMoney('en', 'PKR', '0.5'))).toBe('PKR 0.50');
    expect(formatMoney('en', 'PKR', undefined)).toBeNull();
  });

  it('the list: bold IDs, the vendor by name, the status as a tag, the total', async () => {
    setDefaultClientFactory(inertClientFactory);
    api();
    window.history.pushState({}, '', '/purchasing');
    render(<Shown />);
    const table = await screen.findByTestId('purchase-orders-table');
    expect((await within(table).findByText('PO-142')).tagName).toBe('STRONG');
    expect(within(table).getByText('Dell Technologies')).toBeDefined();
    expect(within(table).getByText('Draft')).toBeDefined();
    expect(plain(table.textContent)).toContain('PKR 8,260,000');
    expect(table.textContent).not.toContain(VENDOR);
  });

  it('the record: items with x of y received, the order and its totals, submit with If-Match', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    expect((await screen.findByTestId('purchase-order-header-status')).textContent).toBe('Draft');
    const lines = screen.getByTestId('purchase-order-lines');
    expect(within(lines).getByText('Dell Latitude 5450 laptop')).toBeDefined();
    expect(within(lines).getByText('Asset')).toBeDefined();
    expect(within(lines).getByTestId('purchase-order-line-received').textContent).toBe('0 of 20');
    expect(plain(lines.textContent)).toContain('PKR 350,000');
    const panel = screen.getByTestId('purchase-order-panel');
    expect(within(panel).getByTestId('purchase-order-vendor').textContent).toContain(
      'Dell Technologies',
    );
    expect(panel.textContent).toContain('Sales tax (18%)');
    expect(plain(within(panel).getByTestId('purchase-order-total').textContent)).toBe(
      'PKR 8,260,000',
    );
    expect(panel.textContent).not.toContain(REQUESTER);
    fireEvent.click(screen.getByTestId('purchase-order-submit'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/procurement/purchase-orders/${ORDER}/submit`)).toHaveLength(
        1,
      );
    });
    const sent = fake.find('POST', `/api/v1/procurement/purchase-orders/${ORDER}/submit`)[0];
    expect(sent?.headers.get('If-Match')).toBe('"4"');
  });

  it('without the money right: no prices or totals shown, and a new item sends none', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(NO_PRICES, orderWithoutMoney);
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    const lines = await screen.findByTestId('purchase-order-lines');
    expect(lines.textContent).not.toContain('PKR');
    expect(screen.queryByTestId('purchase-order-totals')).toBeNull();
    fireEvent.click(screen.getByTestId('purchase-order-line-add'));
    const dialog = await screen.findByTestId('purchase-order-line-dialog');
    expect(within(dialog).queryByTestId('purchase-order-line-price')).toBeNull();
    fireEvent.change(within(dialog).getByTestId('purchase-order-line-item'), {
      target: { value: 'Toner' },
    });
    fireEvent.click(screen.getByTestId('purchase-order-line-save'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/procurement/purchase-orders/${ORDER}/lines`)).toHaveLength(
        1,
      );
    });
    const sent = fake.find('POST', `/api/v1/procurement/purchase-orders/${ORDER}/lines`)[0];
    expect(sent?.body).toEqual({
      kind: 'asset',
      item_text: 'Toner',
      quantity: 1,
      product_id: null, // free text
    });
    expect(sent?.headers.get('If-Match')).toBe('"4"');
  });

  it('the cost centre (0271): picked by ID; a retired one stays shown by its code and kept', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-edit'));
    const form = await screen.findByTestId('purchase-order-form');
    const picker = within(form).getByTestId('purchase-order-form-cost-centre');
    await waitFor(() => {
      expect(picker.textContent).toContain('CC-4100');
    });
    expect(picker.textContent).not.toContain(CENTRE); // never the raw ID (rule d)
    fireEvent.click(screen.getByTestId('purchase-order-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/procurement/purchase-orders/${ORDER}`)).toHaveLength(1);
    });
    const sent = fake.find('PATCH', `/api/v1/procurement/purchase-orders/${ORDER}`)[0];
    expect(sent?.body).toMatchObject({ cost_centre_id: CENTRE });
    expect(sent?.body).not.toHaveProperty('cost_centre');
  });
});

describe("A low stock's draft without a vendor (BID-029)", () => {
  const vendorless = {
    ...order,
    title: 'Restock: Toner HP 26A at Lahore head office',
    vendor_id: null,
    lines: [{ ...line, kind: 'consumable', item_text: 'Toner HP 26A', quantity: 3 }],
    actions: order.actions.map((a) =>
      a.action === 'submit' || a.action === 'cancel'
        ? { ...a, allowed: false, reason: 'purchase_order_vendor_required' }
        : a,
    ),
    names: { [REQUESTER]: order.names[REQUESTER] },
  };

  it('the list says "No vendor yet" in words, never an empty cell or an ID', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(BUYER, vendorless);
    window.history.pushState({}, '', '/purchasing');
    render(<Shown />);
    const table = await screen.findByTestId('purchase-orders-table');
    expect((await within(table).findByTestId('purchase-order-no-vendor')).textContent).toBe(
      'No vendor yet',
    );
    expect(table.textContent).not.toContain('null');
  });

  it('the order says it in its header and properties, and why it cannot be submitted', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(BUYER, vendorless);
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    expect((await screen.findByTestId('purchase-order-header-no-vendor')).textContent).toBe(
      'No vendor yet',
    );
    expect(screen.getByTestId('purchase-order-vendor').textContent).toContain('No vendor yet');
    expect(screen.getByTestId('purchase-order-vendor-needed').textContent).toBe(
      'Choose a vendor first.',
    );
    expect(screen.queryByTestId('purchase-order-submit')).toBeNull();
  });

  it('editing it may start without a vendor, and the vendor is not sent until chosen', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(BUYER, vendorless);
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-edit'));
    const form = await screen.findByTestId('purchase-order-form');
    expect(within(form).getByTestId('purchase-order-form-vendor').textContent).toContain(
      'No vendor yet',
    );
    fireEvent.click(screen.getByTestId('purchase-order-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/procurement/purchase-orders/${ORDER}`)).toHaveLength(1);
    });
    const sent = fake.find('PATCH', `/api/v1/procurement/purchase-orders/${ORDER}`)[0];
    expect(sent?.body).not.toHaveProperty('vendor_id');
  });

  it('a submit the server refuses for the vendor is said in words (a page opened before)', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(BUYER, order, {
      [`POST /api/v1/procurement/purchase-orders/${ORDER}/submit`]: {
        status: 422,
        body: problem(422, 'validation_failed', {
          errors: [
            {
              field: 'body.vendor_id',
              code: 'purchase_order_vendor_required',
              message_key: 'errors.field.purchase_order_vendor_required',
              params: {},
            },
          ],
        }),
      },
    });
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-submit'));
    expect(
      await screen.findByText('Choose a vendor first: this order has none yet.'),
    ).toBeDefined();
    expect(document.body.textContent).not.toContain('purchase_order_vendor_required');
  });
});

describe('Receiving goods (WP-065 B3-2)', () => {
  const SOFTWARE = 'a0000000-0000-7000-8000-0000000000d5';
  const TITLE = 'a0000000-0000-7000-8000-0000000000d6';
  const ordered = {
    ...order,
    status: 'ordered',
    lines: [
      { ...line, received_quantity: 5 },
      {
        ...line,
        id: SOFTWARE,
        position: 1,
        kind: 'software',
        item_text: 'Microsoft 365 E3',
        product_id: TITLE,
        quantity: 50,
        makes_records: true,
      },
    ],
    actions: order.actions.map((a) => ({ ...a, allowed: false })),
  };
  const RECEIVER = fakeSession(
    { roles: ['tenant_admin'] },
    {
      permissions: [...fakePermissions('tenant_admin'), ...grants(['view', 'receive'])],
    },
  );

  it('item 22 (4b): "Print for receiving" opens the order\'s receiving sheet', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = consoleApi({
      me: RECEIVER,
      routes: {
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: ordered,
          headers: { ETag: '"4"' },
        },
        'GET /api/v1/units': { body: { items: [], next_cursor: null, has_more: false } },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    await screen.findByTestId('purchase-order-receive');
    const menu = await openMoreActions('purchase-order-actions');
    fireEvent.click(within(menu).getByTestId('purchase-order-receiving-sheet'));
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/purchasing/receive/${ORDER}/sheet`);
    });
  });

  it('takes a delivery in once, then says per line what was made and what was only counted', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = consoleApi({
      me: RECEIVER,
      routes: {
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: ordered,
          headers: { ETag: '"4"' },
        },
        'GET /api/v1/units': { body: { items: [], next_cursor: null, has_more: false } },
        [`POST /api/v1/procurement/purchase-orders/${ORDER}/receipts`]: {
          status: 201,
          body: {
            receipt: {
              id: 'a0000000-0000-7000-8000-0000000000e1',
              display_id: 'RCV-7',
              received_by: REQUESTER,
              received_at: now,
              note: null,
              site_id: null,
              lines: [],
            },
            order: { ...ordered, status: 'received', version: 5 },
            lines: [
              {
                line_id: LINE,
                kind: 'asset',
                quantity: 15,
                made: 'counted',
                licences: [],
                assets: [],
                stock: [],
              },
              {
                line_id: SOFTWARE,
                kind: 'software',
                quantity: 50,
                made: 'licences',
                licences: [{ id: TITLE, display_id: 'LIC-12', quantity: 50 }],
                assets: [],
                stock: [],
              },
            ],
          },
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-receive'));
    const dialog = await screen.findByTestId('purchase-order-receive-dialog');
    const rows = within(dialog).getAllByTestId('purchase-order-receive-line');
    expect(rows).toHaveLength(2);
    const laptops = rows[0];
    if (laptops === undefined) throw new Error('no laptop row');
    expect(laptops.textContent).toContain('15 of 20 still to come');
    fireEvent.change(within(laptops).getByTestId('purchase-order-receive-serials'), {
      target: { value: 'SN-1\n\n SN-2 ' },
    });
    fireEvent.click(screen.getByTestId('purchase-order-receive-save'));
    const result = await screen.findByTestId('purchase-order-receive-result');
    const sent = fake.find('POST', `/api/v1/procurement/purchase-orders/${ORDER}/receipts`)[0];
    expect(sent?.body).toEqual({
      lines: [
        { line_id: LINE, quantity: 15, serials: ['SN-1', 'SN-2'] },
        { line_id: SOFTWARE, quantity: 50, serials: [] },
      ],
      site_id: null,
      note: null,
    });
    expect(sent?.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f-]{36}$/);
    const made = within(result).getAllByTestId('purchase-order-receive-made');
    expect(made.map((m) => m.textContent)).toEqual([
      'Counted as received; no record made',
      'Licences made',
    ]);
    expect(within(result).getByTestId('purchase-order-receive-licence').textContent).toContain(
      'LIC-12',
    );
    expect(result.textContent).not.toContain(TITLE); // never a raw ID (rule d)
    // Demo step 5: one click to the licence, its order filter and its dialog (#1019).
    expect(
      within(within(result).getByTestId('purchase-order-receive-licence'))
        .getByRole('link', { name: 'LIC-12' })
        .getAttribute('href'),
    ).toBe(`/software?tab=licences&order=${ORDER}&licence=${TITLE}`);
  });

  it('names the assets a line made by their tags once assets receives them', async () => {
    setDefaultClientFactory(inertClientFactory);
    const laptopsOnly = { ...ordered, lines: [ordered.lines[0]] };
    const fake = consoleApi({
      me: RECEIVER,
      routes: {
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: laptopsOnly,
          headers: { ETag: '"4"' },
        },
        'GET /api/v1/units': { body: { items: [], next_cursor: null, has_more: false } },
        [`POST /api/v1/procurement/purchase-orders/${ORDER}/receipts`]: {
          status: 201,
          body: {
            receipt: {
              id: 'a0000000-0000-7000-8000-0000000000e2',
              display_id: 'RCV-8',
              received_by: REQUESTER,
              received_at: now,
              note: null,
              site_id: null,
              lines: [],
            },
            order: { ...laptopsOnly, status: 'partly_received', version: 5 },
            lines: [
              {
                line_id: LINE,
                kind: 'asset',
                quantity: 2,
                made: 'assets',
                licences: [],
                assets: [
                  { id: 'a0000000-0000-7000-8000-0000000000f1', tag: 'AST-0042', serial: 'SN-1' },
                  { id: 'a0000000-0000-7000-8000-0000000000f2', tag: null, serial: null },
                ],
                stock: [],
              },
            ],
          },
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-receive'));
    await screen.findByTestId('purchase-order-receive-dialog');
    fireEvent.click(screen.getByTestId('purchase-order-receive-save'));
    const result = await screen.findByTestId('purchase-order-receive-result');
    expect(within(result).getByTestId('purchase-order-receive-made').textContent).toBe(
      'Assets made',
    );
    expect(
      within(result)
        .getAllByTestId('purchase-order-receive-asset')
        .map((a) => a.textContent),
    ).toEqual(['AST-0042', 'No tag yet']);
    const tagged = within(result).getByRole('link', { name: 'AST-0042' });
    expect(tagged.getAttribute('href')).toMatch(/^\/assets\/[0-9a-f-]{36}$/);
  });

  it('shows what was made as text, not a link, to a receiver who may not open it', async () => {
    // The demo storekeeper (lane B, 12-21): receives goods, but holds neither assets.view nor
    // software.view, so a link would only lead to a no-access page.
    setDefaultClientFactory(inertClientFactory);
    const STOREKEEPER = fakeSession(
      { roles: ['technician'] },
      { permissions: grants(['view', 'receive']) },
    );
    const fake = consoleApi({
      me: STOREKEEPER,
      routes: {
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: ordered,
          headers: { ETag: '"4"' },
        },
        'GET /api/v1/units': { body: { items: [], next_cursor: null, has_more: false } },
        [`POST /api/v1/procurement/purchase-orders/${ORDER}/receipts`]: {
          status: 201,
          body: {
            receipt: {
              id: 'a0000000-0000-7000-8000-0000000000e3',
              display_id: 'RCV-9',
              received_by: REQUESTER,
              received_at: now,
              note: null,
              site_id: null,
              lines: [],
            },
            order: { ...ordered, status: 'received', version: 5 },
            lines: [
              {
                line_id: LINE,
                kind: 'asset',
                quantity: 1,
                made: 'assets',
                licences: [],
                assets: [
                  { id: 'a0000000-0000-7000-8000-0000000000f3', tag: 'AST-0043', serial: null },
                ],
                stock: [],
              },
              {
                line_id: SOFTWARE,
                kind: 'software',
                quantity: 50,
                made: 'licences',
                licences: [{ id: TITLE, display_id: 'LIC-13', quantity: 50 }],
                assets: [],
                stock: [],
              },
            ],
          },
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-receive'));
    await screen.findByTestId('purchase-order-receive-dialog');
    fireEvent.click(screen.getByTestId('purchase-order-receive-save'));
    const result = await screen.findByTestId('purchase-order-receive-result');
    expect(within(result).getByTestId('purchase-order-receive-asset').textContent).toBe('AST-0043');
    expect(within(result).getByTestId('purchase-order-receive-licence').textContent).toContain(
      'LIC-13',
    );
    expect(within(result).queryAllByRole('link')).toHaveLength(0);
  });

  it('shows no Receive button without the right, or before the order is ordered', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(BUYER, ordered); // the buyer holds view/create/edit… but not receive
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    await screen.findByTestId('purchase-order-header-status');
    expect(screen.queryByTestId('purchase-order-receive')).toBeNull();
  });
});

describe('The order page looks finished (VMQA-61) and warns before receiving (VMQA-62)', () => {
  const approved = {
    ...order,
    status: 'approved',
    actions: order.actions.map((a) => ({
      ...a,
      allowed: a.action === 'mark_ordered' || a.action === 'cancel',
    })),
  };

  it('the type tile, the next step as the primary button, the type chip and the received bar', async () => {
    api(BUYER, approved);
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    await screen.findByTestId('purchase-order-record');
    const tile = screen.getByTestId('record-kind-tile');
    expect(tile.getAttribute('data-kind')).toBe('purchase_order');
    // Mark as ordered is the primary step, and only there (not again under More).
    const [primary, ...again] = screen.getAllByTestId('purchase-order-mark_ordered');
    expect(again).toHaveLength(0);
    expect(primary?.closest('button')?.className).toContain('ant-btn-primary');
    expect(screen.getByTestId(`purchase-order-line-kind-${LINE}`).textContent).toBe('Asset');
    expect(screen.getByTestId('purchase-order-line-received-bar')).toBeTruthy();
    expect(screen.getByTestId('purchase-order-currency').textContent).toContain('PKR');
    expect(screen.getByTestId('purchase-order-currency').textContent).toMatch(/Pakistani rupee/i);
    // Haider 12-27 (1): the free-text Asset line says "No product" on the order itself.
    expect(screen.getByTestId(`purchase-order-line-no-product-${LINE}`).textContent).toBe(
      'No product',
    );
  });

  it('the receive dialog says a free-text Asset line makes no asset, before Receive', async () => {
    const ordered = {
      ...order,
      status: 'ordered',
      lines: [
        line, // free text
        {
          ...line,
          id: 'a0000000-0000-7000-8000-0000000000d7',
          product_id: LINE,
          makes_records: true,
        },
      ],
      actions: order.actions.map((a) => ({ ...a, allowed: false })),
    };
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['tenant_admin'] },
        { permissions: [...fakePermissions('tenant_admin'), ...grants(['view', 'receive'])] },
      ),
      routes: {
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: ordered,
          headers: { ETag: '"4"' },
        },
        'GET /api/v1/units': { body: { items: [], next_cursor: null, has_more: false } },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-receive'));
    const dialog = await screen.findByTestId('purchase-order-receive-dialog');
    const notes = within(dialog).getAllByTestId('purchase-order-receive-no-records');
    expect(notes).toHaveLength(1); // the product line makes assets: no note on it
    expect(notes[0]?.textContent).toContain('no asset records will be made');
  });

  it('the line dialog picks a catalogue product (option A) and warns until one is picked', async () => {
    const PRODUCT = 'a0000000-0000-7000-8000-0000000000f1';
    const products = {
      items: [
        { id: PRODUCT, name: 'Latitude 5450 laptop', hide_from_purchase_orders: false },
        {
          id: 'a0000000-0000-7000-8000-0000000000f2',
          name: 'Not for POs',
          hide_from_purchase_orders: true,
        },
      ],
      next_cursor: null,
      has_more: false,
      estimated_total: 2,
    };
    const fake = api(BUYER, order, { 'GET /api/v1/assets/products': { body: products } });
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-line-add'));
    const dialog = await screen.findByTestId('purchase-order-line-dialog');
    // An Asset line with no product: warned, never blocked.
    expect(within(dialog).getByTestId('purchase-order-line-no-product').textContent).toContain(
      'Pick a product to have assets made when received',
    );
    const select = within(dialog).getByTestId('purchase-order-line-product');
    const selector = select.closest('.ant-select')?.querySelector('.ant-select-selector');
    if (!selector) throw new Error('not an Ant Design Select');
    fireEvent.mouseDown(selector);
    const option = await waitFor(() => {
      const found = [...document.querySelectorAll('.ant-select-item-option-content')];
      expect(found.map((o) => o.textContent)).toEqual(['Latitude 5450 laptop']); // hidden one left out
      return found[0];
    });
    if (!option) throw new Error('no option');
    fireEvent.click(option);
    await waitFor(() => {
      expect(within(dialog).queryByTestId('purchase-order-line-no-product')).toBeNull();
    });
    // The product's name filled the empty item.
    expect(within(dialog).getByTestId<HTMLInputElement>('purchase-order-line-item').value).toBe(
      'Latitude 5450 laptop',
    );
    fireEvent.click(screen.getByTestId('purchase-order-line-save'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/procurement/purchase-orders/${ORDER}/lines`)).toHaveLength(
        1,
      );
    });
    expect(
      fake.find('POST', `/api/v1/procurement/purchase-orders/${ORDER}/lines`)[0]?.body,
    ).toMatchObject({
      kind: 'asset',
      item_text: 'Latitude 5450 laptop',
      product_id: PRODUCT,
    });
  });

  it('an order with no tax shows no tax line (Haider 12-27 (3))', async () => {
    api(BUYER, { ...approved, tax_rate: null, tax_amount: '0.00', total: order.subtotal });
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    const totals = await screen.findByTestId('purchase-order-totals');
    expect(totals.textContent).not.toContain('Sales tax');
    expect(totals.textContent).toContain('Total');
  });

  it('a delivery with a consumable needs its site before Receive (Haider 12-27 (2))', async () => {
    const CABLES = 'a0000000-0000-7000-8000-0000000000d9';
    const ordered = {
      ...order,
      status: 'ordered',
      lines: [
        {
          ...line,
          id: CABLES,
          kind: 'consumable',
          item_text: 'HDMI cable',
          product_id: CABLES,
          makes_records: true,
        },
      ],
      actions: order.actions.map((a) => ({ ...a, allowed: false })),
    };
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['tenant_admin'] },
        { permissions: [...fakePermissions('tenant_admin'), ...grants(['view', 'receive'])] },
      ),
      routes: {
        [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
          body: ordered,
          headers: { ETag: '"4"' },
        },
        'GET /api/v1/units': { body: { items: [], next_cursor: null, has_more: false } },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/orders/${ORDER}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('purchase-order-receive'));
    await screen.findByTestId('purchase-order-receive-dialog');
    expect(screen.getByText('Choose a site or stockroom')).toBeTruthy(); // the placeholder
    fireEvent.click(screen.getByTestId('purchase-order-receive-save'));
    expect(
      await screen.findByText(
        "Choose where the goods arrived: consumables are added to that site's stock.",
      ),
    ).toBeTruthy();
    expect(fake.find('POST', `/api/v1/procurement/purchase-orders/${ORDER}/receipts`)).toHaveLength(
      0,
    );
  });
});
