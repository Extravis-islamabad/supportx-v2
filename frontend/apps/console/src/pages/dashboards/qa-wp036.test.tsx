import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { fakeIncidentCatalogue } from '@supportx/api-client/testing';
import { setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, fakeSession, problem } from '../../test/api';
import { adjust, settle, type Place } from './layout';
import { isOpenNow, widgetDefinition } from './widgetDefinition';

// WP-036 QA round (~/Desktop/qa-wp036/QA-REPORT.md): one failing test per bug ID, then the fix.

// jsdom has no canvas: charts get a stand-in instance (their options are unit-tested in charts).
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
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}

const ME = '01900000-0000-7000-8000-000000000101';
const SITE = '01900000-0000-7000-8000-0000000000f1';
const OPEN = { field: 'status_category', op: 'in', value: ['open', 'paused'] };
const kpi = (id: string, extra: Record<string, unknown> = {}) => ({
  id,
  title_key: `dashboard_widget.${id}`,
  report: {
    schema_version: 1,
    entity: 'incident',
    measures: ['open_count'],
    chart: 'kpi',
    group_by: [],
    order: 'key',
    percent: false,
    ...extra,
  },
  place: { x: 0, y: 0, w: 3, h: 2 },
});
const chart = {
  id: 'open_by_priority',
  title_key: 'dashboard_widget.open_by_priority',
  report: {
    schema_version: 1,
    entity: 'incident',
    filter: OPEN,
    group_by: [{ field: 'priority', bucket: null }],
    measures: ['count'],
    chart: 'table',
    order: 'key',
    percent: false,
  },
  place: { x: 3, y: 0, w: 6, h: 4 },
};
const MY_WORK = {
  ref: 'builtin:my_work',
  builtin: 'my_work',
  name: null,
  names: {},
  description: null,
  owner_id: null,
  shared: true,
  group_id: null,
  group_removed: false,
  copied_from: null,
  body: {
    widgets: [
      kpi('my_open', { filter: { field: 'technician_id', op: 'eq', value: '@me' } }),
      chart,
    ],
    filters: {},
  },
  version: 1,
  updated_at: null,
  can_edit: false,
};
const MINE = {
  ...MY_WORK,
  ref: '01900000-0000-7000-8000-00000000d001',
  builtin: null,
  name: 'Team board',
  names: { ar: 'لوحة الفريق' },
  owner_id: ME,
  shared: false,
  group_id: null,
  group_removed: false,
  version: 3,
  can_edit: true,
  shares: [],
};
const RESULT = {
  entity: 'incident',
  list_path: 'incidents',
  as_of: '2026-10-28T10:00:00Z',
  time_zone: 'UTC',
  groups: [],
  measures: [{ code: 'open_count', unit: 'count', better: 'down' }],
  rows: [],
  totals: [7],
  truncated: false,
  drill_all: OPEN,
};
const ENTITY = {
  entity: 'incident',
  list_path: 'incidents',
  fields: [
    { name: 'site_id', type: 'uuid', values: [], multiple: false, dimension: null },
    { name: 'group_id', type: 'uuid', values: [], multiple: false, dimension: null },
    { name: 'created_at', type: 'datetime', values: [], multiple: false, dimension: null },
  ],
  measures: [{ code: 'open_count', unit: 'count', better: 'down' }],
};

function routes(extra: Record<string, unknown> = {}) {
  return {
    'GET /api/v1/dashboards': {
      body: { items: [MY_WORK, MINE], favourites: [], home: 'builtin:my_work', home_chosen: false },
    },
    'GET /api/v1/dashboards/builtin%3Amy_work': { body: MY_WORK },
    [`GET /api/v1/dashboards/${MINE.ref}`]: { body: MINE },
    'POST /api/v1/reports/run': { body: RESULT },
    'GET /api/v1/reports/library': {
      body: { builtin: [], folders: [], reports: [], favourites: [] },
    },
    'GET /api/v1/reports/entities/incident': { body: ENTITY },
    'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
    'GET /api/v1/incidents/categories': { body: [] },
    'GET /api/v1/custom-fields': { body: [] },
    'GET /api/v1/organization/groups': { body: [] },
    'GET /api/v1/organization/sites': { body: [{ id: SITE, name: 'Riyadh', version: 1 }] },
    'GET /api/v1/organization/departments': { body: [] },
    'GET /api/v1/organization/desks': { body: [] },
    'GET /api/v1/realtime/lists/incidents': { body: { channels: [] } },
    ...extra,
  } as Parameters<typeof consoleApi>[0] extends { routes?: infer R } | undefined ? R : never;
}

afterEach(() => {
  restore();
});

