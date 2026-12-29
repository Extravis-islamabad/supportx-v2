import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fakeIncident, fakeIncidentCatalogue, fakePermissions } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, fakeSession, problem, listCalls } from '../../test/api';

// jsdom has no canvas: charts get a stand-in instance (their options are unit-tested in charts).
// The path is the chart package's own ECharts (the console does not depend on it directly).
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

const OPEN = { field: 'status_category', op: 'in', value: ['open', 'paused'] };
const BUILTIN = {
  code: 'incidents_open_by_priority',
  folder: 'incidents',
  definition: {
    schema_version: 1,
    entity: 'incident',
    filter: OPEN,
    group_by: [{ field: 'priority', bucket: null }],
    measures: ['count'],
    order: 'value_desc',
    limit: null,
    chart: 'table',
    percent: false,
  },
};
const PRIORITY_GROUP = {
  field: 'priority',
  kind: 'code',
  label_prefix: 'priority',
  reference: null,
  bucket: null,
};
const RESULT = {
  entity: 'incident',
  list_path: 'incidents',
  as_of: '2026-10-27T10:00:00Z',
  time_zone: 'UTC',
  groups: [PRIORITY_GROUP],
  measures: [{ code: 'count', unit: 'count', better: 'neutral' }],
  rows: [
    {
      keys: ['p1'],
      values: [8],
      drill: { and: [OPEN, { field: 'priority', op: 'eq', value: 'p1' }] },
    },
    {
      keys: ['p3'],
      values: [2],
      drill: { and: [OPEN, { field: 'priority', op: 'eq', value: 'p3' }] },
    },
  ],
  totals: [10],
  truncated: false,
  drill_all: OPEN,
};
const ENTITY = {
  entity: 'incident',
  list_path: 'incidents',
  fields: [
    {
      name: 'priority',
      type: 'enum',
      values: ['p1', 'p2', 'p3', 'p4'],
      multiple: false,
      dimension: PRIORITY_GROUP,
    },
    {
      name: 'status_category',
      type: 'enum',
      values: ['open', 'paused', 'resolved', 'closed', 'canceled'],
      multiple: false,
      dimension: { ...PRIORITY_GROUP, field: 'status_category', label_prefix: 'status_category' },
    },
  ],
  measures: [{ code: 'count', unit: 'count', better: 'neutral' }],
};
const EMPTY_LIST = { items: [], has_more: false, next_cursor: null };

function routes(extra: Record<string, unknown> = {}) {
  return {
    'GET /api/v1/reports/library': {
      body: { builtin: [BUILTIN], folders: [], reports: [], favourites: [] },
    },
    'GET /api/v1/reports/entities/incident': { body: ENTITY },
    'POST /api/v1/reports/run': { body: RESULT },
    'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
    'GET /api/v1/incidents/categories': { body: [] },
    'GET /api/v1/custom-fields': { body: [] },
    'GET /api/v1/organization/groups': { body: [] },
    'GET /api/v1/organization/sites': { body: [] },
    'GET /api/v1/organization/departments': { body: [] },
    'GET /api/v1/organization/desks': { body: [] },
    'GET /api/v1/realtime/lists/incidents': { body: { channels: [] } },
    ...extra,
  } as Parameters<typeof consoleApi>[0] extends { routes?: infer R } | undefined ? R : never;
}

