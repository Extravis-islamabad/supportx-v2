import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { fakePermissions, fakeSession, type RecordedCall } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { formatPercent, scorecardTone } from './scorecardLook';

// WP-065 B8 (D-229): the vendor scorecards list and a vendor's Scorecard tab. Each measure in
// its tone, "No data" in words when nothing was counted, spend only for the cost right (D-164),
// the period switch asking the server again, and the tab following a recompute live.

// jsdom has no canvas: the trend gets a stand-in chart (its options are tested in charts).
vi.mock('../../../../../packages/charts/node_modules/echarts/core', async (original) => ({
  ...(await original<Record<string, unknown>>()),
  init: () => ({
    on: () => undefined,
    setOption: () => undefined,
    resize: () => undefined,
    dispose: () => undefined,
  }),
}));

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const DELL = 'a0000000-0000-7000-8000-0000000000e1';
const HP = 'a0000000-0000-7000-8000-0000000000e2';
const computed = '2026-12-28T01:05:00Z';

function card(period: string, overrides: object = {}) {
  return {
    vendor_id: DELL,
    period,
    computed_at: computed,
    on_time_pct: 94.5,
    on_time_tone: 'amber',
    lines_received: 20,
    on_time_count: 19,
    orders_received: 6,
    sla_pct: 97,
    sla_tone: 'green',
    incidents_total: 7,
    incidents_resolved: 6,
    incidents_with_sla: 6,
    incidents_within_sla: 6,
    spend: '115600000.00',
    currency: 'PKR',
    spend_excluded: 2,
    spend_hidden: false,
    trend: [
      { month: '2026-11', on_time_pct: 100, spend: '600000.00', incidents: 3 },
      { month: '2026-12', on_time_pct: 90, spend: '1000000.00', incidents: 4 },
    ],
    ...overrides,
  };
}

const HIDDEN = { spend: null, currency: null, spend_excluded: null, spend_hidden: true };
const NO_DATA = {
  vendor_id: HP,
  on_time_pct: null,
  on_time_tone: null,
  lines_received: 0,
  on_time_count: 0,
  sla_pct: null,
  sla_tone: null,
  incidents_total: 0,
  incidents_resolved: 0,
  incidents_with_sla: 0,
  incidents_within_sla: 0,
  trend: [],
};

function page(period: string, hidden: boolean) {
  const extra = hidden ? HIDDEN : {};
  return {
    items: [
      {
        vendor_id: DELL,
        vendor_name: 'Dell Technologies',
        is_active: true,
        scorecard: card(period, extra),
      },
      {
        vendor_id: HP,
        vendor_name: 'HP Inc.',
        is_active: true,
        scorecard: card(period, { ...NO_DATA, ...extra }),
      },
    ],
    next_cursor: null,
    has_more: false,
    estimated_total: 2,
  };
}

