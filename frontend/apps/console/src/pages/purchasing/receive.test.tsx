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
import { consoleApi } from '../../test/api';

// Phone receiving (Annexure B item 22): the "To receive" list with search and a scanned PO
// number, one order's open lines with steppers and scanned serials, one Idempotency-Key per
// delivery (the same on a retry), errors where they belong, and what the delivery made.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ORDER = 'a0000000-0000-7000-8000-0000000001d1';
const OTHER = 'a0000000-0000-7000-8000-0000000001d9';
const VENDOR = 'a0000000-0000-7000-8000-0000000001d2';
const REQUESTER = 'a0000000-0000-7000-8000-0000000001d3';
const LAPTOPS = 'a0000000-0000-7000-8000-0000000001d4';
const OFFICE = 'a0000000-0000-7000-8000-0000000001d5';
const CABLES = 'a0000000-0000-7000-8000-0000000001d6';
const DONE_LINE = 'a0000000-0000-7000-8000-0000000001d7';
const SITE = 'a0000000-0000-7000-8000-0000000001d8';
const now = new Date().toISOString();

const line = (over: object) => ({
  position: 0,
  kind: 'asset',
  product_id: null,
  received_quantity: 0,
  ...over,
});

const order = {
  id: ORDER,
  display_id: 'PO-142',
  title: 'Laptops for the Lahore branch refresh',
  status: 'partly_received',
  vendor_id: VENDOR,
  contract_id: null,
  requester_id: REQUESTER,
  cost_centre: null,
  cost_centre_id: null,
  deliver_site_id: SITE,
  deliver_note: null,
  needed_by: '2027-01-06',
  currency: 'PKR',
  tax_rate: null,
  notes: null,
  status_changed_at: null,
  created_at: now,
  created_by: REQUESTER,
  updated_at: now,
  deleted_at: null,
  version: 4,
  lines: [
    line({
      id: LAPTOPS,
      item_text: 'Dell Latitude 5450 laptop',
      quantity: 20,
      received_quantity: 5,
    }),
    line({
      id: OFFICE,
      position: 1,
      kind: 'software',
      item_text: 'Microsoft 365 E3',
      product_id: 'a0000000-0000-7000-8000-0000000001e9',
      quantity: 50,
    }),
    line({ id: CABLES, position: 2, kind: 'consumable', item_text: 'HDMI cable', quantity: 1 }),
    line({
      id: DONE_LINE,
      position: 3,
      item_text: 'Docking station',
      quantity: 4,
      received_quantity: 4,
    }),
  ],
  line_count: 4,
  actions: [],
  names: { [VENDOR]: { label: 'Dell Technologies', restricted: false, gone: false } },
};

const other = {
  ...order,
  id: OTHER,
  display_id: 'PO-150',
  title: 'Toner for Karachi',
  needed_by: null,
  lines: [],
  line_count: null,
};

// The list answers as the server's does: no lines on a list item.
const listed = (o: typeof order) => ({ ...o, lines: [], line_count: null });

function grants(rights: string[]) {
  return rights.map((right) => ({
    key: `purchase_orders.${right}`,
    scope: 'all' as const,
    scopes: ['all' as const],
    conditional: false,
  }));
}

const keeper = (locale: 'en' | 'ar' = 'en') =>
  fakeSession(
    { roles: ['technician'], locale },
    { permissions: [...fakePermissions('technician'), ...grants(['view', 'receive'])] },
  );

const RECEIPTS = `/api/v1/procurement/purchase-orders/${ORDER}/receipts`;

function received(lines: object[]) {
  return {
    status: 201,
    body: {
      receipt: {
        id: 'a0000000-0000-7000-8000-0000000001f1',
        display_id: 'RCV-9',
        received_by: REQUESTER,
        received_at: now,
        note: null,
        site_id: SITE,
        lines: [],
      },
      order: { ...order, version: 5 },
      lines,
    },
  };
}