describe('Reports', () => {
  afterEach(() => {
    restore();
  });

  it('lists built-in reports by name in their folder and stars one (REQ-RPT-045)', async () => {
    window.history.pushState({}, '', '/reports');
    const fake = api({
      me: fakeSession(),
      routes: routes({
        'PUT /api/v1/reports/favourites/builtin%3Aincidents_open_by_priority': { status: 204 },
      }),
    });
    render(<App />);
    const link = await screen.findByTestId('reports-open-builtin:incidents_open_by_priority');
    expect(link.textContent).toBe('Open incidents by priority');
    // Template D (D-147): the report sits in its module's group under "All", and every module
    // keeps a tab even before it has reports.
    const group = screen.getByTestId('reports-group-incidents');
    expect(group.querySelector('h3')?.textContent).toBe('Incidents');
    expect(group.contains(link)).toBe(true);
    const tabs = within(screen.getByTestId('reports-tabs'))
      .getAllByRole('tab')
      .map((tab) => tab.textContent.replace(/\s*\d+$/, ''));
    expect(tabs).toEqual([
      'All',
      'Incidents',
      'Service requests',
      'Problems',
      'Changes',
      'Releases',
      'Assets',
      'CMDB',
      'Surveys',
    ]);
    expect(
      within(screen.getByTestId('reports-group-changes')).getByText(
        'Change reports arrive with the change module.',
      ),
    ).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/incidents_open_by_priority/);
    // No folder management without reports.manage_folders.
    expect(screen.queryByTestId('reports-new-folder')).toBeNull();
    fireEvent.click(screen.getByTestId('reports-item-builtin:incidents_open_by_priority-star'));
    await waitFor(() => {
      expect(
        fake.find('PUT', '/api/v1/reports/favourites/builtin%3Aincidents_open_by_priority'),
      ).toHaveLength(1);
    });
  });

  it('VMQA-55 PR B: an admin sets the PDF footer line; empty sends null for the shipped line', async () => {
    window.history.pushState({}, '', '/reports');
    const SETTINGS = {
      week_start: 'monday',
      interactive_timeout_seconds: 30,
      export_link_days: 7,
      max_export_rows: 1000000,
      footer_text: null,
      version: 3,
    };
    const fake = api({
      me: fakeSession({}, { permissions: fakePermissions('tenant_admin') }),
      routes: routes({
        'GET /api/v1/reports/settings': { body: SETTINGS },
        'PATCH /api/v1/reports/settings': {
          body: { ...SETTINGS, footer_text: 'Internal use only, Finance', version: 4 },
        },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('report-settings'));
    const footer = await screen.findByTestId('report-settings-footer');
    // The shipped line shows as the placeholder: what the page prints while it's empty.
    expect(footer.getAttribute('placeholder')).toBe('Confidential – for internal use');
    fireEvent.change(footer, { target: { value: '  Internal use only, Finance ' } });
    fireEvent.click(screen.getByTestId('report-settings-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/reports/settings')).toHaveLength(1);
    });
    const sent = fake.find('PATCH', '/api/v1/reports/settings')[0];
    expect((sent?.body as { footer_text: string | null }).footer_text).toBe(
      'Internal use only, Finance',
    );
    expect(sent?.headers.get('If-Match')).toBe('"3"');
  });

  it("files the CMDB's built-in and saved reports under its own tab (#606's two sources)", async () => {
    window.history.pushState({}, '', '/reports');
    const byType = {
      code: 'cmdb_cis_by_type_and_state',
      folder: 'cmdb',
      definition: {
        ...BUILTIN.definition,
        entity: 'cmdb_ci',
        filter: null,
        group_by: [
          { field: 'type_id', bucket: null },
          { field: 'state_id', bucket: null },
        ],
        chart: 'stacked_bar',
      },
    };
    const links = {
      id: '01900000-0000-7000-8000-00000000r0c1',
      name: 'Links by type',
      description: null,
      folder_id: null,
      owner_id: '01900000-0000-7000-8000-000000000101',
      copied_from: null,
      can_edit: true,
      definition: {
        ...BUILTIN.definition,
        entity: 'cmdb_relationship',
        filter: null,
        group_by: [{ field: 'type_id', bucket: null }],
      },
      updated_at: '2026-11-24T07:00:00Z',
      version: 1,
    };
    api({
      me: fakeSession(),
      routes: routes({
        'GET /api/v1/reports/library': {
          body: { builtin: [byType], folders: [], reports: [links], favourites: [] },
        },
      }),
    });
    render(<App />);
    const builtin = await screen.findByTestId('reports-open-builtin:cmdb_cis_by_type_and_state');
    expect(builtin.textContent).toBe('CIs by type and state');
    const group = screen.getByTestId('reports-group-cmdb');
    expect(group.querySelector('h3')?.textContent).toBe('CMDB');
    expect(group.contains(builtin)).toBe(true);
    // A saved relationship report goes by its entity to the same tab, never to a raw code's.
    expect(within(group).getByText('Links by type')).toBeTruthy();
    expect(screen.queryByTestId('reports-group-cmdb_relationship')).toBeNull();
    expect(document.body.textContent).not.toMatch(/cmdb_ci|cmdb_relationship/);
  });

  it('REQ-RPT-012 AC2 (D-044): a module outside the plan is locked with the hint for a licence manager, hidden for others', async () => {
    window.history.pushState({}, '', '/reports');
    const library = {
      'GET /api/v1/reports/library': {
        body: {
          builtin: [BUILTIN],
          folders: [],
          reports: [],
          favourites: [],
          // As the server answers: every source of the module, its worklogs too (#822).
          locked_entities: [
            { entity: 'problem', feature: 'problem_management' },
            { entity: 'problem_worklog', feature: 'problem_management' },
          ],
        },
      },
    };
    api({ me: fakeSession({ roles: ['tenant_admin', 'technician'] }), routes: routes(library) });
    const { unmount } = render(<App />);
    // The tab and the group's heading both carry the locked name.
    await screen.findByTestId(`reports-open-builtin:${BUILTIN.code}`); // the library has loaded
    const [locked] = await screen.findAllByTestId('reports-locked-problems');
    if (locked === undefined) throw new Error('no locked tab');
    expect(locked.textContent).toContain('Problems');
    expect(within(locked).getByLabelText('Not in your plan')).toBeTruthy();
    expect(
      within(screen.getByTestId('reports-group-problems')).getByText(
        'Not included in your plan. Contact Extravis to upgrade.',
      ),
    ).toBeTruthy();
    unmount();
    // The first fake (an admin's session) must be gone before the second, or it may still answer
    // and the technician is rendered as the admin (#820's queue run).
    restore();

    api({ me: fakeSession(), routes: routes(library) }); // a technician: no licence to manage
    render(<App />);
    // The library has loaded (its built-in report is listed): only then does the server's locked
    // list apply. Before that every module's tab is shown, which raced in CI (#820).
    await screen.findByTestId(`reports-open-builtin:${BUILTIN.code}`);
    await waitFor(() => {
      expect(screen.queryByTestId('reports-group-problems')).toBeNull();
    });
    expect(screen.queryByTestId('reports-locked-problems')).toBeNull();
  });

  it('lists schedules with their next run and last result, and pauses one (REQ-RPT-052, REQ-RPT-056)', async () => {
    window.history.pushState({}, '', '/reports');
    const schedule = {
      id: '01900000-0000-7000-8000-00000000s001',
      owner_id: '01900000-0000-7000-8000-000000000101',
      title: 'Weekly open incidents',
      report_ref: 'builtin:incidents_open_by_priority',
      frequency: 'weekly',
      at_time: '07:00:00',
      time_zone: 'Asia/Riyadh',
      start_date: '2026-10-01',
      end_date: null,
      weekdays: [0],
      day_of_month: null,
      recipient_users: [],
      recipient_groups: [],
      format: 'xlsx',
      content: 'summary',
      message: null,
      status: 'active',
      paused_reason: null,
      next_run_at: '2026-11-02T04:00:00Z',
      last_run_at: '2026-10-26T04:00:00Z',
      last_result: 'attachment_too_large',
      last_sent: 0,
      last_failed: 3,
      version: 4,
    };
    const fake = api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'] }),
      routes: routes({
        'GET /api/v1/reports/schedules': { body: { mail_configured: false, items: [schedule] } },
        [`POST /api/v1/reports/schedules/${schedule.id}/pause`]: {
          body: { ...schedule, status: 'paused', version: 5 },
        },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('report-schedules'));
    expect(
      await screen.findByText(
        'Outgoing e-mail is not set up, so reports cannot be sent on a schedule. Ask your administrator.',
      ),
    ).toBeDefined();
    const last = await screen.findByTestId(`schedule-last-${schedule.id}`);
    expect(last.textContent).toContain('The file was larger than 10 MB');
    expect(document.body.textContent).not.toMatch(/attachment_too_large|weekly\b/);
    fireEvent.click(screen.getByTestId(`schedule-pause-${schedule.id}`));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/reports/schedules/${schedule.id}/pause`)).toHaveLength(1);
    });
    const call = fake.find('POST', `/api/v1/reports/schedules/${schedule.id}/pause`)[0];
    expect(call?.headers.get('If-Match')).toBe('"4"');
  });

  it('deleting a schedule asks about the schedule, not the report, and deletes only the schedule', async () => {
    window.history.pushState({}, '', '/reports');
    const schedule = {
      id: '01900000-0000-7000-8000-00000000s002',
      owner_id: '01900000-0000-7000-8000-000000000101',
      title: 'Stock below minimum',
      report_ref: 'builtin:incidents_open_by_priority',
      frequency: 'daily',
      at_time: '07:00:00',
      time_zone: 'Asia/Karachi',
      start_date: '2026-10-01',
      end_date: null,
      weekdays: [0, 1, 2, 3, 4],
      day_of_month: null,
      recipient_users: [],
      recipient_groups: [],
      format: 'xlsx',
      content: 'summary',
      message: null,
      status: 'active',
      paused_reason: null,
      next_run_at: '2026-11-02T02:00:00Z',
      last_run_at: null,
      last_result: null,
      last_sent: 0,
      last_failed: 0,
      version: 2,
    };
    const fake = api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'] }),
      routes: routes({
        'GET /api/v1/reports/schedules': { body: { mail_configured: true, items: [schedule] } },
        [`DELETE /api/v1/reports/schedules/${schedule.id}`]: { status: 204 },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('report-schedules'));
    fireEvent.click(await screen.findByTestId(`schedule-delete-${schedule.id}`));
    const asked = await screen.findByText(/Delete the schedule for/);
    expect(asked.textContent).toContain('Stock below minimum');
    expect(asked.textContent).toContain('The report stays.');
    expect(document.body.textContent).not.toContain('Delete the report');
    const confirm = screen
      .getAllByRole('button', { name: 'Delete' })
      .find((b) => b.closest('.ant-popover') !== null);
    if (confirm === undefined) throw new Error('no Delete in the confirm');
    fireEvent.click(confirm);
    await waitFor(() => {
      expect(fake.find('DELETE', `/api/v1/reports/schedules/${schedule.id}`)).toHaveLength(1);
    });
    expect(fake.find('DELETE', '/api/v1/reports/builtin:incidents_open_by_priority')).toHaveLength(
      0,
    );
  });

  it('a notice link opens the schedules list (/reports?schedules=open), and closing it drops the query', async () => {
    window.history.pushState({}, '', '/reports?schedules=open');
    api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'] }),
      routes: routes({
        'GET /api/v1/reports/schedules': { body: { mail_configured: true, items: [] } },
      }),
    });
    render(<App />);
    const drawer = await screen.findByRole('dialog');
    expect(drawer.textContent).toContain('Schedules');
    fireEvent.click(within(drawer).getByRole('button', { name: /close/i }));
    await waitFor(() => {
      expect(window.location.search).toBe('');
    });
  });

  it('QA WP-036 sweep: a schedule someone else changed first meets the conflict dialog; Keep mine pauses it', async () => {
    window.history.pushState({}, '', '/reports');
    const schedule = {
      id: '01900000-0000-7000-8000-00000000s001',
      owner_id: '01900000-0000-7000-8000-000000000101',
      title: 'Weekly open incidents',
      report_ref: 'builtin:incidents_open_by_priority',
      frequency: 'weekly',
      at_time: '07:00:00',
      time_zone: 'Asia/Riyadh',
      start_date: '2026-10-01',
      end_date: null,
      weekdays: [0],
      day_of_month: null,
      recipient_users: [],
      recipient_groups: [],
      format: 'xlsx',
      content: 'summary',
      message: null,
      status: 'active',
      paused_reason: null,
      next_run_at: '2026-11-02T04:00:00Z',
      last_run_at: '2026-10-26T04:00:00Z',
      last_result: 'attachment_too_large',
      last_sent: 0,
      last_failed: 3,
      version: 4,
    };
    let calls = 0;
    const fake = api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'] }),
      routes: routes({
        'GET /api/v1/reports/schedules': { body: { mail_configured: true, items: [schedule] } },
        [`POST /api/v1/reports/schedules/${schedule.id}/pause`]: () => {
          calls += 1;
          return calls === 1
            ? {
                status: 409,
                body: problem(409, 'version_conflict', {
                  params: { expected_version: 4, current_version: 5, changed_by: 'Sara Admin' },
                }),
              }
            : { body: { ...schedule, status: 'paused', version: 6 } };
        },
      }),
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('report-schedules'));
    fireEvent.click(await screen.findByTestId(`schedule-pause-${schedule.id}`));
    const dialog = await screen.findByText('Someone else changed this');
    expect(document.body.textContent).toContain('Sara Admin');
    fireEvent.click(
      within(dialog.closest<HTMLElement>('.ant-modal') ?? document.body).getByRole('button', {
        name: 'Keep my changes',
      }),
    );
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/reports/schedules/${schedule.id}/pause`)).toHaveLength(2);
    });
    const again = fake.find('POST', `/api/v1/reports/schedules/${schedule.id}/pause`)[1];
    expect(again?.headers.get('If-Match')).toBe('"5"');
  });

  it('QA WP-036 sweep: saving a report someone else saved first meets the conflict dialog', async () => {
    const saved = {
      id: '01900000-0000-7000-8000-00000000r001',
      name: 'My open by priority',
      description: null,
      folder_id: null,
      owner_id: '01900000-0000-7000-8000-000000000101',
      copied_from: null,
      can_edit: true,
      definition: BUILTIN.definition,
      updated_at: '2026-10-29T07:00:00Z',
      version: 2,
    };
    window.history.pushState({}, '', `/reports/${saved.id}`);
    const fake = api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'] }),
      routes: routes({
        [`GET /api/v1/reports/${saved.id}`]: { body: saved, headers: { ETag: '"2"' } },
        [`PATCH /api/v1/reports/${saved.id}`]: {
          status: 409,
          body: problem(409, 'version_conflict', {
            params: { expected_version: 2, current_version: 3, changed_by: 'Sara Admin' },
          }),
        },
      }),
    });
    render(<App />);
    const chartType = await screen.findByTestId('report-chart-type');
    fireEvent.mouseDown(chartType.querySelector('.ant-select-selector') ?? chartType);
    fireEvent.click(await screen.findByTitle('Bar'));
    fireEvent.click(await screen.findByTestId('report-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/reports/${saved.id}`)).toHaveLength(1);
    });
    expect(fake.find('PATCH', `/api/v1/reports/${saved.id}`)[0]?.headers.get('If-Match')).toBe(
      '"2"',
    );
    expect(await screen.findByText('Someone else changed this')).toBeDefined();
    expect(document.body.textContent).toContain('Sara Admin');
  });

  describe('viewer', () => {
    beforeEach(() => {
      window.history.pushState({}, '', '/reports/builtin/incidents_open_by_priority');
    });

    it('saving a schedule says the schedule was saved, not the button word "Save" (polish)', async () => {
      const group = '01900000-0000-7000-8000-0000000000g1';
      const fake = api({
        me: fakeSession({ roles: ['tenant_admin', 'technician'] }),
        routes: routes({
          'GET /api/v1/reports/schedules': { body: { mail_configured: true, items: [] } },
          'GET /api/v1/organization/groups': {
            body: [{ id: group, name: 'Service desk', disabled: false }],
          },
          'POST /api/v1/reports/schedules': { status: 201, body: { id: 'x' } },
        }),
      });
      render(<App />);
      const open = await screen.findByTestId('report-schedule');
      await waitFor(() => {
        expect(screen.getByTestId('report-schedule').hasAttribute('disabled')).toBe(false);
      });
      fireEvent.click(open);
      const dialog = await screen.findByRole('dialog');
      const groups = within(dialog).getByRole('combobox', { name: 'Groups' });
      fireEvent.mouseDown(groups);
      fireEvent.click(await screen.findByTitle('Service desk'));
      fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
      await waitFor(() => {
        expect(fake.find('POST', '/api/v1/reports/schedules')).toHaveLength(1);
      });
      expect(await screen.findByText('Schedule saved')).toBeTruthy();
    });

    it('offers Email only with the scheduling right, and disables it while mail is not set up (REQ-RPT-057)', async () => {
      api({ me: fakeSession(), routes: routes() });
      const { unmount } = render(<App />);
      await screen.findByTestId('report-table');
      expect(screen.queryByTestId('report-email')).toBeNull(); // a technician cannot send it
      unmount();
      api({
        me: fakeSession({ roles: ['tenant_admin', 'technician'] }),
        routes: routes({
          'GET /api/v1/reports/schedules': { body: { mail_configured: false, items: [] } },
        }),
      });
      render(<App />);
      await screen.findByTestId('report-email');
      // Re-read each time: once the reason is known, the button is wrapped for its tooltip.
      await waitFor(() => {
        expect(screen.getByTestId('report-email').hasAttribute('disabled')).toBe(true);
      });
      const button = screen.getByTestId('report-email');
      // REQ-RPT-055 AC2: disabled with the reason, translated, never silently.
      const why = button.closest('[data-testid="disabled-why"]');
      expect(why?.getAttribute('tabindex')).toBe('0'); // a keyboard reaches the reason too
      fireEvent.mouseOver(why ?? button);
      expect(
        await screen.findByText(
          'Outgoing e-mail is not set up, so reports cannot be sent on a schedule. Ask your administrator.',
        ),
      ).toBeTruthy();
    });

    it('shows labels, the filter in words and the total, and drills down to the records (REQ-RPT-037, REQ-RPT-050)', async () => {
      const incident = fakeIncident({ display_id: 'INC-8', subject: 'Printer down' });
      const fake = api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/incidents': {
            body: { ...EMPTY_LIST, items: [incident], estimated_total: 8, people: [] },
          },
        }),
      });
      render(<App />);
      expect((await screen.findByTestId('report-title')).textContent).toBe(
        'Open incidents by priority',
      );
      const table = await screen.findByTestId('report-table');
      expect(within(table).getByText('P1 – Critical')).toBeDefined();
      expect(table.textContent).not.toMatch(/\bp1\b|\bp3\b/);
      expect((await screen.findByTestId('report-total')).textContent).toBe('Incidents: 10');
      expect(screen.getByTestId('report-filter-words').textContent).toContain('State is one of');
      const run = fake.find('POST', '/api/v1/reports/run')[0];
      expect((run?.body as { definition: { entity: string } }).definition.entity).toBe('incident');

      fireEvent.click(within(table).getByText('P1 – Critical'));
      expect(await screen.findByText('Printer down')).toBeDefined();
      const drill = listCalls(fake, '/api/v1/incidents').at(-1);
      expect(JSON.parse(drill?.url.searchParams.get('filter') ?? 'null')).toEqual(
        RESULT.rows[0]?.drill,
      );
      expect(screen.getByTestId('report-drill-count').textContent).toBe('Records: 8');
    });

    it('VMQA-77: money reads as its code and amount, never a bare number or a symbol', async () => {
      api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/organization/settings': { body: { base_currency: 'PKR', version: 2 } },
          'POST /api/v1/reports/run': {
            body: {
              ...RESULT,
              measures: [
                { code: 'count', unit: 'count', better: 'neutral' },
                { code: 'count', unit: 'money', better: 'neutral' },
              ],
              rows: RESULT.rows.map((r, i) => ({
                ...r,
                values: [r.values[0], [391720, 1250.5][i]],
              })),
              totals: [10, 392970.5],
            },
          },
        }),
      });
      render(<App />);
      const table = await screen.findByTestId('report-table');
      await waitFor(() => {
        expect(table.textContent).toContain('PKR 391,720');
      });
      expect(table.textContent).toContain('PKR 1,251'); // PKR: no decimals (D-251 rule 2)
      expect(table.textContent).not.toContain('$');
      expect(table.textContent).not.toContain('391720'); // thousands separators
    });

    it('D-253: a money report says how many assets it leaves out, never a silent zero', async () => {
      api({
        me: fakeSession(),
        routes: routes({ 'POST /api/v1/reports/run': { body: { ...RESULT, unpriced: 3 } } }),
      });
      render(<App />);
      expect((await screen.findByTestId('report-unpriced')).textContent).toBe(
        '3 assets without a price are not included.',
      );
    });

    it('D-253: a report with nothing unpriced says nothing', async () => {
      api({
        me: fakeSession(),
        routes: routes({ 'POST /api/v1/reports/run': { body: { ...RESULT, unpriced: null } } }),
      });
      render(<App />);
      await screen.findByTestId('report-table');
      expect(screen.queryByTestId('report-unpriced')).toBeNull();
    });

    it('a change report drills down to the change list (WP-045d S4c, partial REQ-CHG-116 AC2)', async () => {
      const change = { ...fakeIncident({ display_id: 'CHG-4', subject: 'Core switch firmware' }) };
      const fake = api({
        me: fakeSession(),
        routes: routes({
          'POST /api/v1/reports/run': { body: { ...RESULT, list_path: 'changes' } },
          'GET /api/v1/changes': {
            body: { ...EMPTY_LIST, items: [change], estimated_total: 8, people: [] },
          },
        }),
      });
      render(<App />);
      const table = await screen.findByTestId('report-table');
      fireEvent.click(within(table).getByText('P1 – Critical'));
      const link = await screen.findByRole('link', { name: /Core switch firmware/ });
      expect(link.getAttribute('href')).toBe(`/changes/${change.id}`);
      const drill = listCalls(fake, '/api/v1/changes').at(-1);
      expect(JSON.parse(drill?.url.searchParams.get('filter') ?? 'null')).toEqual(
        RESULT.rows[0]?.drill,
      );
      expect(listCalls(fake, '/api/v1/incidents')).toHaveLength(0);
      expect(screen.getByTestId('report-drill-count').textContent).toBe('Records: 8');
    });

    it.each([
      ['releases', 'releases', 'REL-4'],
      ['problems', 'problems', 'PRB-4'],
      ['service-requests', 'requests', 'SR-4'],
      ['assets', 'assets', 'AST-4'],
    ])(
      'a %s report drills down to its own list (WP-058b S5b, REQ-REL-060)',
      async (listPath, route, displayId) => {
        // An asset row names itself and its tag; a work item its ID and subject.
        const row = {
          ...fakeIncident({ display_id: displayId, subject: 'Payroll 4.2' }),
          name: 'Payroll 4.2',
          tag: displayId,
        };
        const fake = api({
          me: fakeSession(),
          routes: routes({
            'POST /api/v1/reports/run': { body: { ...RESULT, list_path: listPath } },
            [`GET /api/v1/${listPath}`]: {
              body: { ...EMPTY_LIST, items: [row], estimated_total: 8, people: [] },
            },
          }),
        });
        render(<App />);
        const table = await screen.findByTestId('report-table');
        fireEvent.click(within(table).getByText('P1 – Critical'));
        const link = await screen.findByRole('link', { name: /Payroll 4\.2/ });
        expect(link.getAttribute('href')).toBe(`/${route}/${row.id}`);
        const drill = listCalls(fake, `/api/v1/${listPath}`).at(-1);
        expect(JSON.parse(drill?.url.searchParams.get('filter') ?? 'null')).toEqual(
          RESULT.rows[0]?.drill,
        );
        expect(listCalls(fake, '/api/v1/incidents')).toHaveLength(0);
      },
    );

    it('survey results name their values from the server and open nothing (lane C, D-195)', async () => {
      // Survey results carry no record: no row, chart or total is clickable, and nothing lists.
      const level = {
        field: 'survey_level',
        kind: 'reference',
        label_prefix: null,
        reference: 'survey_level',
        bucket: null,
      };
      const survey = {
        ...RESULT,
        entity: 'survey_response',
        list_path: 'survey_results',
        groups: [level],
        rows: [
          {
            keys: ['s1:5'],
            values: [8],
            drill: { field: 'survey_level', op: 'eq', value: 's1:5' },
          },
        ],
        totals: [8],
        names: { survey_level: { 's1:5': 'After-visit survey · Very satisfied' } },
      };
      const fake = api({
        me: fakeSession(),
        routes: routes({
          'POST /api/v1/reports/run': { body: survey },
          'GET /api/v1/realtime/lists/survey_results': { body: { channels: [] } },
        }),
      });
      render(<App />);
      const table = await screen.findByTestId('report-table');
      const cell = within(table).getByText('After-visit survey · Very satisfied');
      expect(cell.closest('tr')?.getAttribute('tabindex')).toBeNull();
      fireEvent.click(cell);
      expect(screen.queryByTestId('report-drill-count')).toBeNull();
      expect(listCalls(fake, '/api/v1/incidents')).toHaveLength(0);
    });

    it('REQ-ADM-075 AC1: a new survey answer refreshes the open results report live', async () => {
      // The results list is the survey report (lane A, 2026-12-16): the server publishes each
      // answer on the tenant's survey results channel; the open report runs again, no reload.
      const channel = 't:demo:queue:survey_results';
      const realtime = scriptedRealtime();
      setDefaultClientFactory(realtime.factory);
      try {
        const survey = {
          ...RESULT,
          entity: 'survey_response',
          list_path: 'survey_results',
          rows: [{ keys: ['p1'], values: [8], drill: { field: 'survey', op: 'eq', value: 's1' } }],
          totals: [8],
        };
        const fake = api({
          me: fakeSession(),
          routes: routes({
            'POST /api/v1/reports/run': { body: survey },
            'GET /api/v1/realtime/lists/survey_results': { body: { channels: [channel] } },
          }),
        });
        render(<App />);
        await screen.findByTestId('report-table');
        await waitFor(() => {
          expect(realtime.channels()).toContain(channel);
        });
        const before = fake.find('POST', '/api/v1/reports/run').length;
        act(() => {
          realtime.publish(channel, { type: 'work_items.survey_answered', ids: [] });
        });
        await waitFor(() => {
          expect(fake.find('POST', '/api/v1/reports/run').length).toBeGreaterThan(before);
        });
      } finally {
        setDefaultClientFactory(inertClientFactory);
      }
    });

    it('a stock report refreshes when stock moves (lane A find, 29 Dec)', async () => {
      // Stock reports follow the consumables' live list: a stock movement (the consumable's ID
      // only) reaches it and the open report runs again, no reload.
      const channel = 't:demo:queue:consumables';
      const realtime = scriptedRealtime();
      setDefaultClientFactory(realtime.factory);
      try {
        const stock = {
          ...RESULT,
          entity: 'consumable_stock',
          list_path: 'consumables',
          rows: [
            { keys: ['p1'], values: [8], drill: { field: 'product_id', op: 'eq', value: 'p1' } },
          ],
          totals: [8],
        };
        const fake = api({
          me: fakeSession(),
          routes: routes({
            'POST /api/v1/reports/run': { body: stock },
            'GET /api/v1/realtime/lists/consumables': { body: { channels: [channel] } },
          }),
        });
        render(<App />);
        await screen.findByTestId('report-table');
        await waitFor(() => {
          expect(realtime.channels()).toContain(channel);
        });
        const before = fake.find('POST', '/api/v1/reports/run').length;
        act(() => {
          realtime.publish(channel, { type: 'assets.consumables_changed', ids: ['c1'] });
        });
        await waitFor(() => {
          expect(fake.find('POST', '/api/v1/reports/run').length).toBeGreaterThan(before);
        });
      } finally {
        setDefaultClientFactory(inertClientFactory);
      }
    });

    it('a CMDB report drills down to the CI list with the row filter (lane B find, 12-28)', async () => {
      const ci = { ...fakeIncident({ display_id: 'CI-4', subject: '' }), name: 'Core switch' };
      const fake = api({
        me: fakeSession(),
        routes: routes({
          'POST /api/v1/reports/run': { body: { ...RESULT, list_path: 'cmdb' } },
          'GET /api/v1/cmdb/cis': {
            body: { ...EMPTY_LIST, items: [ci], estimated_total: 8 },
          },
        }),
      });
      render(<App />);
      const table = await screen.findByTestId('report-table');
      fireEvent.click(within(table).getByText('P1 – Critical'));
      const link = await screen.findByRole('link', { name: /Core switch/ });
      expect(link.getAttribute('href')).toBe(`/cmdb/${ci.id}`);
      const drill = listCalls(fake, '/api/v1/cmdb/cis').at(-1);
      expect(JSON.parse(drill?.url.searchParams.get('filter') ?? 'null')).toEqual(
        RESULT.rows[0]?.drill,
      );
      expect(listCalls(fake, '/api/v1/incidents')).toHaveLength(0);
    });

    it('a list the drawer cannot open says so and never opens incidents', async () => {
      const fake = api({
        me: fakeSession(),
        routes: routes({
          'POST /api/v1/reports/run': {
            body: { ...RESULT, list_path: 'some/other-list' },
          },
        }),
      });
      render(<App />);
      const table = await screen.findByTestId('report-table');
      fireEvent.click(within(table).getByText('P1 – Critical'));
      expect((await screen.findByTestId('report-drill-unavailable')).textContent).toBe(
        'These records cannot be listed from this chart yet.',
      );
      expect(listCalls(fake, '/api/v1/incidents')).toHaveLength(0);
    });

    it('an asset money bucket says it cannot list yet, never a failed request', async () => {
      const money = {
        ...RESULT,
        list_path: 'assets',
        rows: RESULT.rows.map((row) => ({
          ...row,
          drill: { field: 'book_value', op: 'between', value: [0, 1000] },
        })),
      };
      const fake = api({
        me: fakeSession(),
        routes: routes({ 'POST /api/v1/reports/run': { body: money } }),
      });
      render(<App />);
      const table = await screen.findByTestId('report-table');
      fireEvent.click(within(table).getByText('P1 – Critical'));
      expect((await screen.findByTestId('report-drill-unavailable')).textContent).toBe(
        'These records cannot be listed from this chart yet.',
      );
      expect(fake.find('GET', '/api/v1/assets')).toHaveLength(0);
    });

    // partial REQ-CHG-011: covers criteria 2; missing: AC1 disabled reason not offered but still
    //   shown on old changes not tested; AC2 only that the report builder offers 'Reason for
    //   change' as a grouping (mocked API); no backend run grouping changes by reason
    it('QA 2026-11-12 F-02: a change report groups by its own fields, by name', async () => {
      const riskGroup = { ...PRIORITY_GROUP, field: 'risk', label_prefix: 'risk_level' };
      const byRisk = {
        ...BUILTIN,
        code: 'changes_by_risk',
        folder: 'changes',
        definition: {
          ...BUILTIN.definition,
          entity: 'change',
          group_by: [{ field: 'risk', bucket: null }],
        },
      };
      window.history.pushState({}, '', '/reports/builtin/changes_by_risk');
      api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/reports/library': {
            body: { builtin: [byRisk], folders: [], reports: [], favourites: [] },
          },
          'GET /api/v1/reports/entities/change': {
            body: {
              ...ENTITY,
              entity: 'change',
              list_path: 'changes',
              fields: [
                ...ENTITY.fields,
                { name: 'risk', type: 'enum', values: [], multiple: false, dimension: riskGroup },
                {
                  name: 'change_reason',
                  type: 'enum',
                  values: [],
                  multiple: false,
                  dimension: { ...riskGroup, field: 'change_reason', kind: 'admin_code' },
                },
              ],
            },
          },
          'POST /api/v1/reports/run': {
            body: {
              ...RESULT,
              entity: 'change',
              list_path: 'changes',
              groups: [riskGroup],
              rows: [{ keys: ['high'], values: [3], drill: OPEN }],
              totals: [3],
            },
          },
        }),
      });
      render(<App />);
      const group = await screen.findByTestId('report-group');
      await waitFor(() => {
        expect(group.textContent).toContain('Risk');
      });
      expect(group.textContent).not.toMatch(/\brisk\b/);
      fireEvent.mouseDown(group.querySelector('.ant-select-selector') ?? group);
      expect(await screen.findByTitle('Reason for change')).toBeDefined();
    });

    it('VMQA-88: an asset built-in as the server sends it enables Schedule, Email and Add to dashboard', async () => {
      // The server's shape: no filter (null), its defaults spelled out, keys in its own order.
      const byType = {
        code: BUILTIN.code,
        folder: 'assets',
        definition: {
          entity: 'asset',
          schema_version: 1,
          chart: 'bar',
          group_by: [{ bucket: null, field: 'product_type_id' }],
          filter: null,
          measures: ['count'],
          order: 'value_desc',
          limit: null,
          percent: false,
          columns: null,
          sort: [],
          flow: null,
        },
      };
      window.history.pushState({}, '', `/reports/builtin/${BUILTIN.code}`);
      api({
        me: fakeSession({ roles: ['tenant_admin', 'technician'] }), // may schedule and e-mail
        routes: routes({
          'GET /api/v1/reports/library': {
            body: { builtin: [byType], folders: [], reports: [], favourites: [] },
          },
          'GET /api/v1/reports/entities/asset': {
            body: {
              ...ENTITY,
              entity: 'asset',
              list_path: 'assets',
              fields: [
                {
                  name: 'product_type_id',
                  type: 'uuid',
                  values: [],
                  multiple: false,
                  dimension: { ...PRIORITY_GROUP, field: 'product_type_id', kind: 'reference' },
                },
              ],
            },
          },
          'POST /api/v1/reports/run': {
            body: { ...RESULT, entity: 'asset', list_path: 'assets', rows: [], totals: [0] },
          },
        }),
      });
      render(<App />);
      // Re-read each time: a button is wrapped for its tooltip once its state is known.
      for (const id of ['report-schedule', 'report-email', 'report-add-to-dashboard']) {
        await screen.findByTestId(id);
        await waitFor(() => {
          expect(screen.getByTestId(id).hasAttribute('disabled'), id).toBe(false);
        });
      }
    });

    it('VMQA-76: an asset report groups by product type by name, and the picker offers its fields', async () => {
      const typeGroup = {
        ...PRIORITY_GROUP,
        field: 'product_type_id',
        kind: 'reference',
        label_prefix: null,
      };
      const byType = {
        ...BUILTIN,
        code: 'assets_by_product_type',
        folder: 'assets',
        definition: {
          ...BUILTIN.definition,
          entity: 'asset',
          group_by: [{ field: 'product_type_id', bucket: null }],
        },
      };
      window.history.pushState({}, '', '/reports/builtin/assets_by_product_type');
      api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/reports/library': {
            body: { builtin: [byType], folders: [], reports: [], favourites: [] },
          },
          'GET /api/v1/reports/entities/asset': {
            body: {
              ...ENTITY,
              entity: 'asset',
              list_path: 'assets',
              fields: [
                {
                  name: 'product_type_id',
                  type: 'uuid',
                  values: [],
                  multiple: false,
                  dimension: typeGroup,
                },
                {
                  name: 'site_id',
                  type: 'uuid',
                  values: [],
                  multiple: false,
                  dimension: { ...typeGroup, field: 'site_id' },
                },
              ],
            },
          },
          'POST /api/v1/reports/run': {
            body: {
              ...RESULT,
              entity: 'asset',
              list_path: 'assets',
              groups: [typeGroup],
              rows: [],
              totals: [0],
            },
          },
        }),
      });
      render(<App />);
      const group = await screen.findByTestId('report-group');
      await waitFor(() => {
        expect(group.textContent).toContain('Product type');
      });
      expect(group.textContent).not.toContain('product_type_id');
      fireEvent.mouseDown(group.querySelector('.ant-select-selector') ?? group);
      expect(await screen.findByTitle('Site')).toBeDefined(); // the asset's own fields are offered
    });

    it('VMQA-76: a saved grouping by a field with no label reads as unknown, never its code', async () => {
      // A saved grouping the picker no longer offers (and no label names): the fixture's own
      // report, grouped by a field that does not exist any more.
      const old = {
        ...BUILTIN,
        definition: { ...BUILTIN.definition, group_by: [{ field: 'retired_field', bucket: null }] },
      };
      window.history.pushState({}, '', `/reports/builtin/${BUILTIN.code}`);
      api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/reports/library': {
            body: { builtin: [old], folders: [], reports: [], favourites: [] },
          },
        }),
      });
      render(<App />);
      const group = await screen.findByTestId('report-group');
      await waitFor(() => {
        expect(group.textContent).toContain('Unknown value');
      });
      expect(group.textContent).not.toContain('retired_field');
    });

    it('exports to a file in the background and lists my exports (REQ-RPT-058)', async () => {
      const ready = {
        id: '01900000-0000-7000-8000-00000000e001',
        title: 'Open incidents by priority',
        format: 'xlsx',
        content: 'summary',
        status: 'ready',
        problem: null,
        row_count: 2,
        size_bytes: 1200,
        created_at: '2026-10-28T09:00:00Z',
        expires_at: '2026-11-04T09:00:00Z',
      };
      const failed = {
        ...ready,
        id: '01900000-0000-7000-8000-00000000e002',
        format: 'pdf',
        status: 'failed',
        problem: 'pdf_not_available',
        row_count: null,
      };
      const fake = api({
        me: fakeSession(),
        routes: routes({
          'POST /api/v1/reports/exports': { status: 202, body: { ...ready, status: 'running' } },
          'GET /api/v1/reports/exports': { body: [ready, failed] },
        }),
      });
      render(<App />);
      await screen.findByTestId('report-table');
      fireEvent.click(screen.getByTestId('report-export'));
      fireEvent.click(await screen.findByText('CSV'));
      fireEvent.click(screen.getByText('Every record behind it'));
      fireEvent.click(screen.getByRole('button', { name: 'Export' }));
      await waitFor(() => {
        expect(fake.find('POST', '/api/v1/reports/exports')).toHaveLength(1);
      });
      const body = fake.find('POST', '/api/v1/reports/exports')[0]?.body as {
        format: string;
        content: string;
        title: string;
        language: string;
      };
      expect(body).toMatchObject({
        format: 'csv',
        content: 'records',
        title: 'Open incidents by priority',
        language: 'en',
      });
      fireEvent.click(screen.getByTestId('report-my-exports'));
      const link = await screen.findByTestId(`report-export-download-${ready.id}`);
      expect(link.getAttribute('href')).toBe(`/api/v1/reports/exports/${ready.id}/file`);
      expect(screen.getByTestId(`report-export-status-${failed.id}`).textContent).toBe('Failed');
      expect(screen.getByText('PDF export is not available on this server.')).toBeDefined();
      expect(document.body.textContent).not.toMatch(/pdf_not_available/);
    });

    it('QA10-P4-25: without PDF here, Export says why it is missing', async () => {
      api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/reports/export-formats': { body: { formats: ['xlsx', 'csv'] } },
        }),
      });
      render(<App />);
      await screen.findByTestId('report-table');
      fireEvent.click(screen.getByTestId('report-export'));
      expect(await screen.findByText('PDF export is not available on this server.')).toBeDefined();
      expect(screen.queryByText('PDF')).toBeNull();
    });

    it('does not run while a condition has no value, and says why (REQ-RPT-029 AC2)', async () => {
      const fake = api({ me: fakeSession(), routes: routes() });
      render(<App />);
      await screen.findByTestId('report-table');
      const before = fake.find('POST', '/api/v1/reports/run').length;
      fireEvent.click(screen.getByTestId('report-bar-filters'));
      fireEvent.click(await screen.findByTestId('report-filter-add'));
      expect(await screen.findByTestId('report-cannot-run')).toBeDefined();
      expect(screen.getByTestId('report-save-copy').hasAttribute('disabled')).toBe(true);
      await new Promise((resolve) => setTimeout(resolve, 600));
      expect(fake.find('POST', '/api/v1/reports/run').length).toBe(before);
    });
  });

  // --- QA WP-035 (~/Desktop/qa-wp035/QA-REPORT.md): one test per finding ------------------------
  describe('QA WP-035', () => {
    const GROUP_A = '01900000-0000-7000-8000-0000000000a1';
    const GROUP_B = '01900000-0000-7000-8000-0000000000b2';
    const ARABIC = fakeSession({ locale: 'ar' });
    const withFilter = (filter: unknown, chart = 'table') =>
      routes({
        'GET /api/v1/reports/library': {
          body: {
            builtin: [{ ...BUILTIN, definition: { ...BUILTIN.definition, filter, chart } }],
            folders: [],
            reports: [],
            favourites: [],
          },
        },
        'GET /api/v1/organization/groups': {
          body: [
            { id: GROUP_A, name: 'Network', version: 1 },
            { id: GROUP_B, name: 'Desktop', version: 1 },
          ],
        },
        'GET /api/v1/reports/entities/incident': {
          body: {
            ...ENTITY,
            fields: [
              ...ENTITY.fields,
              {
                name: 'group_id',
                type: 'uuid',
                values: [],
                multiple: false,
                dimension: {
                  ...PRIORITY_GROUP,
                  field: 'group_id',
                  kind: 'reference',
                  label_prefix: null,
                  reference: 'group',
                },
              },
            ],
          },
        },
      });

    beforeEach(() => {
      window.history.pushState({}, '', '/reports/builtin/incidents_open_by_priority');
    });

    it("BUG-05: lists in the filter words use the language's own joining words, and names, never ids", async () => {
      api({
        me: ARABIC,
        routes: withFilter({
          and: [OPEN, { field: 'group_id', op: 'in', value: [GROUP_A, GROUP_B] }],
        }),
      });
      render(<App />);
      const words = await screen.findByTestId('report-filter-words');
      await waitFor(() => {
        expect(words.textContent).toContain('Network');
      });
      const text = words.textContent;
      expect(text).not.toContain(', ');
      expect(text).toContain(' أو '); // "is one of": A or B
      expect(text).toContain('Desktop');
      expect(text).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}/);
    });

    it('D-199: says when anonymous survey groups or the totals are withheld, never otherwise', async () => {
      const withheld = {
        ...RESULT,
        rows: [RESULT.rows[0]],
        totals: [null],
        minimum_group: 5,
        withheld_groups: 1,
        totals_withheld: true,
      };
      api({ routes: routes({ 'POST /api/v1/reports/run': { body: withheld } }) });
      render(<App />);
      const note = await screen.findByTestId('report-withheld');
      expect(note.textContent).toContain('at least');
      expect(note.textContent).toContain('5');
      restore();
      cleanup();
      api({ me: ARABIC, routes: routes({ 'POST /api/v1/reports/run': { body: withheld } }) });
      render(<App />);
      const arabic = await screen.findByTestId('report-withheld');
      expect(arabic.textContent).toContain('\u20685\u2069'); // the number isolated in RTL text
      restore();
      cleanup();
      api({ routes: routes() });
      render(<App />);
      await screen.findByTestId('report-total');
      expect(screen.queryByTestId('report-withheld')).toBeNull();
    });

    it('REQ-RPT-031 AC3: a top-N table shows what the rest add up to as Others', async () => {
      api({
        routes: routes({
          'POST /api/v1/reports/run': {
            body: { ...RESULT, totals: [13], truncated: true, others: [3] },
          },
        }),
      });
      render(<App />);
      const table = await screen.findByTestId('report-table');
      const others = within(table).getByTestId('report-others');
      expect(others.textContent).toContain('Others');
      expect(others.textContent).toContain('3');
    });

    it('REQ-RPT-028: says when empty periods were filled only up to the cap, never otherwise', async () => {
      api({
        routes: routes({
          'POST /api/v1/reports/run': { body: { ...RESULT, periods_capped: true } },
        }),
      });
      render(<App />);
      const note = await screen.findByTestId('report-periods-capped');
      expect(note.textContent).toContain('400');
      expect(note.textContent).toContain('zero');
      restore();
      cleanup();
      api({ routes: routes() });
      render(<App />);
      await screen.findByTestId('report-total');
      expect(screen.queryByTestId('report-periods-capped')).toBeNull();
    });

    describe('RPT-033: the matrix (S4a)', () => {
      const STATE_GROUP = {
        ...PRIORITY_GROUP,
        field: 'status_category',
        label_prefix: 'status_category',
      };
      const cellDrill = {
        and: [
          OPEN,
          { field: 'priority', op: 'eq', value: 'p1' },
          { field: 'status_category', op: 'eq', value: 'open' },
        ],
      };
      const MATRIX = {
        ...RESULT,
        groups: [PRIORITY_GROUP, STATE_GROUP],
        rows: [
          { keys: ['p1', 'open'], values: [5], drill: cellDrill },
          { keys: ['p3', 'paused'], values: [2], drill: null },
        ],
        totals: [7],
        subtotals: [
          { keys: ['p1'], values: [5], drill: null },
          { keys: ['p3'], values: [2], drill: null },
        ],
        column_totals: [
          { keys: ['open'], values: [5], drill: null },
          { keys: ['paused'], values: [2], drill: null },
        ],
        matrix_rows: ['p1', 'p3'],
        matrix_columns: ['open', 'paused'],
        matrix_empty: [0],
      };
      const matrixRoutes = (
        body: unknown,
        groupBy: unknown[] = [
          { field: 'priority', bucket: null },
          { field: 'status_category', bucket: null },
        ],
        extra: Record<string, unknown> = {},
      ) =>
        routes({
          'GET /api/v1/reports/library': {
            body: {
              builtin: [
                {
                  ...BUILTIN,
                  definition: {
                    ...BUILTIN.definition,
                    group_by: groupBy,
                    chart: 'matrix',
                    order: 'key',
                  },
                },
              ],
              folders: [],
              reports: [],
              favourites: [],
            },
          },
          'POST /api/v1/reports/run': { body },
          'GET /api/v1/incidents': { body: { ...EMPTY_LIST, estimated_total: 5, people: [] } },
          ...extra,
        });

      it('rows by the first grouping, columns by the second, totals both ways; a cell opens its records', async () => {
        const fake = api({ routes: matrixRoutes(MATRIX) });
        render(<App />);
        const grid = await screen.findByTestId('report-matrix');
        expect(within(grid).getByText('P1 – Critical')).toBeDefined();
        expect(grid.textContent).not.toMatch(/\bp1\b|\bpaused\b/);
        const cells = within(grid).getAllByTestId('matrix-cell-0');
        expect(cells.map((c) => c.textContent)).toEqual(['5', '0']); // p3 has no open ones: 0
        expect(within(grid).getByTestId('matrix-grand-total').textContent).toBe('7');
        expect(within(grid).getByTestId('matrix-column-totals').textContent).toContain('5');
        expect(screen.queryByTestId('report-view')).toBeNull(); // no chart to switch to
        const first = cells[0];
        if (first === undefined) throw new Error('no first cell');
        fireEvent.click(first);
        await screen.findByTestId('report-drill');
        const drill = listCalls(fake, '/api/v1/incidents').at(-1);
        expect(JSON.parse(drill?.url.searchParams.get('filter') ?? 'null')).toEqual(cellDrill);
      });

      it('D-199: a withheld cell leaves every total blank, and an empty cell blank, never 0', async () => {
        const withheld = {
          ...MATRIX,
          rows: [MATRIX.rows[0]],
          totals: [null],
          subtotals: [],
          column_totals: [],
          minimum_group: 5,
          withheld_groups: 1,
          totals_withheld: true,
          matrix_empty: [null],
        };
        api({ routes: matrixRoutes(withheld) });
        render(<App />);
        const grid = await screen.findByTestId('report-matrix');
        const blank = within(grid).getByTestId('matrix-grand-total').textContent;
        expect(blank).not.toMatch(/\d/);
        for (const total of within(grid).getAllByTestId('matrix-row-total')) {
          expect(total.textContent).not.toMatch(/\d/);
        }
        // p3 × open: not returned on anonymous results, so it may be withheld: never "0".
        expect(within(grid).getAllByTestId('matrix-cell-0')[1]?.textContent).not.toBe('0');
        expect(screen.getByTestId('report-withheld')).toBeDefined();
      });

      it('S4b: weekdays by hours, named; a cell opens its own records by its keys; totals open nothing', async () => {
        const CREATED = {
          ...PRIORITY_GROUP,
          field: 'created_at',
          kind: 'datetime',
          label_prefix: null,
        };
        const heat = {
          ...RESULT,
          drill_by_cell: true, // the server's word: rows drill by their cell
          groups: [
            { ...CREATED, bucket: 'day_of_week' },
            { ...CREATED, bucket: 'hour_of_day' },
          ],
          rows: [{ keys: [3, 9], values: [4], drill: null }],
          totals: [4],
          subtotals: [{ keys: [3], values: [4], drill: null }],
          column_totals: [{ keys: [9], values: [4], drill: null }],
          matrix_rows: [1, 2, 3, 4, 5, 6, 7],
          matrix_columns: [9, 10],
          matrix_empty: [0],
        };
        const fake = api({
          routes: matrixRoutes(
            heat,
            [
              { field: 'created_at', bucket: 'day_of_week' },
              { field: 'created_at', bucket: 'hour_of_day' },
            ],
            {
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
            },
          ),
        });
        render(<App />);
        const grid = await screen.findByTestId('report-matrix');
        expect(within(grid).getByText('Wednesday')).toBeDefined(); // ISO 3, by the browser
        expect(grid.textContent).toContain('By day of the week / By hour of the day');
        expect(grid.textContent).toMatch(/9:00/);
        expect(within(grid).getByTestId('matrix-grand-total').tagName).not.toBe('A');
        const wednesday = within(grid).getAllByTestId('matrix-cell-0')[2];
        if (wednesday === undefined) throw new Error('no Wednesday cell');
        fireEvent.click(wednesday);
        await screen.findByText('INC-7');
        const asked = fake.find('POST', '/api/v1/reports/records').at(-1);
        expect((asked?.body as { cell: unknown }).cell).toEqual([3, 9]);
        expect(listCalls(fake, '/api/v1/incidents')).toHaveLength(0); // never the list
      });
    });

    describe('REQ-RPT-039: live preview and why saving waits (S5)', () => {
      it('a run the builder has moved past is cancelled, never left running', async () => {
        let first = true;
        const fake = api({
          routes: routes({
            'POST /api/v1/reports/run': async () => {
              if (first) {
                first = false;
                return { body: RESULT };
              }
              // The second run (the chart changed) is slow, longer than the builder's 400 ms pause:
              // the third (changed again) supersedes it while it runs.
              await new Promise((resolve) => setTimeout(resolve, 3000));
              return { body: RESULT };
            },
          }),
        });
        render(<App />);
        await screen.findByTestId('report-table');
        const chartType = screen.getByTestId('report-chart-type');
        fireEvent.mouseDown(chartType.querySelector('.ant-select-selector') ?? chartType);
        fireEvent.click(await screen.findByTitle('Bar'));
        await waitFor(() => {
          expect(fake.find('POST', '/api/v1/reports/run')).toHaveLength(2);
        });
        fireEvent.mouseDown(chartType.querySelector('.ant-select-selector') ?? chartType);
        fireEvent.click(await screen.findByTitle('Line'));
        await waitFor(() => {
          expect(fake.find('POST', '/api/v1/reports/run')).toHaveLength(3);
        });
        await waitFor(() => {
          expect(fake.find('POST', '/api/v1/reports/run')[1]?.signal.aborted).toBe(true);
        });
      });

      it("a definition the server refuses can't be saved, and the page says why in words", async () => {
        api({
          routes: routes({
            'POST /api/v1/reports/run': {
              status: 422,
              body: problem(422, 'invalid_report', {
                errors: [
                  {
                    field: 'group_by',
                    code: 'matrix_needs_two_groupings',
                    message_key: 'errors.field.matrix_needs_two_groupings',
                    params: {},
                  },
                ],
              }),
            },
          }),
        });
        render(<App />);
        const why = await screen.findByTestId('report-save-blocked');
        expect(why.textContent).toContain("This report can't be saved yet");
        expect(why.textContent).toContain('A matrix needs two groupings');
        const save = screen.getByTestId('report-save-copy');
        expect(save.hasAttribute('disabled')).toBe(true);
        expect(save.getAttribute('aria-describedby')).toBe('report-save-blocked');
      });

      it('a slow or busy run never blocks saving; a missing right says so', async () => {
        api({
          routes: routes({
            'POST /api/v1/reports/run': {
              status: 422,
              body: problem(422, 'report_timeout', { params: { seconds: 30 } }),
            },
          }),
        });
        render(<App />);
        await screen.findByTestId('report-save-copy');
        await waitFor(() => {
          expect(screen.queryByTestId('report-save-blocked')).toBeNull();
        });
        restore();
        cleanup();
        const noCreate = fakePermissions('technician').filter((g) => g.key !== 'reports.create');
        api({ me: fakeSession({}, { permissions: noCreate }), routes: routes() });
        render(<App />);
        const why = await screen.findByTestId('report-save-blocked');
        expect(why.textContent).toContain('permission to create reports');
      });
    });

    it('BUG-04: values inside Arabic text are isolated, so numbers keep their place', async () => {
      api({ me: ARABIC, routes: routes() });
      render(<App />);
      const total = await screen.findByTestId('report-total');
      await waitFor(() => {
        expect(total.textContent).toContain('\u206810\u2069');
      });
    });

    it('BUG-02: the chart states its text direction explicitly', async () => {
      api({ me: ARABIC, routes: withFilter(OPEN, 'bar') });
      render(<App />);
      await screen.findByTestId('report-result');
      const chart = await waitFor(() => {
        // The chart itself (an application region since REQ-DSH-047, as it is reached by keyboard).
        const found = document.querySelector('[data-testid="report-result"] [data-testid="chart"]');
        expect(found).not.toBeNull();
        return found;
      });
      expect(chart?.getAttribute('dir')).toBe('rtl');
    });

    it('R5-UX-3: the numbers as a table open from a button that names the table, kept in the page', async () => {
      api({ me: fakeSession(), routes: { ...withFilter(OPEN, 'bar') } });
      render(<App />);
      const toggle = await screen.findByTestId('report-data-table-toggle');
      expect(toggle.tagName).toBe('BUTTON'); // a real control, not a bare <summary> triangle
      expect(document.querySelector('details')).toBeNull();
      const table = screen.getByTestId('report-data-table');
      expect(toggle.getAttribute('aria-controls')).toBe(table.id);
      expect(toggle.getAttribute('aria-expanded')).toBe('false');
      expect(table.hidden).toBe(true);
      expect(table.querySelector('table')).not.toBeNull(); // in the page, right after the chart
      fireEvent.click(toggle);
      expect(toggle.getAttribute('aria-expanded')).toBe('true');
      expect(table.hidden).toBe(false);
    });

    it('QA 12-14 R4-20: a chart with no value at all says so, never a made-up axis', async () => {
      api({
        me: fakeSession(),
        routes: {
          ...withFilter(OPEN, 'bar'),
          'POST /api/v1/reports/run': {
            body: {
              ...RESULT,
              rows: RESULT.rows.map((row) => ({ ...row, values: [null] })),
              totals: [null],
            },
          },
        },
      });
      render(<App />);
      const empty = await screen.findByTestId('report-chart-empty');
      expect(empty.textContent).toContain('Nothing to show yet');
      expect(
        document.querySelector('[data-testid="report-result"] [data-testid="chart"]'),
      ).toBeNull();
    });

    it('BUG-07: every option shows its whole label, in every list of the product', async () => {
      api({ me: fakeSession(), routes: routes() });
      render(<App />);
      await screen.findByTestId('report-table');
      const chartType = screen.getByTestId('report-chart-type');
      fireEvent.mouseDown(chartType.querySelector('.ant-select-selector') ?? chartType);
      const option = await screen.findByTitle('Stacked bar');
      const content = option.querySelector('.ant-select-item-option-content') ?? option;
      // One rule for the whole product (AppearanceProvider), not a prop per list: lists grow to
      // fit (dropdownFit), text wraps between words only, and a single word too long for the
      // list ends in an ellipsis with the whole label as the option's tooltip (2026-10-28).
      expect(getComputedStyle(content).whiteSpace).toBe('normal');
      expect(getComputedStyle(content).wordBreak).toBe('normal');
      expect(getComputedStyle(content).overflowWrap).toBe('normal');
      expect(getComputedStyle(content).textOverflow).toBe('ellipsis');
      expect(option.getAttribute('title')).toBe('Stacked bar');
    });

    it('REQ-RPT-040 AC1: adds the report to a chosen dashboard, at the bottom', async () => {
      const board = { ref: 'b0000000-0000-7000-8000-000000000001', name: 'Team board' };
      const fake = api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/dashboards': {
            body: {
              items: [
                { ...board, can_edit: true },
                { ref: 'builtin:service_desk', name: 'Service desk', can_edit: false },
                { ref: 'b0000000-0000-7000-8000-000000000002', name: 'Theirs', can_edit: false },
              ],
              favourites: [],
              home: 'builtin:service_desk',
            },
          },
          [`POST /api/v1/dashboards/${board.ref}/widgets`]: {
            status: 201,
            body: { dashboard: { ...board, version: 4 }, widget: { id: 'report-1' } },
          },
        }),
      });
      render(<App />);
      await screen.findByTestId('report-table');
      fireEvent.click(screen.getByTestId('report-add-to-dashboard'));
      const target = await screen.findByTestId('add-to-dashboard-target');
      fireEvent.mouseDown(target.querySelector('.ant-select-selector') ?? target);
      // Only dashboards you may change are offered: never a built-in or someone else's.
      expect(await screen.findAllByTitle('Team board')).not.toHaveLength(0);
      expect(screen.queryByTitle('Service desk')).toBeNull();
      expect(screen.queryByTitle('Theirs')).toBeNull();
      fireEvent.click(screen.getAllByTitle('Team board').at(-1) ?? target);
      fireEvent.click(screen.getByRole('button', { name: 'Add' }));
      expect(await screen.findByTestId('added-to-dashboard')).toBeDefined();
      const sent = fake.find('POST', `/api/v1/dashboards/${board.ref}/widgets`)[0];
      expect(sent?.body).toEqual({
        report_ref: 'builtin:incidents_open_by_priority',
        title: 'Open incidents by priority',
        size: 'm',
      });
    });

    it('REQ-RPT-040: unsaved changes block adding to a dashboard, and AC2 leaving asks first', async () => {
      api({ me: fakeSession(), routes: routes() });
      render(<App />);
      await screen.findByTestId('report-table');
      expect(screen.getByTestId('report-add-to-dashboard').hasAttribute('disabled')).toBe(false);
      const grouping = screen.getByTestId('report-group');
      fireEvent.mouseDown(grouping.querySelector('.ant-select-selector') ?? grouping);
      const options = await screen.findAllByTitle('State');
      fireEvent.click(options[options.length - 1] ?? grouping);
      await screen.findByTestId('report-modified');
      // A dashboard shows the saved report: changes on screen must be saved first.
      expect(screen.getByTestId('report-add-to-dashboard').hasAttribute('disabled')).toBe(true);

      // Back to the reports list, inside the app (the breadcrumb).
      const away = document.querySelector<HTMLAnchorElement>('a[href="/reports"]');
      expect(away).not.toBeNull();
      fireEvent.click(away ?? document.body);
      // Wait for the confirm dialog itself, not for text with the default 1 s: on a loaded CI
      // runner the modal can mount later (#964's queue run, 2026-12-15).
      const ask = await screen.findByRole('dialog', {}, { timeout: 10_000 });
      expect(within(ask).getAllByText('Leave without saving?')).not.toHaveLength(0);
      fireEvent.click(within(ask).getByRole('button', { name: 'Stay' }));
      // Stayed: the report and its changes are still on screen.
      expect(window.location.pathname).toBe('/reports/builtin/incidents_open_by_priority');
      expect(screen.getByTestId('report-modified')).toBeDefined();
    });

    it('BUG-08: a changed built-in report says so, with Reset and Save as my report', async () => {
      api({ me: fakeSession(), routes: routes() });
      render(<App />);
      await screen.findByTestId('report-table');
      expect(screen.queryByTestId('report-modified')).toBeNull();
      const grouping = screen.getByTestId('report-group');
      fireEvent.mouseDown(grouping.querySelector('.ant-select-selector') ?? grouping);
      const options = await screen.findAllByTitle('State');
      fireEvent.click(options[options.length - 1] ?? grouping);
      const notice = await screen.findByTestId('report-modified');
      expect(notice.textContent).toContain('Changed from Open incidents by priority');
      expect(within(notice).getByRole('button', { name: 'Save as my report' })).toBeDefined();
      fireEvent.click(within(notice).getByRole('button', { name: 'Reset' }));
      await waitFor(() => {
        expect(screen.queryByTestId('report-modified')).toBeNull();
      });
    });
  });

  // --- D-105 (WP-029-FIX rules) on report forms: refusals at the form, failures as a toast ----
  describe('D-105 on report forms', () => {
    const toasts = () =>
      [...document.querySelectorAll('.ant-notification-notice')].map((n) => n.textContent);

    beforeEach(() => {
      window.history.pushState({}, '', '/reports/builtin/incidents_open_by_priority');
    });

    async function exportWith(status: number, body: unknown): Promise<void> {
      api({
        me: fakeSession(),
        routes: routes({ 'POST /api/v1/reports/exports': { status, body } }),
      });
      render(<App />);
      await screen.findByTestId('report-table');
      fireEvent.click(screen.getByTestId('report-export'));
      fireEvent.click(await screen.findByRole('button', { name: 'Export' }));
    }

    it('QA6-RPT-01: PDF is not offered when no worker can make it', async () => {
      api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/reports/export-formats': { body: { formats: ['xlsx', 'csv'] } },
        }),
      });
      render(<App />);
      await screen.findByTestId('report-table');
      fireEvent.click(screen.getByTestId('report-export'));
      const select = await screen.findByTestId('report-export-format');
      fireEvent.mouseDown(select.querySelector('.ant-select-selector') ?? select);
      await screen.findAllByText('Excel');
      expect(screen.queryByText('PDF')).toBeNull();
    });

    it('QA6-RPT-01: PDF is offered while a worker can make it', async () => {
      api({
        me: fakeSession(),
        routes: routes({
          'GET /api/v1/reports/export-formats': { body: { formats: ['xlsx', 'csv', 'pdf'] } },
        }),
      });
      render(<App />);
      await screen.findByTestId('report-table');
      fireEvent.click(screen.getByTestId('report-export'));
      const select = await screen.findByTestId('report-export-format');
      fireEvent.mouseDown(select.querySelector('.ant-select-selector') ?? select);
      expect(await screen.findByText('PDF')).toBeTruthy();
    });

    it('a refused export shows once, in its dialog, with no toast', async () => {
      await exportWith(429, problem(429, 'report_queue_full', { params: { seconds: 30 } }));
      const shown = await screen.findByTestId('form-problem');
      expect(within(screen.getByRole('dialog')).getByTestId('form-problem')).toBe(shown);
      expect(shown.textContent).not.toMatch(/\{\{|report_queue_full/);
      await new Promise((resolve) => setTimeout(resolve, 50));
      expect(toasts()).toEqual([]);
    });

    it('a failed export (500) is an error toast with its reference', async () => {
      await exportWith(500, problem(500, 'internal_error'));
      await waitFor(() => {
        expect(toasts()).toHaveLength(1);
      });
      expect(toasts()[0]).toContain('Copy reference');
      expect(screen.queryByTestId('form-problem')).toBeNull();
    });

    it('a report that cannot run (500) is an error toast; a refused one (time limit) stays on the page', async () => {
      api({
        me: fakeSession(),
        routes: routes({
          'POST /api/v1/reports/run': { status: 500, body: problem(500, 'internal_error') },
        }),
      });
      render(<App />);
      await waitFor(() => {
        expect(toasts()).toHaveLength(1);
      });
      expect(toasts()[0]).toContain('Copy reference');
      expect(screen.queryByTestId('report-error')).toBeNull();
    });

    it('a refused run (time limit) is a notice on the page, never a toast', async () => {
      api({
        me: fakeSession(),
        routes: routes({
          'POST /api/v1/reports/run': {
            status: 422,
            body: problem(422, 'report_timeout', { params: { seconds: 30 } }),
          },
        }),
      });
      render(<App />);
      const shown = await screen.findByTestId('report-error');
      expect(shown.textContent).not.toMatch(/\{\{|report_timeout/);
      await new Promise((resolve) => setTimeout(resolve, 50));
      expect(toasts()).toEqual([]);
    });

    it('a refused "save as my report" shows at its dialog', async () => {
      api({
        me: fakeSession(),
        routes: routes({
          'POST /api/v1/reports': {
            status: 422,
            body: problem(422, 'validation_failed', {
              errors: [
                {
                  field: 'body.name',
                  code: 'too_long',
                  message_key: 'errors.field.too_long',
                  params: { max: 200 },
                },
              ],
            }),
          },
        }),
      });
      render(<App />);
      await screen.findByTestId('report-table');
      fireEvent.click(screen.getByTestId('report-save-copy'));
      fireEvent.click(await screen.findByRole('button', { name: 'Save' }));
      expect(await within(screen.getByRole('dialog')).findByTestId('form-problem')).toBeDefined();
      expect(toasts()).toEqual([]);
    });
  });
});

