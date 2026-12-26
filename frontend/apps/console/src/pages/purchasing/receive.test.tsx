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

const line = <T extends { id: string; item_text: string; quantity: number }>(over: T) => ({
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

// The receive-only reads (WP-065 B3-3) answer as the server's do: no money, the vendor's name,
// each line's open quantity, and on the list the open counts only.
const listed = {
  id: ORDER,
  display_id: 'PO-142',
  title: order.title,
  status: 'partly_received',
  version: 4,
  vendor_name: 'Dell Technologies',
  deliver_site_id: SITE,
  deliver_site_name: 'Lahore store',
  needed_by: '2027-01-06',
  open_lines: 3,
  open_units: 66,
};
const receivable = {
  ...listed,
  lines: order.lines.map((l) => ({
    id: l.id,
    kind: l.kind,
    item_text: l.item_text,
    quantity: l.quantity,
    received_quantity: l.received_quantity,
    open: Math.max(l.quantity - l.received_quantity, 0),
    // As the server decides (VMQA-62): a line naming a catalogue product makes records.
    makes_records: Boolean(l.product_id), // no service line here
  })),
};
const other = {
  ...listed,
  id: OTHER,
  display_id: 'PO-150',
  title: 'Toner for Karachi',
  status: 'ordered',
  vendor_name: 'Toner House',
  needed_by: null,
  open_lines: 1,
  open_units: 2,
};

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
    // purchase_orders.receive alone: a store-keeper who may not view purchase orders (B3-3).
    { permissions: [...fakePermissions('technician'), ...grants(['receive'])] },
  );

const RECEIPTS = `/api/v1/procurement/purchase-orders/${ORDER}/receipts`;
const LIST = '/api/v1/procurement/receivable-orders';
const DETAIL = `${LIST}/${ORDER}`;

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

function api(post?: FakeRoute, me = keeper(), detail: FakeRoute = { body: receivable }) {
  const fake = consoleApi({
    me,
    routes: {
      // The server matches `q` on the number or the title.
      [`GET ${LIST}`]: (call) => {
        const q = (call.url.searchParams.get('q') ?? '').toLocaleLowerCase();
        const items = [listed, other].filter(
          (o) =>
            q === '' ||
            o.display_id.toLocaleLowerCase().includes(q) ||
            o.title.toLocaleLowerCase().includes(q),
        );
        return { body: { items, next_cursor: null } };
      },
      [`GET ${DETAIL}`]: detail,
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
    expect(cards[0]?.textContent).toContain('3 lines to receive');
    // VMQA-67: the purchase order page's look: status, where it goes, units; never an amount.
    const first = card(cards, 0);
    expect(within(first).getByTestId('receive-order-status').textContent).toBe('Partly received');
    expect(within(first).getByTestId('receive-order-deliver-to').textContent).toBe(
      'Deliver to Lahore store',
    );
    expect(within(first).getByTestId('receive-order-open-units').textContent).toBe(
      '66 units to receive',
    );
    expect(within(card(cards, 1)).getByTestId('receive-order-status').textContent).toBe('Ordered');
    expect(within(card(cards, 1)).queryByTestId('receive-order-needed-by')).toBeNull();
    expect(first.textContent).not.toMatch(/PKR|USD|\$/);
    // One field finds and scans: no second search box.
    expect(screen.getAllByRole('textbox')).toHaveLength(1);
    // Never the purchase order endpoints: the keeper may not view purchase orders.
    expect(fake.find('GET', '/api/v1/procurement/purchase-orders')).toHaveLength(0);

    fireEvent.change(screen.getByTestId('receive-scan-order'), { target: { value: 'karachi' } });
    await waitFor(() => {
      expect(screen.getAllByTestId('receive-order-number').map((n) => n.textContent)).toEqual([
        'PO-150',
      ]);
    });
    expect(fake.find('GET', LIST).at(-1)?.url.searchParams.get('q')).toBe('karachi');
    // A long paste is cut to the endpoint's 200 characters, never a 422.
    fireEvent.change(screen.getByTestId('receive-scan-order'), {
      target: { value: 'x'.repeat(250) },
    });
    await waitFor(() => {
      expect(fake.find('GET', LIST).at(-1)?.url.searchParams.get('q')).toHaveLength(200);
    });
    fireEvent.change(screen.getByTestId('receive-scan-order'), { target: { value: 'po-142' } });
    await waitFor(() => {
      expect(screen.getAllByTestId('receive-order-number').map((n) => n.textContent)).toEqual([
        'PO-142',
      ]);
    });
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    expect(within(nav).getByText('Receive goods')).toBeDefined();
  });

  it('a scanner typing fast asks the server once, after the keys pause; Enter never waits', async () => {
    const fake = api();
    window.history.pushState({}, '', '/purchasing/receive');
    render(<Shown />);
    await screen.findAllByTestId('receive-order-card');
    const field = screen.getByTestId('receive-scan-order');
    const asked = () => fake.find('GET', LIST).map((r) => r.url.searchParams.get('q') ?? '');
    // A wedge scanner's burst: one change per character, well inside the pause.
    for (const typed of ['k', 'ka', 'kar', 'kara', 'karac', 'karach', 'karachi']) {
      fireEvent.change(field, { target: { value: typed } });
    }
    await waitFor(() => {
      expect(asked()).toContain('karachi');
    });
    expect(asked().filter((q) => q !== '' && q !== 'karachi')).toEqual([]); // no per-key reads
    // A scan right after typing acts at once: the order opens, no pause, no stale filter.
    fireEvent.change(field, { target: { value: 'po-14' } });
    scan(field, 'po-142');
    await screen.findByTestId('receive-order');
    expect(asked()).not.toContain('po-14');
  });

  it('a scanned PO number opens that order; an unknown one says so', async () => {
    api();
    window.history.pushState({}, '', '/purchasing/receive');
    render(<Shown />);
    await screen.findAllByTestId('receive-order-card');
    const field = screen.getByRole('textbox', { name: 'Scan or type an order number or title' });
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
    // VMQA-62: free-text laptops and cables say up front that nothing is made; the licence
    // line (a title) doesn't.
    expect(within(laptops).getByTestId('purchase-order-receive-no-records').textContent).toContain(
      'no asset records will be made',
    );
    expect(within(card(cards, 1)).queryByTestId('purchase-order-receive-no-records')).toBeNull();
    expect(
      within(card(cards, 2)).getByTestId('purchase-order-receive-no-records').textContent,
    ).toContain('nothing will be added to stock');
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
    const reads = fake.find('GET', DETAIL).length;
    fireEvent.click(screen.getByTestId('receive-submit'));
    expect((await screen.findByTestId('receive-notice')).textContent).toContain(
      'check what is still to come',
    );
    await waitFor(() => {
      expect(fake.find('GET', DETAIL).length).toBe(reads + 1);
    });
  });

  it('no longer receivable on the refetch: nothing left to receive, never "not found"', async () => {
    let reads = 0;
    api({ status: 409, body: problem(409, 'purchase_order_not_receivable') }, keeper(), () => {
      reads += 1;
      return reads === 1
        ? { body: receivable }
        : { status: 404, body: problem(404, 'purchase_order_not_found') };
    });
    await openOrder();
    fireEvent.click(screen.getByTestId('receive-submit'));
    await screen.findByTestId('receive-nothing-open');
    expect(screen.queryAllByTestId('receive-line')).toHaveLength(0);
    expect(screen.queryByTestId('receive-order-missing')).toBeNull();
  });

  it('the delivery that fills the order keeps its result on screen', async () => {
    let reads = 0;
    api(received([]), keeper(), () => {
      reads += 1;
      return reads === 1
        ? { body: receivable }
        : { status: 404, body: problem(404, 'purchase_order_not_found') };
    });
    await openOrder();
    fireEvent.click(screen.getByTestId('receive-submit'));
    await screen.findByTestId('receive-result');
    await waitFor(() => {
      expect(reads).toBe(2); // the receipt refetched the receive-only read, now 404
    });
    expect(screen.getByTestId('receive-result')).toBeDefined();
    expect(screen.queryByTestId('receive-order-missing')).toBeNull();
  });

  it('a refusal on the refetch (the receive right was taken away) replaces the form', async () => {
    let reads = 0;
    api({ status: 409, body: problem(409, 'purchase_order_not_receivable') }, keeper(), () => {
      reads += 1;
      return reads === 1
        ? { body: receivable }
        : { status: 403, body: problem(403, 'permission_denied') };
    });
    await openOrder();
    fireEvent.click(screen.getByTestId('receive-submit'));
    await screen.findByTestId('receive-order-missing');
    expect(screen.queryAllByTestId('receive-line')).toHaveLength(0);
    expect(screen.queryByTestId('receive-nothing-open')).toBeNull();
  });

  it('an order that was never receivable says so', async () => {
    api(undefined, keeper(), { status: 404, body: problem(404, 'purchase_order_not_found') });
    window.history.pushState({}, '', `/purchasing/receive/${ORDER}`);
    render(<Shown />);
    await screen.findByTestId('receive-order-missing');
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

describe('the receiving sheet (item 22, 4b)', () => {
  const QR = 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciLz4=';
  const BAR = 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIC8+';

  it('prints the number as a QR code and a barcode, with the open lines and no money', async () => {
    const withCodes = consoleApi({
      me: keeper(),
      routes: {
        [`GET ${DETAIL}`]: { body: receivable },
        [`GET ${DETAIL}/codes`]: { body: { number: 'PO-142', qr: QR, code128: BAR } },
      },
    });
    restore = withCodes.restore;
    window.history.pushState({}, '', `/purchasing/receive/${ORDER}/sheet`);
    render(<Shown />);
    const sheet = await screen.findByTestId('receiving-sheet');
    // Images, never markup (lane B's condition): the SVG is an <img> source.
    expect(within(sheet).getByTestId('receiving-sheet-qr').getAttribute('src')).toBe(QR);
    expect(within(sheet).getByTestId('receiving-sheet-barcode').getAttribute('src')).toBe(BAR);
    expect(sheet.querySelector('svg[xmlns]')).toBeNull();
    expect(within(sheet).getByTestId('receiving-sheet-number').textContent).toBe('PO-142');
    expect(sheet.textContent).toContain('Dell Technologies');
    expect(sheet.textContent).toContain('Lahore store');
    // Open lines only, with what is still to come.
    const rows = within(within(sheet).getByTestId('receiving-sheet-lines')).getAllByRole('row');
    const open = receivable.lines.filter((l) => l.open > 0);
    expect(rows).toHaveLength(open.length + 1); // + the header row
    // Print never shows more than the screen: no price or cost in the receive-only read.
    expect(sheet.textContent).not.toMatch(/350000|unit cost|total/i);
  });

  it('is not offered without the receive right', async () => {
    const fake = consoleApi({
      me: fakeSession({ roles: ['technician'] }, { permissions: fakePermissions('technician') }),
      routes: {},
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/purchasing/receive/${ORDER}/sheet`);
    render(<Shown />);
    expect(await screen.findByText(/permission/i, { exact: false })).toBeDefined();
    expect(fake.find('GET', `${DETAIL}/codes`)).toHaveLength(0);
  });
});
