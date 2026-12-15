import { act, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import type { FakeRoute, RecordedCall } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// REQ-CMDB-012 (Release 1): live health from MonetX on the CI page and on its maps, read-only.
// AC1: a CI that turns unhealthy shows it while the screen is open; AC2: MonetX unreachable
// says "health unavailable" once and the map still works.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const TYPE = 'a0000000-0000-7000-8000-000000000001';
const STATE = 'a0000000-0000-7000-8000-000000000002';
const CI = 'a0000000-0000-7000-8000-000000000003';
const OTHER = 'a0000000-0000-7000-8000-000000000004';
const RUNS_ON = 'a0000000-0000-7000-8000-000000000005';
const now = new Date().toISOString();
const HEALTH = '/api/v1/monitoring/health';
const PROBLEMS = '/api/v1/monitoring/health/problems';

const ci = {
  id: CI,
  display_id: 'CI-1',
  name: 'Mail service',
  type_id: TYPE,
  state_id: STATE,
  site_id: null,
  owner_user_id: null,
  owner_group_id: null,
  managed_by_group_id: null,
  business_impact: null,
  criticality: null,
  asset_id: null,
  source: 'manual',
  updated_at: now,
  version: 3,
  description: null,
  created_at: now,
  created_by: null,
  updated_by: null,
  deleted_at: null,
  history_count: 0,
  can_edit: true,
  can_delete: true,
  custom: {},
  masked_fields: [],
  read_only_fields: [],
  names: {},
};

const node = (id: string, name: string, display: string) => ({
  key: id,
  restricted: false,
  depth: id === CI ? 0 : 1,
  id,
  display_id: display,
  name,
  type_id: TYPE,
  type_label_key: 'cmdb_ci_type.server',
  type_names: {},
  state_id: STATE,
  state_category: 'active',
  state_label_key: 'cmdb_ci_state.in_use',
  state_names: {},
  version: 1,
  counts: null,
});

const graph = {
  nodes: [
    node(CI, 'Mail service', 'CI-1'),
    node(OTHER, 'Server SRV-01', 'CI-2'),
    { key: 'r1', restricted: true, depth: 1 },
  ],
  edges: [
    {
      id: 'e0000000-0000-7000-8000-000000000001',
      type_id: RUNS_ON,
      from_key: CI,
      to_key: OTHER,
      version: 1,
    },
    { id: null, type_id: RUNS_ON, from_key: 'r1', to_key: CI, version: null },
  ],
  truncated: false,
  node_max: 500,
  counts_available: false,
};

const healthOf = (id: string, state: string, extra: Record<string, unknown> = {}) => ({
  ci_id: id,
  state,
  since: null,
  problem_count: 0,
  reason: null,
  ...extra,
});

/** The health route answering from `states` (read at each call, so a test can change it). */
function healthRoute(states: Map<string, Record<string, unknown>>): FakeRoute {
  return (call: RecordedCall) => ({
    body: {
      items: call.url.searchParams.getAll('ci_ids').flatMap((id) => {
        const found = states.get(id);
        return found === undefined ? [] : [found];
      }),
    },
  });
}

function api(health: FakeRoute, problems?: FakeRoute) {
  const fake = consoleApi({
    routes: {
      'GET /api/v1/custom-fields': { body: [] },
      'GET /api/v1/cmdb/ci-types': {
        body: {
          items: [
            {
              id: TYPE,
              parent_id: null,
              api_name: 'server',
              built_in: true,
              names: {},
              icon: null,
              ci_count: 2,
              child_count: 0,
              version: 1,
            },
          ],
        },
      },
      'GET /api/v1/cmdb/ci-states': {
        body: {
          items: [
            {
              id: STATE,
              api_name: 'in_use',
              built_in: true,
              names: {},
              category: 'active',
              position: 0,
              version: 1,
            },
          ],
        },
      },
      'GET /api/v1/cmdb/settings': { body: { exclude_eol_from_pickers: true, version: 1 } },
      [`GET /api/v1/cmdb/cis/${CI}`]: { body: ci, headers: { ETag: '"3"' } },
      [`GET /api/v1/cmdb/cis/${CI}/history`]: {
        body: { items: [], has_more: false, next_cursor: null },
      },
      'GET /api/v1/cmdb/relationship-types': {
        body: {
          items: [
            {
              id: RUNS_ON,
              code: 'runs_on',
              built_in: true,
              names_forward: {},
              names_inverse: {},
              carries_impact: true,
              rules: [],
              relationship_count: 2,
              suggested: false,
              version: 1,
            },
          ],
        },
      },
      [`GET /api/v1/cmdb/cis/${CI}/neighbours`]: { body: graph },
      'GET /api/v1/cmdb/business-views': {
        body: { items: [], next_cursor: null, has_more: false, estimated_total: 0 },
      },
      'GET /api/v1/realtime/lists/cmdb': { body: { channels: ['t:tenant:cmdb:all'] } },
      [`GET ${HEALTH}`]: health,
      ...(problems === undefined ? {} : { [`GET ${PROBLEMS}`]: problems }),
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

describe('REQ-CMDB-012 › the CI page', () => {
  it('shows the health in the header and follows a live change (AC1)', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    const states = new Map([[CI, healthOf(CI, 'up')]]);
    const fake = api(healthRoute(states));
    window.history.pushState({}, '', `/cmdb/${CI}`);
    render(<Shown />);
    const chip = await screen.findByTestId('ci-health');
    expect(chip.textContent).toContain('Up');
    expect(chip.closest('[data-testid="record-chips"]')).not.toBeNull();
    expect(fake.find('GET', HEALTH)[0]?.url.searchParams.getAll('ci_ids')).toEqual([CI]);
    await waitFor(() => {
      expect(realtime.channels().some((name) => name.endsWith(`:ci:${CI}`))).toBe(true);
    });
    // The server saw MonetX turn the CI down: its record channel names `health` only.
    states.set(CI, healthOf(CI, 'down', { problem_count: 2 }));
    const detailReads = fake.find('GET', `/api/v1/cmdb/cis/${CI}`).length;
    act(() => {
      realtime.publish(`:ci:${CI}`, { type: 'cmdb.ci.changed', ids: [CI], fields: ['health'] });
    });
    await waitFor(() => {
      expect(screen.getByTestId('ci-health').getAttribute('data-state')).toBe('down');
    });
    expect(screen.getByTestId('ci-health').textContent).toContain('2 problems');
    // Only the health was read again, not the record.
    expect(fake.find('GET', `/api/v1/cmdb/cis/${CI}`).length).toBe(detailReads);
  });

  it('reads the open problems again when the health changes, and says when they cannot be read', async () => {
    // Rule 5c (lane C's on-stack check, 12-15): MonetX turning unreachable changes the chip, and
    // the problems are read again with it; an empty unreadable answer says so, never silence.
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    const states = new Map([[CI, healthOf(CI, 'down', { problem_count: 1 })]]);
    let problems: Record<string, unknown> = {
      items: [
        {
          external_id: 'p-1',
          severity: 'critical',
          state: 'open',
          opened_at: now,
          title: 'Core router unreachable',
        },
      ],
      titles_unavailable: false,
    };
    const fake = api(healthRoute(states), () => ({ body: problems }));
    window.history.pushState({}, '', `/cmdb/${CI}`);
    render(<Shown />);
    expect((await screen.findByTestId('ci-open-problems')).textContent).toContain(
      'Core router unreachable',
    );
    const reads = fake.find('GET', PROBLEMS).length;
    await waitFor(() => {
      expect(realtime.channels().some((name) => name.endsWith(`:ci:${CI}`))).toBe(true);
    });
    states.set(CI, healthOf(CI, 'unknown', { reason: 'monitoring_unreachable' }));
    problems = { items: [], titles_unavailable: true };
    act(() => {
      realtime.publish(`:ci:${CI}`, { type: 'cmdb.ci.changed', ids: [CI], fields: ['health'] });
    });
    expect((await screen.findByTestId('ci-problems-unreadable')).textContent).toBe(
      "Problems can't be read from MonetX just now.",
    );
    expect(fake.find('GET', PROBLEMS).length).toBeGreaterThan(reads);
    expect(screen.queryByTestId('ci-open-problems')).toBeNull(); // the old list is gone
  });

  it('shows nothing for a CI MonetX does not watch', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api(healthRoute(new Map([[CI, healthOf(CI, 'unmonitored')]])));
    window.history.pushState({}, '', `/cmdb/${CI}`);
    render(<Shown />);
    await screen.findByTestId('ci-record');
    await waitFor(() => {
      expect(fake.find('GET', HEALTH).length).toBeGreaterThan(0);
    });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByTestId('ci-health')).toBeNull();
    expect(screen.getByTestId('ci-record').textContent).not.toMatch(/unmonitored|Not monitored/);
  });

  it('AC2: says "Health unavailable" when the read fails, and the page still works', async () => {
    setDefaultClientFactory(inertClientFactory);
    api({ status: 503, body: { code: 'unavailable', message_key: 'errors.unavailable' } });
    window.history.pushState({}, '', `/cmdb/${CI}`);
    render(<Shown />);
    const chip = await screen.findByTestId('ci-health');
    expect(chip.textContent).toContain('Health unavailable');
    expect(screen.getByTestId('ci-edit')).toBeDefined();
  });
});

describe('REQ-CMDB-012 › the map', () => {
  it('reads the shown CIs in one call, shows each node, and follows a live change', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    const states = new Map([
      [CI, healthOf(CI, 'up')],
      [OTHER, healthOf(OTHER, 'up')],
    ]);
    const fake = api(healthRoute(states));
    window.history.pushState({}, '', `/cmdb/${CI}?tab=map`);
    render(<Shown />);
    const other = await screen.findByTestId(`ci-map-health-${OTHER}`);
    expect(other.textContent).toContain('Up');
    // One read for the map's CIs (the record page reads its own CI apart); never the
    // restricted placeholder.
    const mapReads = fake
      .find('GET', HEALTH)
      .map((c) => c.url.searchParams.getAll('ci_ids'))
      .filter((ids) => ids.length > 1);
    expect(mapReads[0]).toEqual([CI, OTHER].sort());
    expect(mapReads.flat().some((id) => id.includes('r1'))).toBe(false);
    // The node is labelled with its health too; the list equivalent shows it.
    const wrapper = other.closest<HTMLElement>('.react-flow__node');
    expect(wrapper?.getAttribute('aria-label')).toContain('Health from MonetX: Up');
    expect(
      within(screen.getByTestId('ci-map-list')).getByTestId(`ci-map-list-health-${OTHER}`)
        .textContent,
    ).toContain('Up');
    await waitFor(() => {
      expect(realtime.channels()).toContain('t:tenant:cmdb:all');
    });
    // AC1: MonetX turns the server down; the CMDB list channel names it.
    states.set(OTHER, healthOf(OTHER, 'down', { problem_count: 1 }));
    act(() => {
      realtime.publish(':cmdb:all', { type: 'cmdb.ci.changed', ids: [OTHER] });
    });
    await waitFor(() => {
      expect(screen.getByTestId(`ci-map-health-${OTHER}`).getAttribute('data-state')).toBe('down');
    });
    expect(screen.queryByTestId('ci-map-health-unavailable')).toBeNull();
  });

  it('AC2: MonetX unreachable gives one notice, no chips, and the map still works', async () => {
    setDefaultClientFactory(inertClientFactory);
    const unreachable = { reason: 'monitoring_unreachable' };
    api(
      healthRoute(
        new Map([
          [CI, healthOf(CI, 'unknown', unreachable)],
          [OTHER, healthOf(OTHER, 'unknown', unreachable)],
        ]),
      ),
    );
    window.history.pushState({}, '', `/cmdb/${CI}?tab=map`);
    render(<Shown />);
    const notice = await screen.findByTestId('ci-map-health-unavailable');
    expect(notice.textContent).toContain("Health from MonetX can't be shown just now");
    expect(screen.getAllByTestId('ci-map-health-unavailable')).toHaveLength(1);
    expect(screen.queryByTestId(`ci-map-health-${OTHER}`)).toBeNull();
    expect(screen.getByTestId(`ci-map-node-${OTHER}`).textContent).toContain('Server SRV-01');
    expect(screen.getByTestId('ci-map-tab').textContent).not.toMatch(/monitoring_/);
  });

  it('AC2: a failed health read gives the notice and the map still works', async () => {
    setDefaultClientFactory(inertClientFactory);
    api('network-error');
    window.history.pushState({}, '', `/cmdb/${CI}?tab=map`);
    render(<Shown />);
    expect(await screen.findByTestId('ci-map-health-unavailable')).toBeDefined();
    expect(screen.getByTestId(`ci-map-node-${OTHER}`)).toBeDefined();
    expect(screen.getByTestId('ci-map-export-csv')).toBeDefined();
  });
});
