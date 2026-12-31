import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { fakeIncidentCatalogue } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// DSH-010: a widget of a saved report runs that report, and says so once it is deleted.
// DSH-015: a viewer may show the chart with its table below ("Chart and table"), for them only.

vi.mock('../../../../../packages/charts/node_modules/echarts/core', async (original) => ({
  ...(await original<Record<string, unknown>>()),
  init: () => ({
    on: () => undefined,
    setOption: () => undefined,
    resize: () => undefined,
    dispose: () => undefined,
    // The heatmap's cells are reached by keyboard (REQ-DSH-047).
    dispatchAction: () => undefined,
  }),
}));

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ME = fakeSession().user.id;
const LIVE = '01900000-0000-7000-8000-00000000e001';
const DELETED = '01900000-0000-7000-8000-00000000e002';
const HIDDEN = '01900000-0000-7000-8000-00000000e003';
const widget = (id: string, ref: string, x: number) => ({
  id,
  title: `Saved ${id}`,
  report_ref: ref,
  place: { x, y: 0, w: 4, h: 4 },
});
const BOARD = {
  ref: '01900000-0000-7000-8000-00000000d0e1',
  builtin: null,
  name: 'Saved board',
  names: {},
  description: null,
  owner_id: ME,
  shared: false,
  group_id: null,
  group_removed: false,
  copied_from: null,
  body: {
    widgets: [widget('live', LIVE, 0), widget('deleted', DELETED, 4), widget('hidden', HIDDEN, 8)],
    filters: {},
  },
  version: 1,
  updated_at: null,
  can_edit: true,
};
const DEFINITION = {
  schema_version: 1,
  entity: 'incident',
  measures: ['open_count'],
  group_by: [{ field: 'priority', bucket: null }],
  chart: 'bar',
  order: 'key',
  percent: false,
};
const SAVED = {
  id: LIVE,
  name: 'Open by priority (mine)',
  description: null,
  folder_id: null,
  owner_id: ME,
  copied_from: null,
  definition: DEFINITION,
  can_edit: true,
  updated_at: '2026-12-01T10:00:00Z',
  version: 3,
};
const RESULT = {
  entity: 'incident',
  list_path: 'incidents',
  as_of: '2026-12-03T10:00:00Z',
  time_zone: 'UTC',
  groups: [{ field: 'priority', bucket: null, kind: 'enum', label_prefix: 'priority' }],
  measures: [{ code: 'open_count', unit: 'count', better: 'down' }],
  rows: [{ keys: ['p1'], values: [4], drill: null }],
  totals: [4],
  truncated: false,
  drill_all: null,
};
const problem = (code: string) => ({
  status: 404,
  body: {
    type: 'about:blank',
    title: 'Not Found',
    status: 404,
    code,
    message_key: `errors.${code}`,
    params: {},
    errors: [],
  },
});

function start(
  saved: () => unknown = () => ({ body: SAVED }),
  run: unknown = { body: RESULT },
  extra: Record<string, unknown> = {},
) {
  const realtime = scriptedRealtime();
  setDefaultClientFactory(realtime.factory);
  window.history.pushState({}, '', `/dashboards/${BOARD.ref}`);
  const fake = consoleApi({
    me: fakeSession(),
    routes: {
      'GET /api/v1/dashboards': {
        body: { items: [BOARD], favourites: [], home: BOARD.ref, home_chosen: true },
      },
      [`GET /api/v1/dashboards/${BOARD.ref}`]: { body: BOARD },
      [`GET /api/v1/reports/${LIVE}`]: saved,
      [`GET /api/v1/reports/${DELETED}`]: problem('report_deleted'),
      [`GET /api/v1/reports/${HIDDEN}`]: problem('report_not_found'),
      'POST /api/v1/reports/run': run,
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
      'GET /api/v1/realtime/lists/incidents': { body: { channels: [] } },
      ...extra,
    } as never,
  });
  restore = fake.restore;
  render(<App />);
  return { fake, realtime };
}

describe('dashboard widgets of saved reports (DSH-010)', () => {
  it('runs the saved report; a deleted one says deleted; one never shared stays unavailable', async () => {
    const { fake } = start();
    const live = await screen.findByTestId('widget-live');
    await waitFor(() => {
      const runs = fake.find('POST', '/api/v1/reports/run').map((r) => JSON.stringify(r.body));
      expect(runs.some((r) => r.includes('"priority"'))).toBe(true);
    });
    expect(within(live).queryByTestId('widget-missing-live')).toBeNull();
    expect((await screen.findByTestId('widget-missing-deleted')).textContent).toBe(
      'The report behind this widget has been deleted.',
    );
    expect((await screen.findByTestId('widget-missing-hidden')).textContent).toBe(
      'The report behind this widget is not available to you.',
    );
  });

  it('a report deleted while on screen turns into the deleted message, live', async () => {
    let gone = false;
    const { realtime } = start(() => (gone ? problem('report_deleted') : { body: SAVED }));
    await waitFor(() => {
      expect(screen.getByTestId('widget-type-live')).toBeDefined();
    });
    gone = true;
    act(() => {
      realtime.publish(`:user:${ME}`, { type: 'reports.changed', ids: [LIVE] });
    });
    expect((await screen.findByTestId('widget-missing-live')).textContent).toBe(
      'The report behind this widget has been deleted.',
    );
  });
});