// WP-047b S1 (REQ-CAT-021 AC2; lane C's condition 4): the charge-back report names its items.
describe('Reports › grouped by catalog item', () => {
  afterEach(() => {
    restore();
  });
  const LAPTOP = '01a1a2b3-0000-7000-8000-00000000c901';
  const RETIRED = '01a1a2b3-0000-7000-8000-00000000c902';
  const GONE = '01a1a2b3-0000-7000-8000-00000000c903';
  const ITEM_GROUP = {
    field: 'catalog_item_id',
    kind: 'reference',
    label_prefix: null,
    reference: 'catalog_item',
    bucket: null,
  };
  const BY_ITEM = {
    ...RESULT,
    groups: [ITEM_GROUP],
    rows: [LAPTOP, RETIRED, GONE].map((id, i) => ({
      keys: [id],
      values: [3 - i],
      drill: { field: 'catalog_item_id', op: 'eq', value: id },
    })),
    totals: [6],
  };
  const NAMES = {
    'POST /api/v1/reports/run': { body: BY_ITEM },
    // The deleted (retired since) item is still named; an unknown ID is simply absent.
    'GET /api/v1/catalog/items/names': {
      body: [
        { id: LAPTOP, names: { en: 'New laptop', ar: 'حاسوب جديد' } },
        { id: RETIRED, names: { en: 'Old phone' } },
      ],
    },
  };

  beforeEach(() => {
    window.history.pushState({}, '', '/reports/builtin/incidents_open_by_priority');
  });

  it('shows each item by name, a retired one too, and an unknown one as such', async () => {
    api({ me: fakeSession(), routes: routes(NAMES) });
    render(<App />);
    const table = await screen.findByTestId('report-result');
    await waitFor(() => {
      expect(table.textContent).toContain('New laptop');
    });
    expect(table.textContent).toContain('Old phone');
    expect(table.textContent).toContain('Unknown value');
    expect(table.textContent).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}/);
  });

  it('names items in Arabic, English when an item has no Arabic name (RTL)', async () => {
    api({ me: fakeSession({ locale: 'ar' }), routes: routes(NAMES) });
    render(<App />);
    const table = await screen.findByTestId('report-result');
    await waitFor(() => {
      expect(table.textContent).toContain('حاسوب جديد');
    });
    expect(table.textContent).toContain('Old phone');
    expect(table.textContent).toContain('قيمة غير معروفة');
  });
});

