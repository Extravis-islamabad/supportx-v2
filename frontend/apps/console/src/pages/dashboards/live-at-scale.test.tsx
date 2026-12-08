import { act, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { fakeIncidentCatalogue } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// REQ-DSH-018 AC1: a burst of changes (a bulk edit of 1,000 incidents) causes at most a few
// redraws per widget, and the final numbers are right. Every report on screen refreshes at most
// once a second however busy the list it counts is (reports/liveRefresh.ts).

vi.mock('../../../../../packages/charts/node_modules/echarts/core', async (original) => ({
  ...(await original<Record<string, unknown>>()),
  init: () => ({
    on: () => undefined,
    setOption: () => undefined,
    resize: () => undefined,
    dispose: () => undefined,
    dispatchAction: () => undefined,
  }),
}));

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const CHANNEL = 't:demo:queue:incidents';
const kpi = (id: string, x: number) => ({
  id,
  title: `Open ${id}`,
  report: {
    schema_version: 1,
    entity: 'incident',
    measures: ['open_count'],
    group_by: [],
    chart: 'kpi',
    order: 'key',
    percent: false,
  },
  place: { x, y: 0, w: 4, h: 2 },
});
const BOARD = {
  ref: '01900000-0000-7000-8000-00000000d018',
  builtin: null,
  name: 'Busy board',
  names: {},
  description: null,
  owner_id: fakeSession().user.id,
  shared: false,
  group_id: null,
  group_removed: false,
  copied_from: null,
  body: { widgets: [kpi('one', 0), kpi('two', 4), kpi('three', 8)], filters: {} },
  version: 1,
  updated_at: null,
  can_edit: true,
};
const result = (total: number) => ({
  body: {
    entity: 'incident',
    list_path: 'incidents',
    as_of: '2026-12-04T10:00:00Z',
    time_zone: 'UTC',
    groups: [],
    measures: [{ code: 'open_count', unit: 'count', better: 'down' }],
    rows: [],
    totals: [total],
    truncated: false,
    drill_all: null,
  },
});

describe('live updates at scale (REQ-DSH-018)', () => {
  it('a bulk edit of 1,000 records redraws each widget a few times at most, ending right', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', `/dashboards/${BOARD.ref}`);
    let open = 1000;
    const fake = consoleApi({
      me: fakeSession(),
      routes: {
        'GET /api/v1/dashboards': {
          body: { items: [BOARD], favourites: [], home: BOARD.ref, home_chosen: true },
        },
        [`GET /api/v1/dashboards/${BOARD.ref}`]: { body: BOARD },
        'POST /api/v1/reports/run': () => result(open),
        'GET /api/v1/reports/library': {
          body: { builtin: [], folders: [], reports: [], favourites: [] },
        },
        'GET /api/v1/reports/entities/incident': {
          body: { entity: 'incident', list_path: 'incidents', fields: [], measures: [] },
        },
        'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
        'GET /api/v1/incidents/categories': { body: [] },
        'GET /api/v1/custom-fields': { body: [] },
        'GET /api/v1/organization/groups': { body: [] },
        'GET /api/v1/organization/sites': { body: [] },
        'GET /api/v1/organization/departments': { body: [] },
        'GET /api/v1/organization/desks': { body: [] },
        'GET /api/v1/realtime/lists/incidents': { body: { channels: [CHANNEL] } },
      },
    });
    restore = fake.restore;
    render(<App />);
    const runs = () => fake.find('POST', '/api/v1/reports/run').length;
    for (const id of ['one', 'two', 'three']) {
      expect(
        await within(await screen.findByTestId(`widget-${id}`)).findByText('1,000'),
      ).toBeTruthy();
    }
    const before = runs();
    // A bulk edit: every one of 1,000 records changes, one event each, all at once.
    open = 0;
    act(() => {
      for (let i = 0; i < 1000; i += 1) {
        realtime.publish(CHANNEL, { type: 'work_items.incident.updated', ids: [`r${String(i)}`] });
      }
    });
    await waitFor(
      () => {
        for (const id of ['one', 'two', 'three']) {
          expect(within(screen.getByTestId(`widget-${id}`)).getByText('0')).toBeTruthy();
        }
      },
      { timeout: 4000 },
    );
    // At most a couple of refreshes per widget for the whole burst, never one per record.
    const extra = runs() - before;
    expect(extra).toBeGreaterThan(0);
    expect(extra).toBeLessThanOrEqual(3 * 2);
  });
});