describe('a widget as chart and table (DSH-015)', () => {
  it('shows the table open below the chart, for this viewer only (nothing is saved)', async () => {
    const { fake } = start();
    const type = await screen.findByTestId('widget-type-live');
    const live = screen.getByTestId('widget-live');
    // Before: the table is folded away under the chart.
    await waitFor(() => {
      // R5-UX-3: folded away behind its button (no longer a <details>), still in the page.
      const folded = within(live)
        .getByTestId('report-table')
        .closest('[data-testid="report-data-table"]');
      expect(folded).not.toBeNull();
      expect((folded as HTMLElement).hidden).toBe(true);
    });
    fireEvent.mouseDown(within(type).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Chart and table'));
    await waitFor(() => {
      expect(
        within(live).getByTestId('report-table').closest('[data-testid="report-data-table"]'),
      ).toBeNull();
    });
    expect(within(type).getByRole('img', { name: 'Chart and table' })).toBeDefined();
    expect(fake.find('PATCH', `/api/v1/dashboards/${BOARD.ref}`)).toHaveLength(0);
    expect(fake.find('PUT', `/api/v1/dashboards/${BOARD.ref}`)).toHaveLength(0);
  });
});

describe('a per-person widget for a viewer without the right (REQ-DSH-040)', () => {
  it('says it is not available to them, never blank or zero', async () => {
    start(undefined, {
      status: 403,
      body: {
        type: 'about:blank',
        title: 'Forbidden',
        status: 403,
        code: 'people_measures_not_permitted',
        message_key: 'errors.people_measures_not_permitted',
        params: {},
        errors: [],
      },
    });
    const live = await screen.findByTestId('widget-live');
    expect(
      await within(live).findByText(
        'Not available to you: this widget uses data your role does not show.',
      ),
    ).toBeTruthy();
  });
});

describe('a live update is announced politely (REQ-DSH-047)', () => {
  it('says the widget was updated when its figures change, never on the first load', async () => {
    let total = 4;
    const { fake } = start(undefined, () => ({
      body: { ...RESULT, rows: [{ ...RESULT.rows[0], values: [total] }], totals: [total] },
    }));
    const live = await screen.findByTestId('widget-live');
    await within(live).findByTestId('widget-type-live');
    const said = screen.getByTestId('widget-announce-live');
    expect(said.getAttribute('aria-live')).toBe('polite');
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/reports/run').length).toBeGreaterThan(0);
    });
    expect(said.textContent).toBe('');
    total = 5;
    fireEvent.click(within(live).getByRole('button', { name: 'Refresh' }));
    await waitFor(() => {
      expect(said.textContent).toBe('Saved live updated');
    });
  });

  it('S4a: a matrix widget draws its grid, offers no switch or chart-and-table, and follows its list live', async () => {
    const STATE = {
      field: 'status_category',
      bucket: null,
      kind: 'enum',
      label_prefix: 'status_category',
    };
    const matrix = {
      ...SAVED,
      definition: {
        ...DEFINITION,
        chart: 'matrix',
        group_by: [
          { field: 'priority', bucket: null },
          { field: 'status_category', bucket: null },
        ],
      },
    };
    const result = {
      ...RESULT,
      groups: [RESULT.groups[0], STATE],
      rows: [{ keys: ['p1', 'open'], values: [4], drill: null }],
      subtotals: [{ keys: ['p1'], values: [4], drill: null }],
      column_totals: [{ keys: ['open'], values: [4], drill: null }],
      matrix_rows: ['p1'],
      matrix_columns: ['open'],
      matrix_empty: [0],
    };
    const { fake } = start(() => ({ body: matrix }), { body: result });
    const card = await screen.findByTestId('widget-live');
    const grid = await within(card).findByTestId('report-matrix');
    expect(within(grid).getByTestId('matrix-cell-0').textContent).toBe('4');
    expect(within(grid).getByTestId('matrix-grand-total').textContent).toBe('4');
    // Never switched to a chart, nor shown with a table below it (lane A's S4a review).
    expect(within(card).queryByTestId('widget-type-live')).toBeNull();
    // The same live path as every widget: the report's list channel.
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/realtime/lists/incidents').length).toBeGreaterThan(0);
    });
  });

  it('D-210: a saved widget a new rule refuses says why, never a bare "could not load"', async () => {
    start(undefined, {
      status: 422,
      body: {
        type: 'about:blank',
        title: 'Unprocessable Entity',
        status: 422,
        code: 'invalid_report',
        message_key: 'errors.invalid_report',
        params: {},
        errors: [
          {
            field: 'group_by[1]',
            code: 'survey_one_grouping',
            message_key: 'errors.field.survey_one_grouping',
            params: {},
          },
        ],
      },
    });
    const error = await screen.findByTestId('widget-error-live');
    expect(error.textContent).toContain('anonymous survey results have one grouping');
  });
});