// Reports S6a (ADR-056): a related record's field, grouped. The column says whose field it is,
// and a name (TEXT) is shown as it is, in its own direction, never as an unknown code.
describe('Reports › grouped by a related field', () => {
  afterEach(() => {
    restore();
  });
  const NAME_GROUP = {
    field: 'requester.name',
    kind: 'text',
    label_prefix: null,
    reference: null,
    bucket: null,
  };
  const BY_REQUESTER = {
    ...RESULT,
    groups: [NAME_GROUP],
    rows: [
      { keys: ['سارة أحمد'], values: [3], drill: null },
      { keys: ['Sam Lee'], values: [2], drill: null },
      { keys: [null], values: [1], drill: null },
    ],
    totals: [6],
  };
  const RELATED = {
    'POST /api/v1/reports/run': { body: BY_REQUESTER },
    'GET /api/v1/reports/entities/incident': {
      body: {
        ...ENTITY,
        fields: [
          ...ENTITY.fields,
          {
            name: 'requester.name',
            type: 'string',
            values: [],
            multiple: false,
            dimension: NAME_GROUP,
            relation_label: 'relation.requester',
            field_label: 'report_field.name',
          },
        ],
      },
    },
  };

  beforeEach(() => {
    window.history.pushState({}, '', '/reports/builtin/incidents_open_by_priority');
  });

  it('names the column by its relation and shows each name as it is', async () => {
    api({ me: fakeSession(), routes: routes(RELATED) });
    render(<App />);
    const table = await screen.findByTestId('report-result');
    await waitFor(() => {
      expect(table.textContent).toContain('Requester: Name');
    });
    expect(table.textContent).toContain('Sam Lee');
    expect(table.textContent).toContain('Not set'); // no requester, or one this viewer may not see
    expect(table.textContent).not.toContain('Unknown value');
  });

  it("drills a row by its cell, as the server says, never to the entity's list", async () => {
    const fake = api({
      me: fakeSession(),
      routes: routes({
        ...RELATED,
        'POST /api/v1/reports/run': { body: { ...BY_REQUESTER, drill_by_cell: true } },
        'POST /api/v1/reports/records': {
          body: {
            fields: ['display_id'],
            headers: ['ID'],
            records: [{ id: 'r9', cells: ['INC-9'] }],
            total: 1,
            total_capped: false,
            next_cursor: null,
            list_path: 'incidents',
          },
        },
      }),
    });
    render(<App />);
    const table = await screen.findByTestId('report-result');
    await waitFor(() => {
      expect(table.textContent).toContain('Sam Lee');
    });
    fireEvent.click(within(table).getByText('Sam Lee'));
    await screen.findByText('INC-9');
    const asked = fake.find('POST', '/api/v1/reports/records').at(-1);
    expect((asked?.body as { cell: unknown }).cell).toEqual(['Sam Lee']);
    expect(listCalls(fake, '/api/v1/incidents')).toHaveLength(0); // never the list (lane A, #803)
  });

  it('keeps an Arabic name in its own direction (RTL)', async () => {
    api({ me: fakeSession({ locale: 'ar' }), routes: routes(RELATED) });
    render(<App />);
    const table = await screen.findByTestId('report-result');
    await waitFor(() => {
      expect(table.textContent).toContain('سارة أحمد');
    });
    const name = [...table.querySelectorAll('bdi')].find((b) => b.textContent === 'سارة أحمد');
    expect(name?.getAttribute('dir')).toBe('auto');
    expect(table.textContent).toContain('Sam Lee');
  });
});

