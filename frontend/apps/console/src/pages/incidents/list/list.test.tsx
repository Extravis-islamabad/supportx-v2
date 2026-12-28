import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { fakeIncident, fakeIncidentCatalogue } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { openMoreActions } from '../../../test/actions';
import { consoleApi, fakeSession, listCalls } from '../../../test/api';
import type { ReportWords } from '../../reports/names';
import {
  builderFields,
  chipsFilter,
  exportFilter,
  quarterOf,
  rangeFilter,
  skipReason,
} from './model';

// WP-020d: the incident list's columns, views, time range, chips, selection, bulk and export.
// Test names cite docs/specs/parity/01-work-items-incidents.md criteria.

let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}

const ITEM = fakeIncident();
const OTHER = {
  ...fakeIncident(),
  id: '01900000-0000-7000-8000-0000000009f2',
  display_id: 'INC-8',
};
const FIELDS = [
  { name: 'subject', type: 'string', values: [], multiple: false, sortable: true, dimension: null },
  {
    name: 'priority',
    type: 'enum',
    values: ['p1', 'p2', 'p3', 'p4'],
    multiple: false,
    sortable: true,
    dimension: { field: 'priority', kind: 'code', label_prefix: 'priority', reference: null },
  },
  {
    name: 'status_category',
    type: 'enum',
    values: ['open', 'paused', 'resolved', 'closed', 'canceled'],
    multiple: false,
    sortable: false,
    dimension: {
      field: 'status_category',
      kind: 'code',
      label_prefix: 'status_category',
      reference: null,
    },
  },
  {
    name: 'created_at',
    type: 'datetime',
    values: [],
    multiple: false,
    sortable: true,
    dimension: { field: 'created_at', kind: 'datetime', label_prefix: null, reference: null },
  },
  {
    name: 'resolution_due_at',
    type: 'datetime',
    values: [],
    multiple: false,
    sortable: true,
    dimension: null,
  },
  {
    name: 'updated_at',
    type: 'datetime',
    values: [],
    multiple: false,
    sortable: true,
    dimension: null,
  },
];

function routes(extra: Record<string, unknown> = {}) {
  return {
    'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
    'GET /api/v1/incidents/categories': { body: [] },
    'GET /api/v1/organization/groups': { body: [] },
    'GET /api/v1/organization/sites': { body: [] },
    'GET /api/v1/realtime/lists/incidents': { body: { channels: [] } },
    'GET /api/v1/incidents': {
      body: {
        items: [ITEM, OTHER].map((i) => ({ ...i, deleted_at: null })),
        has_more: true,
        next_cursor: 'next',
        estimated_total: 120,
        people: ITEM.people,
      },
    },
    'GET /api/v1/incidents/views': {
      body: [
        { view: 'open', count: 120, capped: false },
        { view: 'all', count: 130, capped: false },
      ],
    },
    'GET /api/v1/incidents/list-fields': { body: FIELDS },
    'GET /api/v1/incidents/saved-views': { body: [] },
    'GET /api/v1/incidents/view-filters': {
      body: [
        {
          view: 'open',
          expressible: true,
          filter: { field: 'status_category', op: 'in', value: ['open', 'paused'] },
        },
        { view: 'all', expressible: true, filter: null },
      ],
    },
    'GET /api/v1/incidents/list-settings/open': {
      body: { view_key: 'open', columns: [], sort: null, page_size: 50, version: null },
    },
    ...extra,
  } as Parameters<typeof consoleApi>[0] extends infer A
    ? A extends { routes?: infer R }
      ? R
      : never
    : never;
}

