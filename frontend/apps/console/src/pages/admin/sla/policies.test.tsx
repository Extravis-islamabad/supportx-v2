import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { SlaPolicy, SlaSettings } from '@supportx/api-client';

import { App } from '../../../App';
import { consoleApi, fakeSession } from '../../../test/api';

// WP-025 session 2 screens: Admin › SLA › Policies and Settings.
let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}

const ADMIN = fakeSession({ display_name: 'Amal Admin', roles: ['tenant_admin', 'technician'] });
const POLICIES = '/api/v1/sla/record-types/incident/policies';
const SETTINGS = '/api/v1/sla/record-types/incident/settings';

function policy(overrides: Partial<SlaPolicy> = {}): SlaPolicy {
  return {
    id: 'pol-default',
    record_type: 'incident',
    name: 'Standard support',
    labels: {},
    description: null,
    conditions: null,
    position: 3,
    fallback: true,
    enabled: true,
    pausing: ['first_response', 'resolution'],
    targets: [
      {
        kind: 'resolution',
        priority: 'p1',
        amount: 4,
        unit: 'hours',
        source: 'around_the_clock',
        fixed_calendar_id: null,
      },
    ],
    levels: [],
    never_matches: false,
    can_manage: true,
    version: 1,
    ...overrides,
  };
}

const VIP = policy({
  id: 'pol-vip',
  name: 'Key requesters',
  fallback: false,
  position: 1,
  conditions: { field: 'priority', op: 'eq', value: 'p1' },
  targets: [],
});
const SHADOWED = policy({
  id: 'pol-late',
  name: 'Never reached',
  fallback: false,
  position: 2,
  never_matches: true,
  targets: [],
});
const SETTINGS_ROW: SlaSettings = {
  record_type: 'incident',
  warning_percent: 75,
  priority_rule: 'recalculate',
  reopen_rule: 'resume',
  full_sla: false,
  item_policy_wins: true,
  merge_takes_strictest: false,
  version: 3,
};
const ROUTES = {
  [`GET ${POLICIES}`]: { body: [VIP, SHADOWED, policy()] },
  'GET /api/v1/sla/calendars': { body: [] },
  'GET /api/v1/incidents/list-fields': { body: [] },
  'GET /api/v1/organization/groups': {
    body: [{ id: 'g-desk', name: 'Service desk', kind: 'group' }],
  },
  [`GET ${SETTINGS}`]: { body: SETTINGS_ROW },
};