// BID-055: an asset with no department or cost centre is its own group, named in its own words
// ("No department", "No cost centre"), never a blank or an ID (the coordinator's condition 2).
describe('Reports › the empty group of a department or cost centre', () => {
  afterEach(() => {
    restore();
  });
  const groupOf = (field: string, reference: string) => ({
    field,
    kind: 'reference',
    label_prefix: null,
    reference,
    bucket: null,
  });
  const resultFor = (field: string, reference: string, id: string, name: string) => ({
    ...RESULT,
    groups: [groupOf(field, reference)],
    rows: [
      { keys: [id], values: [2], drill: null },
      { keys: [null], values: [1], drill: null },
    ],
    totals: [3],
    names: { [field]: { [id]: name } },
  });

  beforeEach(() => {
    window.history.pushState({}, '', '/reports/builtin/incidents_open_by_priority');
  });

  it.each([
    ['department_id', 'department', 'Treasury', 'No department'],
    ['cost_centre_id', 'cost_centre', 'CC-100', 'No cost centre'],
  ])('names an empty %s group in its own words', async (field, reference, name, empty) => {
    const id = '01900000-0000-7000-8000-00000000d001';
    api({
      me: fakeSession(),
      routes: routes({
        'POST /api/v1/reports/run': { body: resultFor(field, reference, id, name) },
      }),
    });
    render(<App />);
    const table = await screen.findByTestId('report-result');
    await waitFor(() => {
      expect(table.textContent).toContain(empty);
    });
    expect(table.textContent).not.toContain('Not set');
    expect(table.textContent).not.toContain(id);
  });
});