describe('the busy-hours heatmap (REQ-RPT-028 AC3, REQ-DSH-044; lane A)', () => {
  const CREATED = { field: 'created_at', kind: 'datetime', label_prefix: null };
  const heat = {
    ...SAVED,
    definition: {
      ...DEFINITION,
      measures: ['count'],
      chart: 'matrix',
      group_by: [
        { field: 'created_at', bucket: 'day_of_week' },
        { field: 'created_at', bucket: 'hour_of_day' },
      ],
    },
  };
  const result = {
    ...RESULT,
    time_zone: 'Asia/Karachi',
    drill_by_cell: true, // the server's word: rows drill by their cell
    groups: [
      { ...CREATED, bucket: 'day_of_week' },
      { ...CREATED, bucket: 'hour_of_day' },
    ],
    measures: [{ code: 'count', unit: 'count', better: 'neutral' }],
    // Sparse: only the cell the query found; the axes carry every weekday and hour.
    rows: [{ keys: [3, 9], values: [4], drill: null }],
    totals: [4],
    subtotals: [{ keys: [3], values: [4], drill: null }],
    column_totals: [{ keys: [9], values: [4], drill: null }],
    matrix_rows: [1, 2, 3, 4, 5, 6, 7],
    matrix_columns: [9, 10],
    matrix_empty: [0],
  };
  const records = {
    'POST /api/v1/reports/records': {
      body: {
        fields: ['display_id'],
        headers: ['ID'],
        records: [{ id: 'r1', cells: ['INC-7'] }],
        total: 1,
        total_capped: false,
        next_cursor: null,
        list_path: 'incidents',
      },
    },
  };

  it('a weekday-by-hour matrix draws as a heatmap: the zone said, each cell in words, a cell drills', async () => {
    const { fake } = start(() => ({ body: heat }), { body: result }, records);
    const card = await screen.findByTestId('widget-live');
    const map = await within(card).findByTestId('busy-hours');
    // DSH-044: the header says which zone the hours are in.
    expect(within(map).getByTestId('busy-hours-zone').textContent).toContain('Asia/Karachi');
    // Never a table of numbers instead, and never a type switch.
    expect(within(card).queryByTestId('report-matrix')).toBeNull();
    expect(within(card).queryByTestId('widget-type-live')).toBeNull();
    const chart = within(map).getByTestId('chart');
    expect(chart.getAttribute('role')).toBe('application');
    fireEvent.focus(chart);
    // Down moves a whole row (two hours a row here): Monday, Tuesday, then Wednesday at 9.
    fireEvent.keyDown(chart, { key: 'ArrowDown' });
    const said = within(map).getByTestId('chart-point');
    expect(said.textContent).toMatch(/^Monday, .*9.*: 0$/); // an empty cell is 0 for a count
    fireEvent.keyDown(chart, { key: 'ArrowDown' });
    fireEvent.keyDown(chart, { key: 'ArrowDown' });
    expect(said.textContent).toMatch(/^Wednesday, .*9.*: 4$/);
    fireEvent.keyDown(chart, { key: 'Enter' });
    await screen.findByText('INC-7');
    // S4b's cell drill: the cell's own records, never the incident list.
    const asked = fake.find('POST', '/api/v1/reports/records').at(-1);
    expect((asked?.body as { cell: unknown }).cell).toEqual([3, 9]);
  });

  it('an empty cell opens nothing: it has no records behind it', async () => {
    const { fake } = start(() => ({ body: heat }), { body: result }, records);
    const map = await screen.findByTestId('busy-hours');
    const chart = within(map).getByTestId('chart');
    fireEvent.focus(chart);
    fireEvent.keyDown(chart, { key: 'ArrowDown' }); // Monday at 9: none
    fireEvent.keyDown(chart, { key: 'Enter' });
    await act(async () => {
      await Promise.resolve();
    });
    expect(fake.find('POST', '/api/v1/reports/records')).toHaveLength(0);
  });
});