describe('list model', () => {
  it('REQ-INC-109: chips on one field mean either value; fields join with "and"', () => {
    expect(chipsFilter([])).toBeUndefined();
    expect(
      chipsFilter([
        { field: 'priority', value: 'p1', label: '' },
        { field: 'priority', value: 'p2', label: '' },
        { field: 'status_category', value: 'open', label: '' },
      ]),
    ).toEqual({
      and: [
        { field: 'priority', op: 'in', value: ['p1', 'p2'] },
        { field: 'status_category', op: 'eq', value: 'open' },
      ],
    });
  });

  it('REQ-INC-108: presets are relative to the server; a quarter is exact in the user zone', () => {
    expect(rangeFilter({ field: 'created_at', preset: 'this_week' }, 'Asia/Karachi')).toEqual({
      field: 'created_at',
      op: 'this_week',
      value: null,
    });
    expect(rangeFilter({ field: 'updated_at', preset: 'last_7_days' }, 'UTC')).toEqual({
      field: 'updated_at',
      op: 'last_n_days',
      value: 7,
    });
    // 2026-11-15 in Karachi (UTC+5): Q4 starts 2026-10-01 00:00 local = 2026-09-30 19:00 UTC.
    expect(quarterOf(new Date('2026-11-15T12:00:00Z'), 'Asia/Karachi')).toEqual([
      '2026-09-30T19:00:00.000Z',
      '2026-12-31T19:00:00.000Z',
    ]);
    expect(rangeFilter({ field: 'created_at', preset: 'custom' }, 'UTC')).toBeUndefined();
  });

  it('export: a built-in view becomes its filter; one the DSL cannot say is refused', () => {
    const filters = [
      { view: 'open', expressible: true, filter: { field: 'status_category', op: 'eq' } },
      { view: 'updated_by_others', expressible: false, filter: null },
    ];
    const mine = { field: 'priority', op: 'eq' as const, value: 'p1' };
    expect(exportFilter('open', filters, mine)).toEqual({
      and: [{ field: 'status_category', op: 'eq' }, mine],
    });
    expect(exportFilter('updated_by_others', filters, mine)).toBeNull();
    expect(exportFilter(null, filters, mine)).toEqual(mine); // a saved view: its filter is in
  });

  it('REQ-INC-120 AC1: a skipped record says why in words', () => {
    const t = (key: string, params?: Record<string, string | number>) =>
      `${key}${params ? JSON.stringify(params) : ''}`;
    expect(
      skipReason(t, {
        id: 'x',
        display_id: 'INC-1',
        outcome: 'skipped',
        field: 'closure_code',
        code: 'required',
        params: {},
      }),
    ).toBe(
      'incidents.bulk.field_problem{"field":"work_item.field.closure_code","problem":"errors.field.required{}"}',
    );
  });
});