function api(post?: FakeRoute, me = keeper()) {
  const fake = consoleApi({
    me,
    routes: {
      'GET /api/v1/procurement/purchase-orders': {
        body: {
          items: [listed(order), other],
          next_cursor: null,
          has_more: false,
          estimated_total: 2,
        },
      },
      [`GET /api/v1/procurement/purchase-orders/${ORDER}`]: {
        body: order,
        headers: { ETag: '"4"' },
      },
      'GET /api/v1/organization/sites': { body: [{ id: SITE, name: 'Lahore store' }] },
      ...(post === undefined ? {} : { [`POST ${RECEIPTS}`]: post }),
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

/** A handheld scanner: the code typed in a burst, then Enter (pressed and released). */
function scan(field: HTMLElement, code: string) {
  fireEvent.change(field, { target: { value: code } });
  fireEvent.keyDown(field, { key: 'Enter', code: 'Enter', keyCode: 13 });
  fireEvent.keyUp(field, { key: 'Enter', code: 'Enter', keyCode: 13 });
}

async function openOrder() {
  window.history.pushState({}, '', `/purchasing/receive/${ORDER}`);
  render(<Shown />);
  await screen.findByTestId('receive-order');
  return screen.getAllByTestId('receive-line');
}

function card(cards: HTMLElement[], index: number): HTMLElement {
  const found = cards[index];
  if (found === undefined) throw new Error(`no card ${String(index)}`);
  return found;
}

describe('phone receiving: the list', () => {
  it('lists the orders to receive as cards; the search matches number and title', async () => {
    const fake = api();
    window.history.pushState({}, '', '/purchasing/receive');
    render(<Shown />);
    const cards = await screen.findAllByTestId('receive-order-card');
    expect(cards.map((c) => within(c).getByTestId('receive-order-number').textContent)).toEqual([
      'PO-142',
      'PO-150',
    ]);
    expect(cards[0]?.textContent).toContain('Dell Technologies');
    expect(cards[0]?.textContent).not.toContain(VENDOR); // names, never IDs (rule d)
    const asked = fake.find('GET', '/api/v1/procurement/purchase-orders')[0];
    expect(asked?.url.searchParams.get('view')).toBe('to_receive');

    fireEvent.change(screen.getByTestId('receive-search'), { target: { value: 'karachi' } });
    expect(screen.getAllByTestId('receive-order-number').map((n) => n.textContent)).toEqual([
      'PO-150',
    ]);
    fireEvent.change(screen.getByTestId('receive-search'), { target: { value: 'po-142' } });
    expect(screen.getAllByTestId('receive-order-number').map((n) => n.textContent)).toEqual([
      'PO-142',
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    expect(within(nav).getByText('Receive goods')).toBeDefined();
  });

  it('a scanned PO number opens that order; an unknown one says so', async () => {
    api();
    window.history.pushState({}, '', '/purchasing/receive');
    render(<Shown />);
    await screen.findAllByTestId('receive-order-card');
    const field = screen.getByRole('textbox', { name: 'Purchase order number' });
    scan(field, 'PO-999');
    expect((await screen.findByTestId('receive-scan-missing')).textContent).toContain('PO-999');
    scan(field, 'po-142');
    await screen.findByTestId('receive-order');
    expect(window.location.pathname).toBe(`/purchasing/receive/${ORDER}`);
  });
});

describe('phone receiving: one order', () => {
  it('one card per open line; quantities stay between 1 and what is open', async () => {
    const fake = api(received([]));
    const cards = await openOrder();
    expect(cards).toHaveLength(3); // the docking stations all came already
    const laptops = card(cards, 0);
    expect(laptops.textContent).toContain('15 of 20 still to come');
    const value = within(laptops).getByTestId<HTMLInputElement>('receive-quantity-value');
    expect(value.value).toBe('15'); // everything still open, by default
    expect(within(laptops).getByTestId('receive-quantity-plus')).toHaveProperty('disabled', true);
    fireEvent.click(within(laptops).getByTestId('receive-quantity-minus'));
    expect(value.value).toBe('14');
    const cables = card(cards, 2);
    expect(within(cables).getByTestId('receive-quantity-minus')).toHaveProperty('disabled', true);
    expect(within(cables).getByTestId('receive-quantity-plus')).toHaveProperty('disabled', true);
    // Microsoft 365 isn't in this delivery.
    fireEvent.click(within(card(cards, 1)).getByTestId('receive-line-included'));
    const submit = screen.getByTestId('receive-submit');
    expect(submit.textContent).toBe('Receive 15 items');
    fireEvent.click(submit);
    await screen.findByTestId('receive-result');
    expect(fake.find('POST', RECEIPTS)[0]?.body).toEqual({
      lines: [
        { line_id: LAPTOPS, quantity: 14, serials: [] }, // serials are optional
        { line_id: CABLES, quantity: 1, serials: [] },
      ],
      site_id: SITE, // the order's delivery site by default
      note: null,
    });
  });

  it('scanned serials fill the next empty slot, never a repeat, never more than the units', async () => {
    const fake = api(received([]));
    const cards = await openOrder();
    const laptops = card(cards, 0);
    for (let i = 0; i < 13; i += 1) {
      fireEvent.click(within(laptops).getByTestId('receive-quantity-minus'));
    }
    const field = within(laptops).getByRole('textbox', { name: 'Scan the next serial number' });
    scan(field, 'SN-1');
    scan(field, 'SN-2');
    const slots = () =>
      within(laptops)
        .getAllByTestId<HTMLInputElement>('receive-serial-slot')
        .map((s) => s.value);
    expect(slots()).toEqual(['SN-1', 'SN-2']);
    scan(field, 'sn-1');
    expect(within(laptops).getByTestId('receive-serial-note').textContent).toBe(
      'sn-1 is already on this line.',
    );
    scan(field, 'SN-3');
    expect(within(laptops).getByTestId('receive-serial-note').textContent).toContain(
      'Every unit has a serial number',
    );
    fireEvent.change(within(laptops).getByRole('textbox', { name: 'Serial number 1' }), {
      target: { value: '' },
    });
    scan(field, 'SN-3'); // the emptied first slot takes it
    expect(slots()).toEqual(['SN-3', 'SN-2']);
    expect(within(laptops).getByTestId('receive-serials-count').textContent).toBe(
      'Serial numbers: 2 of 2 (optional)',
    );
    fireEvent.click(screen.getByTestId('receive-submit'));
    await screen.findByTestId('receive-result');
    const body = fake.find('POST', RECEIPTS)[0]?.body as { lines: object[] };
    expect(body.lines[0]).toEqual({ line_id: LAPTOPS, quantity: 2, serials: ['SN-3', 'SN-2'] });
  });

  it('one Idempotency-Key per delivery: a retry after a dropped connection sends the same', async () => {
    let calls = 0;
    const fake = api(() => {
      calls += 1;
      return calls === 1
        ? 'network-error'
        : received([
            {
              line_id: LAPTOPS,
              kind: 'asset',
              quantity: 15,
              made: 'assets',
              licences: [],
              assets: [
                { id: 'a0000000-0000-7000-8000-0000000001f2', tag: 'AST-0042', serial: null },
              ],
              stock: [],
            },
          ]);
    });
    await openOrder();
    fireEvent.click(screen.getByTestId('receive-submit'));
    expect((await screen.findByTestId('receive-notice')).textContent).toContain(
      'the connection dropped',
    );
    expect(screen.getAllByTestId('receive-line')).toHaveLength(3); // the form is kept
    fireEvent.click(screen.getByTestId('receive-submit'));
    const result = await screen.findByTestId('receive-result');
    const keys = fake.find('POST', RECEIPTS).map((c) => c.headers.get('Idempotency-Key'));
    expect(keys).toHaveLength(2);
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[1]).toBe(keys[0]);
    expect(within(result).getByTestId('receive-result-title').textContent).toBe(
      'Received as RCV-9',
    );
    expect(within(result).getByTestId('purchase-order-receive-made').textContent).toBe(
      'Assets made',
    );
    expect(within(result).getByTestId('purchase-order-receive-asset').textContent).toBe('AST-0042');
    fireEvent.click(screen.getByTestId('receive-another'));
    await screen.findAllByTestId('receive-order-card');
    expect(window.location.pathname).toBe('/purchasing/receive');
  });

  it('a 422 on lines.N shows on the N-th line sent; nowhere else', async () => {
    api({
      status: 422,
      body: problem(422, 'validation_error', {
        errors: [
          {
            code: 'receive_more_than_open',
            field: 'body.lines.1.quantity',
            message_key: 'errors.field.receive_more_than_open',
            params: { open: 3 },
          },
        ],
      }),
    });
    const cards = await openOrder();
    fireEvent.click(screen.getByTestId('receive-submit'));
    const error = await within(card(cards, 1)).findByTestId('receive-line-error');
    expect(error.textContent).toBe('Only 3 still to come on this line.');
    expect(within(card(cards, 0)).queryByTestId('receive-line-error')).toBeNull();
    expect(within(card(cards, 2)).queryByTestId('receive-line-error')).toBeNull();
  });

  it('the approver may not receive: a page notice in words, never the code', async () => {
    api({ status: 403, body: problem(403, 'receive_by_approver') });
    await openOrder();
    fireEvent.click(screen.getByTestId('receive-submit'));
    const notice = await screen.findByTestId('receive-notice');
    expect(notice.textContent).toContain(
      'You approved this purchase order, so someone else must receive it.',
    );
    expect(notice.textContent).not.toContain('receive_by_approver');
  });

  it('no longer receivable: refetches the order and says so', async () => {
    const fake = api({ status: 409, body: problem(409, 'purchase_order_not_receivable') });
    await openOrder();
    const reads = fake.find('GET', `/api/v1/procurement/purchase-orders/${ORDER}`).length;
    fireEvent.click(screen.getByTestId('receive-submit'));
    expect((await screen.findByTestId('receive-notice')).textContent).toContain(
      'check what is still to come',
    );
    await waitFor(() => {
      expect(fake.find('GET', `/api/v1/procurement/purchase-orders/${ORDER}`).length).toBe(
        reads + 1,
      );
    });
  });

  it('reads right to left in Arabic', async () => {
    api(undefined, keeper('ar'));
    window.history.pushState({}, '', `/purchasing/receive/${ORDER}`);
    render(<Shown />);
    await screen.findByTestId('receive-order');
    await waitFor(() => {
      expect(document.documentElement.dir).toBe('rtl');
    });
    expect(screen.getByTestId('receive-submit').textContent).toBe('استلام 66 عنصرًا');
  });
});
