import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// WP-065 B6 (REQ-CON-018, REQ-CON-009): a contract's line items on its Details tab, each
// entitlement's use fed from linked work, costs only with contracts.view_costs (D-164).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const CONTRACT = 'a0000000-0000-7000-8000-0000000000c1';
const VENDOR = 'a0000000-0000-7000-8000-0000000000c2';
const OWNER = 'a0000000-0000-7000-8000-0000000000c3';
const WARRANTY = 'a0000000-0000-7000-8000-0000000000c4';
const now = new Date().toISOString();

const contract = {
  id: CONTRACT,
  display_id: 'CON-7',
  name: 'Laptop warranty',
  type_id: WARRANTY,
  vendor_id: VENDOR,
  owner_id: OWNER,
  parent_id: null,
  status: 'draft',
  term: 'fixed',
  starts_on: '2027-01-01',
  ends_on: '2027-12-31',
  cost: '1200.50',
  currency: 'USD',
  site_ids: [],
  support_details: 'Call 0800 111',
  comments: null,
  reminder_days: [90, 60, 30, 7],
  reminder_days_default: true,
  notify_ids: [],
  auto_renew: false,
  renew_months: null,
  renewed_from_id: null,
  reminders: {},
  status_changed_at: null,
  created_at: now,
  updated_at: now,
  deleted_at: null,
  version: 3,
  actions: [
    { action: 'activate', allowed: true, reason: null },
    { action: 'cancel', allowed: true, reason: null },
  ],
  names: {
    [VENDOR]: { label: 'Acme Supplies', restricted: false, gone: false },
    [OWNER]: { label: 'Sana Malik', restricted: false, gone: false },
  },
};

const LINE = 'a0000000-0000-7000-8000-0000000000d1';
const INCIDENT = 'a0000000-0000-7000-8000-0000000000d2';

const callOuts = {
  id: LINE,
  position: 0,
  description: 'On-site call-outs',
  quantity: 1,
  unit_cost: '6000.00',
  line_total: '6000.00',
  period: 'per_year',
  entitlement_unit: 'call_outs',
  entitlement: '12.00',
  alert_percent: 80,
  usage: {
    period_start: '2027-01-01',
    period_end: '2028-01-01',
    entitled: '12.00',
    used: '3',
    remaining: '9',
    over: '0',
    percent: 25,
  },
  work: [
    {
      use_id: 'a0000000-0000-7000-8000-0000000000d3',
      work_item_id: INCIDENT,
      linked_at: now,
      restricted: false,
      display_id: 'INC-41',
      subject: 'Printer jam on floor 3',
    },
    {
      use_id: 'a0000000-0000-7000-8000-0000000000d4',
      work_item_id: 'a0000000-0000-7000-8000-0000000000d5',
      linked_at: now,
      restricted: true,
      display_id: null,
      subject: null,
    },
  ],
};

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

function routes(lines: () => object) {
  return {
    'GET /api/v1/procurement/contract-types': { body: [] },
    [`GET /api/v1/procurement/contracts/${CONTRACT}`]: {
      body: contract,
      headers: { ETag: '"3"' },
    },
    [`GET /api/v1/procurement/contracts/${CONTRACT}/lines`]: () => ({ body: lines() }),
  };
}

describe('a contract’s line items (B6)', () => {
  it('shows a call-out line’s use from linked work, names only what the reader may open, and hides costs', async () => {
    const fake = consoleApi({
      me: fakeSession({ roles: ['technician'] }, { permissions: [grant('contracts.view')] }),
      routes: routes(() => ({
        lines: [{ ...callOuts, unit_cost: null, line_total: null }],
        lines_total: null,
        currency: 'USD',
      })),
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/contracts/${CONTRACT}`);
    render(<Shown />);
    const line = await screen.findByTestId('contract-line');
    expect(within(line).getByTestId('contract-line-used').textContent).toBe(
      '3 of 12 used · 9 left',
    );
    // QA-BID-003: the API's end is exclusive (2028-01-01), so the year shown ends on 31 Dec.
    expect(line.textContent).toContain('to 31 Dec 2027');
    expect(line.textContent).not.toContain('1 Jan 2028');
    const [named, restricted] = within(line).getAllByTestId('contract-line-work-item');
    if (named === undefined || restricted === undefined) throw new Error('two linked items');
    expect(within(named).getByRole('link').getAttribute('href')).toBe(`/incidents/${INCIDENT}`);
    expect(restricted.textContent).toContain("A record you can't open");
    expect(within(line).queryByTestId('contract-line-total')).toBeNull();
    expect(screen.queryByTestId('contract-lines-total')).toBeNull();
    expect(screen.queryByTestId('contract-line-add')).toBeNull(); // no contracts.edit
  });

  it('lets an editor with the cost right add a line under the contract’s version', async () => {
    let shown: object = { lines: [], lines_total: '0.00', currency: 'USD' };
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['technician'] },
        {
          permissions: [
            grant('contracts.view'),
            grant('contracts.edit'),
            grant('contracts.view_costs'),
          ],
        },
      ),
      routes: {
        ...routes(() => shown),
        [`POST /api/v1/procurement/contracts/${CONTRACT}/lines`]: () => {
          shown = { lines: [callOuts], lines_total: '6000.00', currency: 'USD' };
          return { body: shown, headers: { ETag: '"4"' } };
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', `/assets/contracts/${CONTRACT}`);
    render(<Shown />);
    fireEvent.click(await screen.findByTestId('contract-line-add'));
    const dialog = await screen.findByTestId('contract-line-dialog');
    fireEvent.change(within(dialog).getByTestId('contract-line-description'), {
      target: { value: 'On-site call-outs' },
    });
    fireEvent.click(screen.getByTestId('contract-line-save'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/procurement/contracts/${CONTRACT}/lines`)).toHaveLength(1);
    });
    const [sent] = fake.find('POST', `/api/v1/procurement/contracts/${CONTRACT}/lines`);
    expect(sent?.headers.get('If-Match')).toBe('"3"');
    expect(sent?.body).toMatchObject({
      description: 'On-site call-outs',
      entitlement_unit: 'none',
    });
    expect((await screen.findByTestId('contract-lines-total')).textContent).toContain('6,000');
  });
});