describe('Incident list (WP-020d)', () => {
  beforeEach(() => {
    window.history.pushState({}, '', '/incidents');
  });
  afterEach(() => {
    restore();
  });

  it('WP-044c S1: a problem from the chosen incidents, from the bulk bar', async () => {
    api({ routes: routes() });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    // Nothing chosen yet: no selection bar at all, the toolbar instead (Haider, 2026-11-10).
    expect(screen.queryByTestId('inc-bulk-create-problem')).toBeNull();
    const table = screen.getByTestId('inc-table');
    const all = within(table).getAllByRole('checkbox')[0];
    if (all === undefined) throw new Error('no select-all checkbox');
    fireEvent.click(all);
    fireEvent.click(screen.getByTestId('inc-bulk-create-problem'));
    // The new form loads lazily; give a busy machine time.
    await waitFor(
      () => {
        expect(window.location.pathname).toBe('/problems/new');
      },
      { timeout: 5000 },
    );
    expect(new URLSearchParams(window.location.search).get('incidents')?.split(',')).toHaveLength(
      2,
    );
  });

  it('QA P2-08: with the delete right, the selection bar offers Move to trash', async () => {
    api({ me: fakeSession({ roles: ['tenant_admin', 'technician'] }), routes: routes() });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    const all = within(screen.getByTestId('inc-table')).getAllByRole('checkbox')[0];
    if (all === undefined) throw new Error('no select-all checkbox');
    fireEvent.click(all);
    expect((await screen.findByTestId('inc-bulk-delete')).textContent).toContain('Move to trash');
  });

  it('REQ-INC-119 as Haider changed it (2026-11-10): the selection bar replaces the toolbar only while rows are selected, then "all N"', async () => {
    const fake = api({
      routes: routes({
        'POST /api/v1/incidents/bulk': {
          status: 202,
          body: {
            id: 'job-1',
            action: 'take',
            status: 'queued',
            total: 120,
            processed: 0,
            done_count: 0,
            skipped_count: 0,
            results: [],
            created_at: '2026-10-28T10:00:00Z',
            started_at: null,
            finished_at: null,
          },
        },
      }),
    });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    // One control row: the toolbar, and no selection bar until something is selected.
    expect(screen.getByTestId('inc-filterbar')).toBeDefined();
    expect(screen.queryByTestId('inc-bulk-take')).toBeNull();
    const table = screen.getByTestId('inc-table');
    const all = within(table).getAllByRole('checkbox')[0];
    if (all === undefined) throw new Error('no select-all checkbox');
    fireEvent.click(all);
    expect(screen.getByTestId('inc-selected').textContent).toBe('2 incidents selected');
    expect(screen.queryByTestId('inc-filterbar')).toBeNull(); // replaced, not stacked
    expect(screen.getByTestId('inc-filterbar-selection')).toBeDefined();
    // QA P2-08: moving to the trash needs the delete right, which a technician has not.
    expect(screen.queryByTestId('inc-bulk-delete')).toBeNull();
    fireEvent.click(screen.getByTestId('inc-select-all')); // AC1: every match, not the page
    expect(screen.getByTestId('inc-selected').textContent).toBe(
      'All 120 matching incidents are selected.',
    );
    fireEvent.click(screen.getByTestId('inc-bulk-take'));
    fireEvent.click(await screen.findByTestId('inc-bulk-start'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/incidents/bulk')).toHaveLength(1);
    });
    const call = fake.find('POST', '/api/v1/incidents/bulk')[0];
    expect(call?.body).toEqual({ action: 'take', changes: {}, record_ids: [], all_matching: true });
    expect(call?.url.searchParams.get('view')).toBe('open');
    // The job started and the selection cleared: the toolbar is back.
    expect(await screen.findByTestId('inc-filterbar')).toBeDefined();
  });

  it('REQ-INC-104 AC1/AC3: an added column is saved for this view (and only this view)', async () => {
    const fake = api({
      routes: routes({
        'PUT /api/v1/incidents/list-settings/open': (call: { body: unknown }) => ({
          body: { view_key: 'open', version: 1, ...(call.body as object) },
          headers: { ETag: '"1"' },
        }),
      }),
    });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    fireEvent.click(screen.getByTestId('inc-columns'));
    fireEvent.change(await screen.findByTestId('inc-columns-search'), {
      target: { value: 'updated' },
    });
    // Created is a default column (D-124); Updated is the one added here.
    fireEvent.click(await screen.findByTestId('inc-column-add-updated_at'));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/incidents/list-settings/open')).toHaveLength(1);
    });
    const saved = fake.find('PUT', '/api/v1/incidents/list-settings/open')[0]?.body as {
      columns: { key: string }[];
      page_size: number;
    };
    expect(saved.columns.map((c) => c.key).at(-1)).toBe('updated_at');
    expect(saved.page_size).toBe(50);
    expect(fake.find('PUT', '/api/v1/incidents/list-settings/my_open')).toHaveLength(0);
  });

  it('Haider 2026-11-10: a column resized by keyboard is saved for this view; the subject keeps its minimum; Reset widths', async () => {
    const fake = api({
      routes: routes({
        'PUT /api/v1/incidents/list-settings/open': (call: { body: unknown }) => ({
          body: { view_key: 'open', version: 1, ...(call.body as object) },
          headers: { ETag: '"1"' },
        }),
      }),
    });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    const [subject] = screen.getAllByRole('separator', { name: /Subject/ });
    if (subject === undefined) throw new Error('no resize handle on the subject');
    // Wider first (it starts at its minimum, A-04), then narrower than the minimum allows.
    for (let i = 0; i < 2; i += 1) {
      fireEvent.keyDown(subject, { key: 'ArrowRight', shiftKey: true });
    }
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/incidents/list-settings/open').length).toBeGreaterThan(0);
    });
    // The header re-renders after the save: press the handle that is there now.
    const handle = (): HTMLElement => {
      const [now] = screen.getAllByRole('separator', { name: /Subject/ });
      if (now === undefined) throw new Error('no resize handle on the subject');
      return now;
    };
    for (let i = 0; i < 6; i += 1) {
      fireEvent.keyDown(handle(), { key: 'ArrowLeft', shiftKey: true });
    }
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/incidents/list-settings/open').length).toBeGreaterThan(0);
    });
    const widths = () => {
      const puts = fake.find('PUT', '/api/v1/incidents/list-settings/open');
      const last = puts.at(-1)?.body as { columns: { key: string; width: number | null }[] };
      return new Map(last.columns.map((c) => [c.key, c.width]));
    };
    await waitFor(() => {
      expect(widths().get('subject')).toBe(280); // never narrower than the subject's minimum (A-04)
    });
    fireEvent.click(screen.getByTestId('inc-columns'));
    fireEvent.click(await screen.findByTestId('inc-columns-reset-widths'));
    await waitFor(() => {
      expect(widths().get('subject')).toBeNull();
    });
    expect([...widths().values()].every((w) => w === null)).toBe(true);
    expect(fake.find('PUT', '/api/v1/incidents/list-settings/my_open')).toHaveLength(0);
  });

  it('QA10-P1-10: three quick column moves save one final order, with no conflict', async () => {
    // The server checks If-Match like the real one: a save with an old version is a 409.
    let version = 0;
    let stored: unknown = null;
    const fake = api({
      routes: routes({
        'PUT /api/v1/incidents/list-settings/open': async (call: {
          body: unknown;
          headers: Headers;
        }) => {
          // Slower than the clicks, as on a real network: every move is sent before any answer.
          await new Promise((resolve) => setTimeout(resolve, 40));
          const sent = call.headers.get('If-Match');
          if (version > 0 && sent !== `"${String(version)}"`) {
            return { status: 409, body: { code: 'version_conflict', status: 409 } };
          }
          version += 1;
          stored = call.body;
          return {
            body: { view_key: 'open', version, ...(call.body as object) },
            headers: { ETag: `"${String(version)}"` },
          };
        },
      }),
    });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    fireEvent.click(screen.getByTestId('inc-columns'));
    const shown = await screen.findByTestId('inc-columns-shown');
    const keys = () =>
      [...shown.querySelectorAll('[data-testid^="inc-column-"]')]
        .map((row) => row.getAttribute('data-testid') ?? '')
        .filter((id) => !id.startsWith('inc-column-remove-'))
        .map((id) => id.replace('inc-column-', ''));
    const before = keys();
    const last = before.at(-1) ?? '';
    // Three clicks in a row (a person's pace: the screen redraws), none waiting for a save.
    for (let i = 0; i < 3; i += 1) {
      const row = screen.getByTestId(`inc-column-${last}`);
      const up = row.querySelector<HTMLButtonElement>('button[aria-label$="earlier"]');
      if (up !== null) fireEvent.click(up);
      await act(() => new Promise((resolve) => setTimeout(resolve, 5)));
    }
    const expected = [...before];
    expected.splice(expected.length - 1, 1);
    expected.splice(expected.length - 3, 0, last);
    await waitFor(() => {
      expect((stored as { columns: { key: string }[] } | null)?.columns.map((c) => c.key)).toEqual(
        expected,
      );
    });
    expect(keys()).toEqual(expected);
    expect(document.body.textContent).not.toMatch(/Someone else saved/);
    // Overtaken saves were skipped: never more requests than moves, none refused.
    expect(fake.find('PUT', '/api/v1/incidents/list-settings/open').length).toBeLessThanOrEqual(3);
  });

  it('QA10-P1-10: a save beaten by another tab of yours is redone on its version, with yours', async () => {
    let refused = false;
    let otherTabSaved = false;
    const fake = api({
      routes: routes({
        'GET /api/v1/incidents/list-settings/open': () => ({
          body: otherTabSaved
            ? { view_key: 'open', columns: [], sort: null, page_size: 25, version: 7 }
            : { view_key: 'open', columns: [], sort: null, page_size: 50, version: null },
        }),
        // Another tab saved version 7 meanwhile: this tab's first save (no version) is refused.
        'PUT /api/v1/incidents/list-settings/open': (call: { body: unknown; headers: Headers }) => {
          if (call.headers.get('If-Match') !== '"7"') {
            refused = true;
            return { status: 409, body: { code: 'version_conflict', status: 409 } };
          }
          return {
            body: { view_key: 'open', version: 8, ...(call.body as object) },
            headers: { ETag: '"8"' },
          };
        },
      }),
    });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    // From now on the server answers the other tab's version.
    otherTabSaved = true;
    fireEvent.click(screen.getByTestId('inc-columns'));
    fireEvent.click(await screen.findByTestId('inc-column-remove-priority'));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/incidents/list-settings/open')).toHaveLength(2);
    });
    expect(refused).toBe(true);
    const retry = fake.find('PUT', '/api/v1/incidents/list-settings/open')[1];
    expect(retry?.headers.get('If-Match')).toBe('"7"');
    // What this person sees now (priority removed), not the other tab's or an old payload.
    const keys = (retry?.body as { columns: { key: string }[] }).columns.map((c) => c.key);
    expect(keys).not.toContain('priority');
    expect(keys.length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/Someone else saved/);
  });

  it("export: the file gets the view as a filter, the list's columns and its sort", async () => {
    const fake = api({
      routes: routes({
        'POST /api/v1/reports/exports': { status: 202, body: { id: 'e1' } },
        'GET /api/v1/reports/exports': { body: [] },
      }),
    });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    fireEvent.click(screen.getByTestId('inc-export'));
    fireEvent.click(await screen.findByTestId('inc-export-start'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/reports/exports')).toHaveLength(1);
    });
    const body = fake.find('POST', '/api/v1/reports/exports')[0]?.body as {
      content: string;
      definition: { filter: unknown; columns: string[]; sort: unknown };
    };
    expect(body.content).toBe('records');
    expect(body.definition.filter).toEqual({
      field: 'status_category',
      op: 'in',
      value: ['open', 'paused'],
    });
    expect(body.definition.columns[0]).toBe('display_id');
    // A-06: the default order is the due time, the overdue first, on screen and in the file.
    expect(body.definition.sort).toEqual([{ field: 'resolution_due_at', desc: false }]);
    const listed = fake.find('POST', '/api/v1/incidents/list')[0]?.body as { sort?: string };
    expect(listed.sort).toBe('resolution_due_at');
  });

  it('the trash lists the most recently removed first, whatever the list order (QA BUG-16)', async () => {
    const fake = api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'] }), // the trash needs the delete right
      routes: routes({
        'GET /api/v1/incidents/trash': {
          body: { items: [], has_more: false, next_cursor: null, estimated_total: 0, people: {} },
        },
      }),
    });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    const menu = await openMoreActions('inc-header-actions');
    fireEvent.click(within(menu).getByTestId('inc-mode'));
    await waitFor(() => {
      const trash = fake.find('GET', '/api/v1/incidents/trash');
      expect(trash.length).toBeGreaterThan(0);
      expect(new URL(String(trash[0]?.url)).searchParams.get('sort')).toBe('-updated_at');
    });
    // The current list keeps the due order (A-06), and nothing was saved for the trash's.
    const first = fake.find('POST', '/api/v1/incidents/list')[0]?.body as { sort?: string };
    expect(first.sort).toBe('resolution_due_at');
    expect(fake.find('PUT', '/api/v1/incidents/list-settings/all')).toHaveLength(0);
  });

  it('REQ-INC-108: "this week" on created adds one named condition', async () => {
    const fake = api({ routes: routes() });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    // The time range is in the Filters drawer (D-124).
    fireEvent.click(screen.getByTestId('inc-filterbar-filters'));
    const preset = await screen.findByTestId('inc-time-preset');
    fireEvent.mouseDown(preset.querySelector('.ant-select-selector') ?? preset);
    fireEvent.click(await screen.findByTitle('This week'));
    await waitFor(() => {
      const last = listCalls(fake, '/api/v1/incidents').at(-1);
      expect(JSON.parse(last?.url.searchParams.get('filter') ?? 'null')).toEqual({
        field: 'created_at',
        op: 'this_week',
        value: null,
      });
    });
    expect(screen.getByTestId('inc-time-active').textContent).toBe('Created: This week'); // AC2
    // QA10-P1-17: the list shows it too, with the drawer closed.
    expect(screen.getByTestId('inc-time-active-list').textContent).toBe('Created: This week');
  });
});