function grants(keys: string[]) {
  return keys.map((key) => ({
    key,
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
      ...grants(['purchase_orders.view', 'purchase_orders.view_costs', 'vendors.manage']),
    ],
  },
);
// A technician: vendors.view by default, no cost right, cannot recompute.
const TECH = fakeSession({ roles: ['technician'] }, { permissions: fakePermissions('technician') });

const vendor = {
  id: DELL,
  name: 'Dell Technologies',
  currency: 'PKR',
  description: null,
  contact_person: null,
  address: null,
  email: null,
  phone: null,
  fax: null,
  website: null,
  is_active: true,
  updated_at: computed,
  version: 2,
};

function api(me = BUYER, hidden = false, scorecard: () => object = () => ({})) {
  const fake = consoleApi({
    me,
    routes: {
      'GET /api/v1/procurement/vendor-scorecards': (call: RecordedCall) => {
        const period = call.url.searchParams.get('period') ?? 'this_year';
        return { body: page(period, hidden) };
      },
      [`GET /api/v1/procurement/vendors/${DELL}`]: { body: vendor, headers: { ETag: '"2"' } },
      [`GET /api/v1/procurement/vendors/${DELL}/scorecard`]: () => ({ body: scorecard() }),
      [`POST /api/v1/procurement/vendors/${DELL}/scorecard/refresh`]: () => ({ body: scorecard() }),
    },
  });
  restore = fake.restore;
  return fake;
}

const plain = (text: string | null | undefined) => (text ?? '').replace(/\u00a0/g, ' ');

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

describe('vendor scorecards (WP-065 B8)', () => {
  it("tones follow the server, percentages read in the reader's locale", () => {
    expect(scorecardTone('green')).toBe('success');
    expect(scorecardTone('amber')).toBe('warning');
    expect(scorecardTone('red')).toBe('error');
    expect(scorecardTone(null)).toBe('default');
    expect(formatPercent('en', 94.5)).toBe('94.5%');
    expect(formatPercent('en', 100)).toBe('100%');
    expect(formatPercent('en', null)).toBeNull();
  });

  it('the list: each measure in its tone, No data in words, spend in the base currency', async () => {
    setDefaultClientFactory(inertClientFactory);
    api();
    window.history.pushState({}, '', '/purchasing/scorecards');
    render(<Shown />);
    const table = await screen.findByTestId('vendor-scorecards-table');
    await within(table).findByText('Dell Technologies');
    const [dellOnTime, hpOnTime] = within(table).getAllByTestId('vendor-scorecards-on-time');
    // The tone in words, never by colour alone (WCAG 1.4.1; lane C's #1135 review).
    expect(dellOnTime?.textContent).toBe('94.5% · Watch');
    expect(dellOnTime?.getAttribute('data-tone')).toBe('warning');
    expect(hpOnTime?.textContent).toBe('No data');
    const [dellSla, hpSla] = within(table).getAllByTestId('vendor-scorecards-sla');
    expect(dellSla?.getAttribute('data-tone')).toBe('success');
    expect(dellSla?.textContent).toContain('On target');
    expect(hpSla?.textContent).toBe('No data');
    expect(
      plain(within(table).getAllByTestId('vendor-scorecards-spend-excluded')[0]?.textContent),
    ).toBe('2 invoices in other currencies not included'); // D-253: never a silent zero
    expect(
      plain(within(table).getAllByTestId('vendor-scorecards-spend')[0]?.textContent),
    ).toContain('PKR 115,600,000');
    // D-229: a measure opens the vendor's scorecard.
    const link = dellOnTime?.closest('a');
    expect(link?.getAttribute('href')).toBe(`/assets/vendors/${DELL}?tab=scorecard`);
    expect(table.textContent).not.toContain('amber'); // codes never shown (rule d)
    expect(table.textContent).not.toContain(DELL);
  });

  it('the period switch asks the server for that period', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', '/purchasing/scorecards');
    render(<Shown />);
    await screen.findByTestId('vendor-scorecards-table');
    fireEvent.click(within(screen.getByTestId('vendor-scorecards-period')).getByText('Last year'));
    await waitFor(() => {
      const asked = fake
        .find('GET', '/api/v1/procurement/vendor-scorecards')
        .map((call) => call.url.searchParams.get('period'));
      expect(asked).toContain('last_year');
    });
  });

  it('without the cost right: spend is not shown and cannot be sorted', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(TECH, true);
    window.history.pushState({}, '', '/purchasing/scorecards');
    render(<Shown />);
    const table = await screen.findByTestId('vendor-scorecards-table');
    await within(table).findByText('Dell Technologies');
    const spend = within(table).getAllByTestId('vendor-scorecards-spend')[0];
    expect(spend?.textContent).toBe('Not shown');
    expect(within(table).queryByTestId('vendor-scorecards-spend-excluded')).toBeNull();
    expect(table.textContent).not.toContain('PKR');
    const header = within(table).getByText('Spend').closest('th');
    expect(header?.getAttribute('aria-sort')).toBeNull();
    expect(header?.className).not.toContain('ant-table-column-has-sorters');
  });

  it('the vendor tab: the measures, when calculated, and a recompute followed live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    let sla = 97;
    api(BUYER, false, () => ({
      vendor_id: DELL,
      periods: [
        card('last_90_days'),
        card('this_year', { sla_pct: sla, sla_tone: sla >= 95 ? 'green' : 'red' }),
        card('last_year'),
      ],
      may_refresh: true,
    }));
    window.history.pushState({}, '', `/assets/vendors/${DELL}?tab=scorecard`);
    render(<Shown />);
    const tab = await screen.findByTestId('vendor-scorecard');
    const onTime = await within(tab).findByTestId('vendor-scorecard-on-time');
    expect(onTime.textContent).toContain('94.5%');
    expect(onTime.textContent).toContain('19 of 20 lines on time');
    expect(within(tab).getByTestId('vendor-scorecard-sla').textContent).toContain('97%');
    expect(plain(within(tab).getByTestId('vendor-scorecard-spend').textContent)).toContain(
      'PKR 115,600,000',
    );
    expect(within(tab).getByTestId('vendor-scorecard-spend').textContent).toContain(
      '2 invoices in other currencies not included',
    );
    // D-229: each measure one click from its records: on-time and spend open the vendor's orders
    // (the list filtered to it); incidents the vendor's page until the incident list filters.
    for (const id of ['vendor-scorecard-on-time-records', 'vendor-scorecard-spend-records']) {
      expect(within(tab).getByTestId(id).getAttribute('href')).toBe(`/purchasing?vendor=${DELL}`);
    }
    expect(within(tab).getByTestId('vendor-scorecard-incidents-records').getAttribute('href')).toBe(
      `/assets/vendors/${DELL}`,
    );
    expect(within(tab).getByTestId('vendor-scorecard-computed').textContent).toMatch(
      /^Calculated /,
    );
    expect(within(tab).getByTestId('vendor-scorecard-refresh')).toBeDefined();
    expect(within(tab).getByTestId('vendor-scorecard-trend')).toBeDefined();
    await waitFor(() => {
      expect(realtime.channels()).toContain(
        `t:${fakeSession().tenant.id}:vendor_scorecard:${DELL}`,
      );
    });
    sla = 80;
    act(() => {
      realtime.publish(`:vendor_scorecard:${DELL}`, {
        type: 'procurement.vendor_scorecard.computed',
        ids: [DELL],
      });
    });
    await waitFor(() => {
      expect(within(tab).getByTestId('vendor-scorecard-sla').textContent).toContain('80%');
    });
  });

  it('B8 (9014): response and resolution within target, by contract or SLA policy, or no tickets', async () => {
    setDefaultClientFactory(inertClientFactory);
    const zero = { contract: 0, policy: 0 };
    const targets = {
      response: { pct: null, tone: null, met: zero, missed: zero, open: zero, left_out: 4 },
      resolution: {
        pct: 75,
        tone: 'amber',
        met: { contract: 2, policy: 1 },
        missed: { contract: 1, policy: 0 },
        open: { contract: 1, policy: 0 },
        left_out: 1,
      },
    };
    api(BUYER, false, () => ({
      vendor_id: DELL,
      periods: ['last_90_days', 'this_year', 'last_year'].map((p) =>
        card(p, { service_targets: targets }),
      ),
      may_refresh: true,
    }));
    window.history.pushState({}, '', `/assets/vendors/${DELL}?tab=scorecard`);
    render(<Shown />);
    const tab = await screen.findByTestId('vendor-scorecard');
    const resolved = await within(tab).findByTestId('vendor-scorecard-resolution-target');
    expect(resolved.textContent).toContain('Resolved within target');
    expect(resolved.textContent).toContain('75%');
    expect(resolved.textContent).toContain(
      '3 by contract targets (calendar hours) · 1 by SLA policy · 1 left out (no target or SLA)',
    );
    const responded = within(tab).getByTestId('vendor-scorecard-response-target');
    expect(responded.textContent).toContain('No tickets measured'); // never 0% or 100%
    expect(responded.textContent).not.toContain('%');
    // The incidents-on-assets SLA line (#1135) stays, below the new measures.
    expect(within(tab).getByTestId('vendor-scorecard-sla')).toBeDefined();
  });

  it('the vendor tab without rights to recompute or see costs: no button, spend not shown', async () => {
    setDefaultClientFactory(inertClientFactory);
    api(TECH, true, () => ({
      vendor_id: DELL,
      periods: [
        card('this_year', { ...HIDDEN, on_time_pct: null, on_time_tone: null, lines_received: 0 }),
      ],
      may_refresh: false,
    }));
    window.history.pushState({}, '', `/assets/vendors/${DELL}?tab=scorecard`);
    render(<Shown />);
    const tab = await screen.findByTestId('vendor-scorecard');
    const onTime = await within(tab).findByTestId('vendor-scorecard-on-time');
    expect(onTime.textContent).toContain('No data');
    expect(within(tab).getByTestId('vendor-scorecard-spend').textContent).toContain('Not shown');
    expect(within(tab).getByTestId('vendor-scorecard-spend').textContent).not.toContain('invoice');
    expect(within(tab).queryByTestId('vendor-scorecard-refresh')).toBeNull();
  });
});