describe('Admin › SLA › Policies', () => {
  afterEach(() => {
    restore();
  });

  it('QA P1-11: the list speaks of the record type shown, never of incidents for requests', async () => {
    window.history.pushState({}, '', '/admin/sla/policies?type=service_request');
    api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        'GET /api/v1/sla/record-types/service_request/policies': {
          body: [policy({ record_type: 'service_request' })],
        },
        'GET /api/v1/sla/record-types/service_request/settings': { body: SETTINGS_ROW },
      },
    });
    render(<App />);
    const table = await screen.findByTestId('sla-policies');
    await waitFor(() => {
      expect(table.textContent).toContain('All service requests');
    });
    expect(document.body.textContent).toContain('match a service request applies');
    expect(document.body.textContent).not.toContain('All incidents');
    expect(document.body.textContent).not.toContain('match an incident');
  });

  it('QA P1-09: a site-only policy names its sites, and the list counts its amounts', async () => {
    window.history.pushState({}, '', '/admin/sla');
    api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${POLICIES}`]: {
          body: [
            policy({
              id: 'pol-site',
              name: 'Lahore lab',
              fallback: false,
              conditions: null,
              site_ids: ['s-lhr'],
            }),
            policy(),
          ],
        },
        'GET /api/v1/organization/sites': {
          body: [{ id: 's-lhr', name: 'Lahore lab', kind: 'site' }],
        },
      },
    });
    render(<App />);
    const row = await screen.findByTestId('sla-policy-row-pol-site');
    await waitFor(() => {
      expect(row.textContent).toContain('Incidents at Lahore lab');
    });
    expect(row.textContent).not.toContain('All incidents');
  });

  it('REQ-SLA-001: lists policies in order, the default last, and flags one that never applies', async () => {
    window.history.pushState({}, '', '/admin/sla');
    api({ me: ADMIN, routes: ROUTES });
    render(<App />);
    const table = await screen.findByTestId('sla-policies');
    const rows = await within(table).findAllByTestId(/^sla-policy-row-/);
    expect(rows.map((r) => r.getAttribute('data-testid'))).toEqual([
      'sla-policy-row-pol-vip',
      'sla-policy-row-pol-late',
      'sla-policy-row-pol-default',
    ]);
    expect(rows[2]?.textContent).toContain('Default');
    expect(rows[2]?.textContent).toContain('P1 – Critical: 4 hours'); // counted (QA P1-09)
    expect(screen.getByTestId('sla-policy-never-pol-late')).toBeTruthy();
    // The default policy cannot be moved or deleted.
    expect(screen.queryByTestId('sla-policy-delete-pol-default')).toBeNull();
    expect(screen.getByTestId<HTMLButtonElement>('sla-policy-up-pol-vip').disabled).toBe(true);
    expect(document.body.textContent).not.toMatch(/around_the_clock|first_response|\bp1\b/);
  });

  it('REQ-CHG-107: every SLA type has its policies here; changes start with none and say so', async () => {
    const CHANGES = '/api/v1/sla/record-types/change/policies';
    window.history.pushState({}, '', '/admin/sla/policies');
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${CHANGES}`]: {
          body: [policy({ id: 'pol-change', record_type: 'change', targets: [] })],
        },
        [`POST ${CHANGES}`]: { status: 201, body: policy({ record_type: 'change' }) },
      },
    });
    render(<App />);
    await screen.findByTestId('sla-policies');
    expect(screen.queryByTestId('sla-policies-no-targets')).toBeNull(); // incidents have targets
    const picker = screen.getByTestId('sla-policy-type').querySelector('.ant-select-selector');
    if (picker === null) throw new Error('not an Ant Design Select');
    fireEvent.mouseDown(picker);
    for (const name of ['Service request', 'Problem']) {
      expect(await screen.findByTitle(name)).toBeTruthy();
    }
    fireEvent.click(await screen.findByTitle('Change'));
    expect((await screen.findByTestId('sla-policies-no-targets')).textContent).toContain(
      'No Change has an SLA yet',
    );
    fireEvent.click(screen.getByTestId('sla-policy-add'));
    fireEvent.change(await screen.findByTestId('sla-policy-name'), {
      target: { value: 'Change completion' },
    });
    fireEvent.change(screen.getByTestId('sla-target-amount-resolution-p1'), {
      target: { value: '8' },
    });
    fireEvent.click(screen.getByTestId('sla-policy-save'));
    await waitFor(() => {
      expect(fake.find('POST', CHANGES)).toHaveLength(1);
    });
  });

  it('moves a policy down with the keyboard-reachable button', async () => {
    window.history.pushState({}, '', '/admin/sla/policies');
    const fake = api({
      me: ADMIN,
      routes: { ...ROUTES, [`PUT ${POLICIES}/order`]: { body: [SHADOWED, VIP, policy()] } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-policy-down-pol-vip'));
    await waitFor(() => {
      expect(fake.find('PUT', `${POLICIES}/order`)).toHaveLength(1);
    });
    expect(fake.find('PUT', `${POLICIES}/order`)[0]?.body).toEqual({
      policy_ids: ['pol-late', 'pol-vip'],
    });
  });

  it('adds a policy with a target table by priority', async () => {
    window.history.pushState({}, '', '/admin/sla/policies');
    const fake = api({
      me: ADMIN,
      routes: { ...ROUTES, [`POST ${POLICIES}`]: { status: 201, body: VIP } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-policy-add'));
    fireEvent.change(await screen.findByTestId('sla-policy-name'), {
      target: { value: 'Key requesters' },
    });
    fireEvent.change(screen.getByTestId('sla-target-amount-resolution-p1'), {
      target: { value: '2' },
    });
    fireEvent.click(screen.getByTestId('sla-policy-save'));
    await waitFor(() => {
      expect(fake.find('POST', POLICIES)).toHaveLength(1);
    });
    const sent = fake.find('POST', POLICIES)[0];
    expect(sent?.body).toMatchObject({
      name: 'Key requesters',
      enabled: true,
      targets: [{ kind: 'resolution', priority: 'p1', amount: 2, unit: 'hours', source: 'site' }],
      // WP-048a S1: tenant-wide (no sites) and the record type's approval default (REQ-SLA-007, -017).
      site_ids: [],
      approval_pauses: null,
    });
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it("D-224: a new update target takes the resolution target's calendar unless one is picked", async () => {
    window.history.pushState({}, '', '/admin/sla/policies');
    const fake = api({
      me: ADMIN,
      routes: { ...ROUTES, [`POST ${POLICIES}`]: { status: 201, body: VIP } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-policy-add'));
    fireEvent.change(await screen.findByTestId('sla-policy-name'), {
      target: { value: 'Update cadence' },
    });
    fireEvent.change(screen.getByTestId('sla-target-amount-update-p1'), {
      target: { value: '1' },
    });
    expect(screen.getByText('Same as resolution')).toBeTruthy(); // the update row's calendar
    // Lane C's #958 review: the hint names what it follows; with no resolution target, the site's.
    expect(screen.getByTestId('sla-follows-p1').textContent).toBe(
      'There is no resolution target, so the site’s calendar is used.',
    );
    fireEvent.change(screen.getByTestId('sla-target-amount-resolution-p1'), {
      target: { value: '8' },
    });
    expect(screen.getByTestId('sla-follows-p1').textContent).toBe(
      'Uses the resolution target’s calendar: Site calendar.',
    );
    fireEvent.click(screen.getByTestId('sla-policy-save'));
    await waitFor(() => {
      expect(fake.find('POST', POLICIES)).toHaveLength(1);
    });
    expect(fake.find('POST', POLICIES)[0]?.body).toMatchObject({
      targets: expect.arrayContaining([
        {
          kind: 'update',
          priority: 'p1',
          amount: 1,
          unit: 'hours',
          source: null,
          fixed_calendar_id: null,
        },
      ]) as unknown,
    });
  });
});

describe('Admin › SLA › Policies › test which SLA would apply (REQ-SLA-032)', () => {
  afterEach(() => {
    restore();
  });

  it('lane C, #868: the zone named and the times are the same zone (a UTC calendar, a Karachi viewer)', async () => {
    window.history.pushState({}, '', '/admin/sla');
    api({
      me: fakeSession({ roles: ['tenant_admin', 'technician'], time_zone: 'Asia/Karachi' }),
      routes: {
        ...ROUTES,
        'GET /api/v1/organization/sites': { body: [] },
        [`POST ${POLICIES}/test`]: {
          body: {
            start: '2026-12-10T05:00:00Z',
            policy_id: 'pol-default',
            policy_name: 'Default',
            policy_labels: {},
            policy_version: 1,
            chosen_by: 'default',
            checked: [],
            targets: [
              {
                kind: 'resolution',
                due_at: '2026-12-10T09:30:00Z',
                zone: 'UTC',
                levels: [{ position: 1, at: '2026-12-10T08:30:00Z' }],
              },
            ],
          },
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-test-open'));
    fireEvent.click(await screen.findByTestId('sla-test-run'));
    const target = await screen.findByTestId('sla-test-target-resolution');
    // The calendar's zone (UTC) for the due time, its level and the zone's name alike...
    expect(target.textContent).toContain('10 Dec 2026, 09:30');
    expect(target.textContent).toContain('Level 1: 10 Dec 2026, 08:30');
    expect(target.textContent).not.toContain('Pakistan');
    // ...and the viewer's own (Karachi, UTC+5) only on the "Your time" line.
    expect(screen.getByTestId('sla-test-mine-resolution').textContent).toBe(
      'Your time: 10 Dec 2026, 14:30',
    );
    // QA P8-05: the due times' zone is named as a zone, never "GMT+00:00", and the only other
    // zone on the drawer is the start's, said to be the viewer's own.
    expect(target.textContent).toContain('(Coordinated Universal Time)');
    const drawer = screen.getByTestId('sla-test-result').closest('.ant-drawer');
    if (!(drawer instanceof HTMLElement)) throw new Error('the test drawer is not open');
    expect(drawer.textContent).not.toContain('GMT+00:00');
    expect(within(drawer).queryByTestId('time-zone-note')).toBeNull();
    // Named once above the results, as the due lines name it.
    expect(screen.getByTestId('sla-test-zone').textContent).toBe(
      'Times are in Coordinated Universal Time.',
    );
    expect(screen.getByTestId('sla-test-start-zone').textContent).toBe(
      'Start, in your time, Pakistan Standard Time (empty: now)',
    );
  });

  it('runs a sample test and shows the policy, why, the due dates and what was checked', async () => {
    window.history.pushState({}, '', '/admin/sla');
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        'GET /api/v1/organization/sites': { body: [] },
        [`POST ${POLICIES}/test`]: {
          body: {
            start: '2026-12-10T13:00:00Z',
            policy_id: 'pol-default',
            policy_name: 'Default',
            policy_labels: {},
            policy_version: 1,
            chosen_by: 'default',
            checked: [
              {
                policy_id: 'pol-vip',
                name: 'VIP',
                labels: {},
                outcome: 'conditions_not_met',
              },
              { policy_id: 'pol-default', name: 'Default', labels: {}, outcome: 'fallback' },
            ],
            targets: [
              {
                kind: 'resolution',
                due_at: '2026-12-10T17:00:00Z',
                zone: 'Asia/Riyadh',
                levels: [{ position: 1, at: '2026-12-10T16:00:00Z' }],
              },
            ],
          },
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-test-open'));
    fireEvent.click(await screen.findByTestId('sla-test-run'));
    await waitFor(() => {
      expect(fake.find('POST', `${POLICIES}/test`)).toHaveLength(1);
    });
    expect(fake.find('POST', `${POLICIES}/test`)[0]?.body).toEqual({
      values: { priority: 'p1' },
      start: null,
    });
    const result = await screen.findByTestId('sla-test-result');
    expect(within(result).getByTestId('sla-test-policy').textContent).toBe('Default');
    expect(within(result).getByTestId('sla-test-why').textContent).toBe('The default policy');
    // AC1: the calendar's zone by its localized name, never the IANA code (rule 5d), and the
    // due time in that zone (17:00Z is 20:00 in Riyadh).
    const due = within(result).getByTestId('sla-test-target-resolution').textContent;
    expect(due).not.toContain('Asia/Riyadh');
    expect(due).toContain('Arabian');
    // Written as the app writes times (QA P1-08), not the browser's default "Dec 10, 8:00 PM".
    expect(due).toContain('10 Dec 2026, 20:00');
    // The viewer's zone differs from Riyadh here, so their own time is beside it.
    expect(within(result).getByTestId('sla-test-mine-resolution').textContent).toMatch(
      /^Your time: 10 Dec 2026, \d\d:00$/,
    );
    expect(result.textContent).toContain('Level 1:');
    expect(within(result).getByTestId('sla-test-checked').textContent).toContain(
      'Conditions not met',
    );
    expect(result.textContent).toContain('nothing was saved');
  });
});

describe('Admin › SLA › Policies › escalation levels', () => {
  afterEach(() => {
    restore();
  });

  it('REQ-SLA-022: adds a level an hour before the due time, sent with the policy', async () => {
    window.history.pushState({}, '', '/admin/sla/policies');
    const fake = api({
      me: ADMIN,
      routes: { ...ROUTES, [`POST ${POLICIES}`]: { status: 201, body: VIP } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-policy-add'));
    fireEvent.change(await screen.findByTestId('sla-policy-name'), {
      target: { value: 'Key requesters' },
    });
    fireEvent.click(screen.getByTestId('sla-level-add-resolution'));
    const level = await screen.findByTestId('sla-level-resolution-1');
    expect(level.textContent).toContain('Level 1 · At the due time');
    fireEvent.change(screen.getByTestId('sla-level-offset-resolution-1'), {
      target: { value: '60' },
    });
    expect(level.textContent).toContain('1 business hour after the due time');
    fireEvent.click(screen.getByTestId('sla-policy-save'));
    await waitFor(() => {
      expect(fake.find('POST', POLICIES)).toHaveLength(1);
    });
    expect(fake.find('POST', POLICIES)[0]?.body).toMatchObject({
      levels: [
        {
          kind: 'resolution',
          anchor: 'due',
          offset_seconds: 3600,
          recipients: [{ kind: 'assignee', id: null }],
          notify: true,
        },
      ],
    });
  });
});

describe('Admin › SLA › Policies › reassign to a person (D-154 rules)', () => {
  afterEach(() => {
    restore();
  });

  it('a person in several groups needs the group, which is sent with the action', async () => {
    window.history.pushState({}, '', '/admin/sla/policies');
    const SARA = '01900000-0000-7000-8000-0000000003c9';
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        'GET /api/v1/organization/groups': {
          body: [
            { id: 'g-desk', name: 'Service desk', kind: 'group', member_ids: [SARA] },
            { id: 'g-net', name: 'Network', kind: 'group', member_ids: [SARA] },
          ],
        },
        'GET /api/v1/users': {
          body: {
            items: [{ id: SARA, display_name: 'Sara Shah', email: 'sara@demo.test' }],
            has_more: false,
            next_cursor: null,
          },
        },
        [`POST ${POLICIES}`]: { status: 201, body: VIP },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-policy-add'));
    fireEvent.change(await screen.findByTestId('sla-policy-name'), {
      target: { value: 'Key requesters' },
    });
    fireEvent.click(screen.getByTestId('sla-level-add-resolution'));
    const picker = await screen.findByTestId('sla-level-person-0');
    const selector = picker.querySelector('.ant-select-selector');
    if (selector === null) throw new Error('not an Ant Design Select');
    fireEvent.mouseDown(selector);
    fireEvent.click(await screen.findByText('sara@demo.test'));
    // In two groups: the group is asked for, marked until chosen.
    const group = await screen.findByTestId('sla-level-person-group-0');
    expect(group.className).toContain('ant-select-status-error');
    // The reason is said under it, not only in red (lane C, #369).
    const reason = 'This person is in several groups: choose the one the record moves to.';
    expect(screen.getByText(reason)).toBeDefined();
    const groupSelector = group.querySelector('.ant-select-selector');
    if (groupSelector === null) throw new Error('not an Ant Design Select');
    fireEvent.mouseDown(groupSelector);
    fireEvent.click(await screen.findByTitle('Network'));
    expect(screen.queryByText(reason)).toBeNull();
    fireEvent.click(screen.getByTestId('sla-policy-save'));
    await waitFor(() => {
      expect(fake.find('POST', POLICIES)).toHaveLength(1);
    });
    expect(fake.find('POST', POLICIES)[0]?.body).toMatchObject({
      levels: [{ actions: [{ kind: 'reassign_person', target_id: SARA, group_id: 'g-net' }] }],
    });
  });
});

describe('Admin › SLA › Settings', () => {
  afterEach(() => {
    restore();
  });

  it('saves the warning point with the version shown', async () => {
    window.history.pushState({}, '', '/admin/sla/settings');
    const fake = api({
      me: ADMIN,
      routes: { ...ROUTES, [`PATCH ${SETTINGS}`]: { body: { ...SETTINGS_ROW, version: 4 } } },
    });
    render(<App />);
    const warning = await screen.findByTestId('sla-settings-warning');
    fireEvent.change(warning, { target: { value: '80' } });
    // One save bar (template E): the count, then only the change is sent.
    expect((await screen.findByTestId('sla-settings-save-bar')).textContent).toContain(
      '1 unsaved change',
    );
    fireEvent.click(screen.getByTestId('settings-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', SETTINGS)).toHaveLength(1);
    });
    const sent = fake.find('PATCH', SETTINGS)[0];
    expect(sent?.body).toEqual({ warning_percent: 80 });
    expect(sent?.headers.get('If-Match')).toBe('"3"');
  });

  it('REQ-SLA-030: turns on "merging takes the earlier due date" through the save bar', async () => {
    window.history.pushState({}, '', '/admin/sla/settings');
    const fake = api({
      me: ADMIN,
      routes: { ...ROUTES, [`PATCH ${SETTINGS}`]: { body: { ...SETTINGS_ROW, version: 4 } } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sla-settings-merge-strictest'));
    fireEvent.click(await screen.findByTestId('settings-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', SETTINGS)).toHaveLength(1);
    });
    expect(fake.find('PATCH', SETTINGS)[0]?.body).toEqual({ merge_takes_strictest: true });
  });

  it("REQ-SLA-008: lets conditions win over the catalog item's SLA for requests", async () => {
    window.history.pushState({}, '', '/admin/sla/settings');
    const REQUESTS = '/api/v1/sla/record-types/service_request/settings';
    const row = { ...SETTINGS_ROW, record_type: 'service_request', version: 2 };
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${REQUESTS}`]: { body: row },
        [`PATCH ${REQUESTS}`]: { body: { ...row, item_policy_wins: false, version: 3 } },
      },
    });
    render(<App />);
    const toggle = await screen.findByTestId('sla-item-policy-wins');
    expect(toggle.getAttribute('aria-checked')).toBe('true');
    expect(screen.getByLabelText("The catalogue item's SLA wins over conditions")).toBe(toggle);
    fireEvent.click(toggle);
    await waitFor(() => {
      expect(fake.find('PATCH', REQUESTS)).toHaveLength(1);
    });
    const sent = fake.find('PATCH', REQUESTS)[0];
    expect(sent?.body).toEqual({ item_policy_wins: false });
    expect(sent?.headers.get('If-Match')).toBe('"2"');
  });
});

describe('Admin › SLA › Policies › re-apply (REQ-SLA-031)', () => {
  afterEach(() => {
    restore();
  });

  it('opens the linked policy and re-applies its version to open records', async () => {
    window.history.pushState({}, '', '/admin/sla/policies?type=incident&policy=pol-vip');
    const job = {
      id: 'job-1',
      record_type: 'incident',
      policy_id: 'pol-vip',
      policy_version: 4,
      status: 'done',
      total: 3,
      processed: 3,
      done_count: 2,
      skipped_count: 1,
      created_at: '2026-12-05T10:00:00Z',
      finished_at: '2026-12-05T10:00:05Z',
      version: 3,
    };
    const REAPPLY = `${POLICIES}/pol-vip/reapply`;
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`POST ${REAPPLY}`]: { status: 202, body: job },
        [`GET ${REAPPLY}-count`]: { body: { open_records: 3, policy_version: 4 } },
        'GET /api/v1/sla/reapply-jobs/job-1': { body: job },
      },
    });
    render(<App />);
    const editor = await screen.findByTestId('sla-policy-editor');
    fireEvent.click(within(editor).getByTestId('sla-reapply-start'));
    expect(await screen.findByText('Re-apply this version to open records?')).toBeDefined();
    // F3 (QA 12-08): how many open records move, before anything runs.
    await waitFor(() => {
      expect(screen.getByTestId('sla-reapply-count').textContent).toBe(
        '3 open records are on an older version and will move to version 4.',
      );
    });
    expect(fake.find('POST', REAPPLY)).toHaveLength(0);
    // The card's button, then the dialog's (opened last).
    const [, inDialog] = screen.getAllByRole('button', { name: 'Re-apply to open records' });
    if (inDialog === undefined) throw new Error('the confirmation has no button');
    fireEvent.click(inDialog);
    await waitFor(() => {
      expect(fake.find('POST', REAPPLY)).toHaveLength(1);
    });
    expect(fake.find('POST', REAPPLY)[0]?.headers.get('Idempotency-Key')).toBeTruthy();
    expect((await screen.findByTestId('sla-reapply-job')).textContent).toContain(
      'Done: 2 of 3 re-applied, 1 closed since and skipped.',
    );
  });

  it('says plainly when the count fails and starts only after a second confirmation', async () => {
    window.history.pushState({}, '', '/admin/sla/policies?type=incident&policy=pol-vip');
    const REAPPLY = `${POLICIES}/pol-vip/reapply`;
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${REAPPLY}-count`]: {
          status: 500,
          body: {
            type: 'urn:supportx:problem:internal_error',
            title: 'Internal Server Error',
            status: 500,
            code: 'internal_error',
            message_key: 'errors.internal_error',
            params: {},
            errors: [],
          },
        },
        [`POST ${REAPPLY}`]: {
          status: 202,
          body: {
            id: 'job-2',
            record_type: 'incident',
            policy_id: 'pol-vip',
            policy_version: 4,
            status: 'queued',
            total: 0,
            processed: 0,
            done_count: 0,
            skipped_count: 0,
            created_at: '2026-12-08T20:00:00Z',
            finished_at: null,
            version: 1,
          },
        },
        'GET /api/v1/sla/reapply-jobs/job-2': {
          body: {
            id: 'job-2',
            record_type: 'incident',
            policy_id: 'pol-vip',
            policy_version: 4,
            status: 'done',
            total: 0,
            processed: 0,
            done_count: 0,
            skipped_count: 0,
            created_at: '2026-12-08T20:00:00Z',
            finished_at: '2026-12-08T20:00:01Z',
            version: 2,
          },
        },
      },
    });
    render(<App />);
    const editor = await screen.findByTestId('sla-policy-editor');
    fireEvent.click(within(editor).getByTestId('sla-reapply-start'));
    await waitFor(() => {
      expect(screen.getByTestId('sla-reapply-count').textContent).toBe(
        "The number of records couldn't be checked.",
      );
    });
    // Starting blind needs a second, explicit confirmation (coordinator).
    const [, inDialog] = screen.getAllByRole('button', { name: 'Re-apply to open records' });
    expect(inDialog?.hasAttribute('disabled')).toBe(true);
    fireEvent.click(screen.getByTestId('sla-reapply-blind-ok'));
    expect(inDialog?.hasAttribute('disabled')).toBe(false);
    if (inDialog === undefined) throw new Error('the confirmation has no button');
    fireEvent.click(inDialog);
    await waitFor(() => {
      expect(fake.find('POST', REAPPLY)).toHaveLength(1);
    });
  });

  it('says there is nothing to re-apply and offers no start when no open record is behind', async () => {
    window.history.pushState({}, '', '/admin/sla/policies?type=incident&policy=pol-vip');
    const REAPPLY = `${POLICIES}/pol-vip/reapply`;
    const fake = api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${REAPPLY}-count`]: { body: { open_records: 0, policy_version: 4 } },
      },
    });
    render(<App />);
    const editor = await screen.findByTestId('sla-policy-editor');
    fireEvent.click(within(editor).getByTestId('sla-reapply-start'));
    await waitFor(() => {
      expect(screen.getByTestId('sla-reapply-count').textContent).toBe(
        'No open records are on an older version: there is nothing to re-apply.',
      );
    });
    const [, inDialog] = screen.getAllByRole('button', { name: 'Re-apply to open records' });
    expect(inDialog?.hasAttribute('disabled')).toBe(true);
    expect(fake.find('POST', REAPPLY)).toHaveLength(0);
  });
});

describe('Admin › SLA › Policies › conditions (VMQA-57)', () => {
  afterEach(() => {
    restore();
  });

  it('a saved "Group eq <id>" reads "Group · is one of · Network and access", never a code or ID', async () => {
    const NET = '01a2a77a-df25-7000-8000-00000000a001';
    const groupField = {
      name: 'group_id',
      type: 'uuid',
      values: [],
      multiple: false,
      sortable: true,
      dimension: { field: 'group_id', kind: 'reference', label_prefix: null, reference: 'group' },
    };
    const faults = policy({
      id: 'pol-net',
      name: 'Network and access faults',
      fallback: false,
      position: 1,
      conditions: { field: 'group_id', op: 'eq', value: NET },
      targets: [],
    });
    window.history.pushState({}, '', '/admin/sla/policies?type=incident&policy=pol-net');
    api({
      me: ADMIN,
      routes: {
        ...ROUTES,
        [`GET ${POLICIES}`]: { body: [faults, policy()] },
        'GET /api/v1/incidents/list-fields': { body: [groupField] },
        'GET /api/v1/organization/groups': {
          body: [{ id: NET, name: 'Network and access', kind: 'group' }],
        },
      },
    });
    render(<App />);
    const editor = await screen.findByTestId('sla-policy-editor');
    const row = await within(editor).findByTestId('sla-policy-conditions-row-0');
    await waitFor(() => {
      expect(row.textContent).toContain('Network and access');
    });
    expect(row.textContent).toContain('is one of');
    expect(row.textContent).not.toContain(NET);
    expect(row.textContent).not.toMatch(/\beq\b/);
  });
});