describe('WP-020f QA', () => {
  beforeEach(() => {
    window.history.pushState({}, '', '/incidents');
  });
  afterEach(() => {
    restore();
  });

  const coded = (name: string, values: string[]) => ({
    name,
    type: 'string',
    values,
    multiple: false,
    sortable: true,
    dimension: { field: name, kind: 'admin_code', label_prefix: null, reference: null },
  });

  it('BUG-05: closure code and level are offered by name in search chips', async () => {
    const fake = api({
      routes: routes({
        'GET /api/v1/incidents/list-fields': {
          body: [
            ...FIELDS,
            coded('closure_code', ['fixed', 'confirmed_by_requester']),
            coded('level', ['tier_1', 'tier_2']),
          ],
        },
      }),
    });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    fireEvent.change(screen.getByTestId('inc-search'), { target: { value: 'confirmed' } });
    fireEvent.click(await screen.findByText('Closure code is Confirmed by requester'));
    await waitFor(() => {
      const last = listCalls(fake, '/api/v1/incidents').at(-1);
      expect(JSON.parse(last?.url.searchParams.get('filter') ?? 'null')).toMatchObject({
        field: 'closure_code',
        op: 'eq',
        value: 'confirmed_by_requester',
      });
    });
    fireEvent.change(screen.getByTestId('inc-search'), { target: { value: 'tier 2' } });
    expect(await screen.findByText('Level is Tier 2')).toBeDefined();
  });
});