describe('WP-036 QA fixes', () => {
  it('BUG-01: someone else saving while I edit keeps my draft, and my Done meets the conflict dialog', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', `/dashboards/${MINE.ref}`);
    // The other person's save: version 4, without the chart.
    let latest = MINE;
    const fake = api({
      me: fakeSession(),
      routes: routes({
        [`GET /api/v1/dashboards/${MINE.ref}`]: () => ({ body: latest }),
        [`PATCH /api/v1/dashboards/${MINE.ref}`]: {
          status: 409,
          body: problem(409, 'version_conflict', {
            params: {
              expected_version: 3,
              current_version: 4,
              changed_by: 'Sara Admin',
              changed_at: '2026-10-29T08:00:00Z',
              changed_fields: 'body',
            },
          }),
        },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('dashboard-edit'));
    fireEvent.click(await screen.findByTestId('widget-wider-my_open'));

    latest = {
      ...MINE,
      version: 4,
      body: { ...MINE.body, widgets: MINE.body.widgets.slice(0, 1) },
    };
    act(() => {
      realtime.publish(':broadcast', { type: 'dashboards.changed', ids: [MINE.ref] });
    });
    await waitFor(() => {
      expect(fake.find('GET', `/api/v1/dashboards/${MINE.ref}`).length).toBeGreaterThan(1);
    });
    // Still editing, my draft still there (the chart the other person removed is still mine).
    expect(screen.getByTestId('dashboard-done')).toBeDefined();
    expect(screen.getByTestId('widget-open_by_priority')).toBeDefined();

    fireEvent.click(screen.getByTestId('dashboard-done'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/dashboards/${MINE.ref}`)).toHaveLength(1);
    });
    // The version my edit started from, never the newer one: a 409, not a silent overwrite.
    expect(fake.find('PATCH', `/api/v1/dashboards/${MINE.ref}`)[0]?.headers.get('If-Match')).toBe(
      '"3"',
    );
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('Someone else changed this')).toBeDefined();
    expect(dialog.textContent).toContain('Sara Admin');
  });

  it('REQ-DSH-027: sharing is one list of roles, groups and people, each to view or edit', async () => {
    window.history.pushState({}, '', `/dashboards/${MINE.ref}`);
    const GA = '01900000-0000-7000-8000-0000000000a1';
    const GONE = '01900000-0000-7000-8000-0000000000a9';
    const kept = { kind: 'group', principal_id: GONE, access: 'view' };
    const fake = api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'] }), // may share
      routes: routes({
        [`GET /api/v1/dashboards/${MINE.ref}`]: { body: { ...MINE, shares: [kept] } },
        'GET /api/v1/organization/groups': {
          body: [{ id: GA, name: 'Network team', version: 1 }],
        },
        'GET /api/v1/roles': { body: [] },
        [`PUT /api/v1/dashboards/${MINE.ref}/shares`]: {
          body: { ...MINE, version: 4, shares: [] },
        },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('dashboard-share'));
    const dialog = await screen.findByTestId('dashboard-share-dialog');
    // A group deleted since: said so, never its ID, so it can be removed (lane C's note).
    expect(await within(dialog).findByTestId('share-gone-0')).toBeDefined();
    expect(dialog.textContent).not.toContain(GONE);
    // View or edit is a labelled choice per row, never colour alone (lane C).
    expect(within(dialog).getByRole('combobox', { name: 'Access' })).toBeDefined();
    fireEvent.click(within(dialog).getByTestId('share-remove-0'));
    fireEvent.click(within(dialog).getByTestId('share-add'));
    fireEvent.mouseDown(
      within(dialog).getByTestId('share-kind-0').querySelector('.ant-select-selector') ?? dialog,
    );
    fireEvent.click(await screen.findByTitle('Everyone'));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save sharing' }));
    await waitFor(() => {
      expect(fake.find('PUT', `/api/v1/dashboards/${MINE.ref}/shares`)).toHaveLength(1);
    });
    const sent = fake.find('PUT', `/api/v1/dashboards/${MINE.ref}/shares`)[0];
    expect(sent?.body).toEqual({
      shares: [{ kind: 'everyone', principal_id: null, access: 'view' }],
    });
    expect(sent?.headers.get('If-Match')).toBe('"3"');
  });

  it('BUG-02: a keyboard move never leaves widgets on top of each other (same rules as dragging)', () => {
    const box = (id: string, place: Place) => ({ id, title: id, report_ref: 'builtin:x', place });
    const before = [box('w1', { x: 0, y: 0, w: 3, h: 2 }), box('w2', { x: 3, y: 0, w: 3, h: 2 })];
    // "Move right" on w1, as in the QA screenshot: w1 now covers w2's first column.
    const moved = before.map((w) =>
      w.id === 'w1' ? { ...w, place: adjust(w.place, { x: w.place.x + 1 }) } : w,
    );
    const after = settle(moved, 'w1');
    const one = after.find((w) => w.id === 'w1')?.place;
    const two = after.find((w) => w.id === 'w2')?.place;
    expect(one).toMatchObject({ x: 1, y: 0 }); // the moved widget goes where it was sent
    const overlap =
      one !== undefined &&
      two !== undefined &&
      one.x < two.x + two.w &&
      two.x < one.x + one.w &&
      one.y < two.y + two.h &&
      two.y < one.y + one.h;
    expect(overlap).toBe(false);
    expect(two).toMatchObject({ x: 3, y: 2 }); // pushed below, as the free grid does
  });

  it("BUG-03: a widget from a built-in report or a quick chart is named by its label, never by the adder's words", async () => {
    window.history.pushState({}, '', `/dashboards/${MINE.ref}`);
    const builtin = {
      code: 'incidents_received_per_day',
      folder: 'incidents',
      definition: { ...chart.report, chart: 'line' },
    };
    const fake = api({
      me: fakeSession(),
      routes: routes({
        'GET /api/v1/reports/library': {
          body: { builtin: [builtin], folders: [], reports: [], favourites: [] },
        },
        'GET /api/v1/reports/entities/incident': {
          body: {
            ...ENTITY,
            fields: [
              ...ENTITY.fields,
              {
                name: 'priority',
                type: 'enum',
                values: [],
                multiple: false,
                dimension: { kind: 'code' },
              },
            ],
            measures: [{ code: 'count', unit: 'count', better: 'neutral' }],
          },
        },
        [`PATCH /api/v1/dashboards/${MINE.ref}`]: { body: { ...MINE, version: 4 } },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('dashboard-edit'));
    // From a built-in report.
    fireEvent.click(screen.getByTestId('dashboard-add-widget'));
    fireEvent.click(within(screen.getByTestId('dashboard-add-source')).getByText('From a report'));
    const pick = screen.getByTestId('dashboard-add-report');
    fireEvent.mouseDown(pick.querySelector('.ant-select-selector') ?? pick);
    fireEvent.click(await screen.findByTitle('Incidents received per day'));
    fireEvent.click(screen.getByTestId('dashboard-add-confirm'));
    // A quick chart grouped by priority, its title left as suggested.
    fireEvent.click(screen.getByTestId('dashboard-add-widget'));
    fireEvent.click(within(screen.getByTestId('dashboard-add-source')).getByText('Quick chart'));
    const group = screen.getByTestId('dashboard-add-group');
    fireEvent.mouseDown(group.querySelector('.ant-select-selector') ?? group);
    fireEvent.click(await screen.findByTitle('Priority'));
    fireEvent.click(screen.getByTestId('dashboard-add-confirm'));
    fireEvent.click(screen.getByTestId('dashboard-done'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/dashboards/${MINE.ref}`)).toHaveLength(1);
    });
    const sent = fake.find('PATCH', `/api/v1/dashboards/${MINE.ref}`)[0]?.body as {
      body: { widgets: { title?: string | null; title_key?: string | null }[] };
    };
    const [fromReport, quick] = sent.body.widgets.slice(-2);
    expect(fromReport).toMatchObject({ title_key: 'report.incidents_received_per_day' });
    expect(fromReport?.title ?? null).toBeNull();
    expect(quick?.title ?? null).toBeNull();
    expect(quick?.title_key).toMatch(/\.priority$/);
  });

  it('Never silent (coordinator, QA WP-036 Q1): every widget says which dashboard filters apply to it', async () => {
    window.history.pushState({}, '', '/dashboards/builtin%3Amy_work');
    api({ me: fakeSession(), routes: routes() });
    render(<App />);
    await screen.findByTestId('widget-title-my_open');
    expect(screen.queryByTestId('widget-filtered-my_open')).toBeNull(); // no filter, nothing to say
    const site = screen.getByTestId('dashboard-filter-site');
    fireEvent.mouseDown(site.querySelector('.ant-select-selector') ?? site);
    fireEvent.click(await screen.findByTitle('Riyadh'));
    for (const id of ['my_open', 'open_by_priority']) {
      expect((await screen.findByTestId(`widget-filtered-${id}`)).textContent).toBe(
        'Filtered by Site',
      );
    }
  });

  it('REQ-RPT-008 AC1: every widget shows, as visible text, the time its figures are from', async () => {
    window.history.pushState({}, '', '/dashboards/builtin%3Amy_work');
    api({ me: fakeSession(), routes: routes() });
    render(<App />);
    // Said once for the dashboard (R5-UX-1), not on every widget: not today, so the date and the
    // time; the full time and the zone on hover. A widget behind the rest says its own.
    const asOf = await screen.findByTestId('dashboard-as-of');
    expect(asOf.textContent).toMatch(/^Data as of .*2026.*\d{1,2}:\d{2}/);
    expect(asOf.getAttribute('title')).toContain('(UTC)');
    await screen.findByTestId('widget-title-my_open');
    expect(screen.queryByTestId('widget-as-of-my_open')).toBeNull();
  });

  it('D-119: "Open incidents" keeps its count under "last 7 days" and says it is a number of now', async () => {
    window.history.pushState({}, '', '/dashboards/builtin%3Amy_work');
    const fake = api({ me: fakeSession(), routes: routes() });
    render(<App />);
    await screen.findByTestId('widget-title-my_open');
    // With no filter it ignores, "Now" would only repeat on every count (R5-UX-1).
    expect(screen.queryByTestId('widget-now-my_open')).toBeNull();
    const time = screen.getByTestId('dashboard-filter-days');
    fireEvent.mouseDown(time.querySelector('.ant-select-selector') ?? time);
    fireEvent.click(await screen.findByTitle('Last 7 days'));
    expect((await screen.findByTestId('widget-unfiltered-my_open')).textContent).toBe(
      'Not filtered by Time range',
    );
    // Beside a filter it ignores, it says it is a number of now (D-119).
    expect((await screen.findByTestId('widget-now-my_open')).textContent).toBe('Now');
    expect(screen.queryByTestId('widget-filtered-my_open')).toBeNull();
    // Same question to the API, so the same count: no created_at condition was added.
    await waitFor(() => {
      const open = fake
        .find('POST', '/api/v1/reports/run')
        .map((run) => JSON.stringify(run.body))
        .filter((body) => body.includes('status_category'));
      expect(open.length).toBeGreaterThan(0);
      expect(open.some((body) => body.includes('last_n_days'))).toBe(false);
    });
  });

  it('D-119 with D-114: overdue, due today and awaiting response are numbers of now; a flow keeps its range', () => {
    for (const measure of ['overdue_count', 'due_today_count', 'awaiting_response_count']) {
      const report = { schema_version: 1, entity: 'incident', measures: [measure], chart: 'kpi' };
      expect(isOpenNow(report as never)).toBe(true);
      const run = widgetDefinition(
        { id: 'k', report, place: { x: 0, y: 0, w: 3, h: 2 } } as never,
        {
          userId: 'u1',
          filters: { days: 7 },
          builtin: [],
        },
      );
      expect(JSON.stringify(run?.filter ?? null)).not.toContain('last_n_days');
    }
    const trend = { schema_version: 1, entity: 'incident', measures: ['count'], chart: 'kpi' };
    expect(isOpenNow(trend as never)).toBe(false);
  });

  it('BUG-04: every control of Add widget is named by its label (screen readers)', async () => {
    window.history.pushState({}, '', `/dashboards/${MINE.ref}`);
    api({ me: fakeSession(), routes: routes() });
    render(<App />);
    fireEvent.click(await screen.findByTestId('dashboard-edit'));
    fireEvent.click(screen.getByTestId('dashboard-add-widget'));
    fireEvent.click(within(screen.getByTestId('dashboard-add-source')).getByText('Quick chart'));
    const dialog = screen.getByRole('dialog');
    for (const name of ['Group by', 'Measures', 'Chart', 'Title']) {
      expect(within(dialog).getByLabelText(name)).toBeDefined();
    }
    expect(within(dialog).getByRole('switch', { name: 'Show shares (percent)' })).toBeDefined();
    fireEvent.click(within(screen.getByTestId('dashboard-add-source')).getByText('From a report'));
    expect(within(dialog).getByLabelText('Report')).toBeDefined();
  });

  it('BUG-05: a widget whose content scrolls can be reached and scrolled by keyboard', async () => {
    window.history.pushState({}, '', '/dashboards/builtin%3Amy_work');
    api({ me: fakeSession(), routes: routes() });
    render(<App />);
    await screen.findByTestId('widget-title-my_open');
    for (const id of ['my_open', 'open_by_priority']) {
      const region = within(screen.getByTestId(`widget-${id}`)).getByRole('region');
      expect(region.getAttribute('tabindex')).toBe('0');
      expect(region.getAttribute('aria-label')).toBe(
        screen.getByTestId(`widget-title-${id}`).textContent,
      );
    }
  });

  it("C2: the chart-type switch is an icon, so a widget's title keeps the room", async () => {
    window.history.pushState({}, '', '/dashboards/builtin%3Amy_work');
    api({ me: fakeSession(), routes: routes() });
    render(<App />);
    const type = await screen.findByTestId('widget-type-open_by_priority');
    expect(type.textContent).toBe(''); // no "Table" text beside the title
    expect(within(type).getByRole('img', { name: 'Table' })).toBeDefined(); // named for readers
  });
});