it('BUG-05: in the view builder a coded field is a pick list, never free text', () => {
  const words = {
    field: (name: string) => name,
    choices: (f: { values: string[] }) =>
      f.values.length > 0 ? f.values.map((v) => ({ value: v, label: `named ${v}` })) : undefined,
  } as unknown as ReportWords;
  const [closure, subject] = builderFields(
    [
      {
        name: 'closure_code',
        type: 'string',
        values: ['fixed'],
        multiple: false,
        sortable: true,
        dimension: {
          field: 'closure_code',
          kind: 'admin_code',
          label_prefix: null,
          reference: null,
          bucket: null,
        },
      },
      {
        name: 'subject',
        type: 'string',
        values: [],
        multiple: false,
        sortable: true,
        dimension: null,
      },
    ],
    words,
  );
  expect(closure).toMatchObject({
    type: 'enum',
    choices: [{ value: 'fixed', label: 'named fixed' }],
  });
  expect(subject?.type).toBe('string');
});

// Lane C (#549): a link opens a view (the D-176 notice links to the view made private).
describe('a link to a view', () => {
  const MINE = {
    id: '01900000-0000-7000-8000-00000000a1a1',
    name: 'My queue',
    visibility: 'private',
    group_ids: [],
    owner_id: ITEM.requester_id,
    mine: true,
    favourite: false,
    filter: null,
    columns: [],
    sort: null,
    version: 1,
    updated_at: '2026-11-19T00:00:00Z',
  };
  const custom = `custom:${MINE.id}`;
  afterEach(() => {
    restore();
  });

  it('opens a saved view of theirs from ?view=custom:<id>', async () => {
    window.history.pushState({}, '', `/incidents?view=${custom}`);
    api({
      routes: routes({
        'GET /api/v1/incidents/saved-views': { body: [MINE] },
        [`GET /api/v1/incidents/list-settings/${custom}`]: {
          body: { view_key: custom, columns: [], sort: null, page_size: 50, version: null },
        },
      }),
    });
    render(<App />);
    // The star shows only while a saved view is the one open.
    expect(await screen.findByTestId('inc-view-star')).toBeTruthy();
  });

  it('keeps the default view, with no error, for a view that is not theirs', async () => {
    window.history.pushState({}, '', '/incidents?view=custom:01900000-0000-7000-8000-00000000ffff');
    api({ routes: routes() });
    render(<App />);
    await screen.findByTestId('inc-row-INC-7');
    expect(screen.queryByTestId('inc-view-star')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
