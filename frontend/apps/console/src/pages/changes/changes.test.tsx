import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { Ci } from '@supportx/api-client';
import { fakeEntitlements, fakeIncident, fakeSession, problem } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, listCalls } from '../../test/api';

// The change screens (WP-045d D19, taken forward): the list on template C, the new change on
// template B, the record on template A with its stage rail and moves, the risk questionnaire,
// and a person's risk override that always says why. Every write carries its If-Match.

const CHG_ID = '01a1a2b3-0000-7000-8000-0000000c0001';
const TEMPLATE_ID = '01a1a2b3-0000-7000-8000-0000000c0101';

const change = {
  ...fakeIncident({
    id: CHG_ID,
    display_id: 'CHG-7',
    subject: 'Core switch firmware 9.3',
    status: 'planning_planning',
  }),
  type: 'change',
  stage: 'planning',
  stage_path: 'emergency',
  version: 4,
};

const panel = {
  stage: 'planning',
  stage_path: 'emergency',
  status: 'planning_planning',
  version: 4,
  rail: [
    {
      stage: 'submission',
      state: 'done',
      optional: false,
      entries: [{ entered_at: '2026-11-11T08:00:00Z', left_at: '2026-11-11T09:00:00Z' }],
    },
    {
      stage: 'planning',
      state: 'current',
      optional: false,
      entries: [{ entered_at: '2026-11-11T09:00:00Z', left_at: null }],
    },
    { stage: 'cab_review', state: 'future', optional: false, entries: [] },
  ],
  moves: [
    {
      // Appendix A: the backout plan before the plan goes for approval (REQ-CHG-093).
      to_status: 'planning_awaiting_approval',
      to_stage: 'planning',
      reason_mode: 'none',
      reason_list: null,
      required_fields: ['plan.backout'],
      allowed: true,
      reason: null,
      missing: [{ field: 'plan.backout', code: 'required' }],
    },
    {
      to_status: 'closure_canceled',
      to_stage: 'closure',
      reason_mode: 'required',
      reason_list: null,
      required_fields: [],
      allowed: true,
      reason: null,
      missing: [],
    },
  ],
};

const details = {
  work_item_id: CHG_ID,
  version: 3,
  change_type: 'normal',
  change_reason: null,
  retrospective: false,
  risk: null,
  risk_score: null,
  risk_answers: null,
  risk_version: null,
  risk_chosen: null,
  risk_reason: null,
};

const questionnaire = {
  version: 1,
  questions: [
    {
      code: 'affected',
      answers: [
        { code: 'one_team', score: 0 },
        { code: 'organisation', score: 4 },
      ],
    },
    {
      code: 'critical',
      answers: [
        { code: 'no', score: 0 },
        { code: 'yes', score: 3 },
      ],
    },
  ],
  bands: [
    { low: 0, level: 'low' },
    { low: 4, level: 'medium' },
    { low: 8, level: 'high' },
    { low: 12, level: 'very_high' },
  ],
};

const template = {
  id: TEMPLATE_ID,
  code: 'normal',
  labels: null,
  description: null,
  group_name: null,
  is_default: true,
  for_requesters: false,
  limited_group_ids: [],
  disabled: false,
  copied_from_id: null,
  fields: {},
  custom_fields: {},
  defaults: {},
  lifecycle: 'change',
  stage_path: 'default',
  stage_rules: null,
  version: 1,
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

type Routes = NonNullable<Parameters<typeof consoleApi>[0]>['routes'];

function api(extra: Routes = {}) {
  const fake = consoleApi({
    me: fakeSession(
      { roles: ['tenant_admin'] },
      {
        permissions: ['changes.view', 'changes.create', 'changes.edit'].map((key) => ({
          key,
          scope: 'all' as const,
          scopes: ['all' as const],
          conditional: false,
        })),
      },
    ),
    routes: {
      'GET /api/v1/changes': {
        body: {
          items: [change],
          next_cursor: null,
          has_more: false,
          people: {},
          changes: { [CHG_ID]: { change_type: 'normal', risk: 'high' } },
        },
      },
      [`GET /api/v1/changes/${CHG_ID}`]: { body: change, headers: { ETag: '"4"' } },
      [`GET /api/v1/changes/${CHG_ID}/stages`]: { body: panel },
      [`GET /api/v1/changes/${CHG_ID}/details`]: { body: details },
      [`GET /api/v1/changes/${CHG_ID}/risk/questionnaire`]: { body: questionnaire },
      [`GET /api/v1/changes/${CHG_ID}/approvals`]: { body: { items: [], people: {} } },
      [`GET /api/v1/changes/${CHG_ID}/plan`]: {
        body: [{ section: 'backout', content: null, version: 0 }],
      },
      'GET /api/v1/changes/templates': { body: [template] },
      'GET /api/v1/changes/list-settings/open': {
        body: { view_key: 'open', columns: [], sort: null, page_size: 50, version: null },
      },
      'GET /api/v1/changes/settings': {
        body: {
          statuses: [
            {
              code: 'planning_planning',
              category: 'open',
              colour: '#1677ff',
              labels: null,
              system: false,
              disabled: false,
              resume_on_requester_reply: false,
            },
          ],
          closure_codes: [],
          own_lists: {
            change_type: [{ code: 'normal', labels: null, disabled: false }],
            change_reason: [{ code: 'security_fix', labels: null, disabled: false }],
          },
        },
      },
      'POST /api/v1/changes': { status: 201, body: change },
      ...extra,
    },
  });
  restore = fake.restore;
  return fake;
}

async function choose(testId: string, title: string) {
  const select = (await screen.findByTestId(testId)).querySelector('.ant-select-selector');
  if (select === null) throw new Error('not an Ant Design Select');
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByTitle(title));
}

describe('console: changes', () => {
  it('template C: lists changes with path, type, risk, stage, status and the emergency flag; Pending approval is a view', async () => {
    window.history.pushState({}, '', '/changes');
    const fake = api();
    render(<App />);
    const row = await screen.findByTestId('change-row-CHG-7');
    expect(within(row).getByText('Core switch firmware 9.3')).toBeTruthy();
    expect(within(row).getByTestId('change-stage-CHG-7').textContent).toBe('Planning');
    expect(within(row).getByText('Emergency path')).toBeTruthy();
    expect(within(row).getByTestId('change-link-CHG-7').tagName).toBe('A');
    expect(screen.getByTestId('change-emergency-CHG-7').textContent).toContain('Emergency');
    // partial REQ-CHG-098: each row carries its type and the risk in force.
    expect(within(row).getByText('Normal')).toBeTruthy();
    expect(within(row).getByTestId('change-risk-CHG-7').textContent).toBe('High');
    expect(screen.getByTestId('new-change')).toBeTruthy();
    expect(listCalls(fake, '/api/v1/changes')[0]?.url.searchParams.get('view')).toBe('open');
    await choose('changes-view', 'Pending approval');
    await waitFor(() => {
      const last = listCalls(fake, '/api/v1/changes').at(-1);
      expect(last?.url.searchParams.get('view')).toBe('pending_approval');
    });
  });

  it('partial REQ-CHG-101 (WP-046a S1): picked changes are canceled with one reason', async () => {
    const JOB_ID = '01a1a2b3-0000-7000-8000-0000000c0d02';
    window.history.pushState({}, '', '/changes');
    const job = {
      id: JOB_ID,
      action: 'cancel',
      status: 'queued',
      total: 1,
      processed: 0,
      done_count: 0,
      skipped_count: 0,
      results: [],
      created_at: '2027-03-01T00:00:00Z',
      started_at: null,
      finished_at: null,
    };
    const fake = api({
      'POST /api/v1/changes/bulk': { status: 202, body: job },
      [`GET /api/v1/changes/bulk-jobs/${JOB_ID}`]: { body: { ...job, status: 'done' } },
    });
    render(<App />);
    const row = await screen.findByTestId('change-row-CHG-7');
    fireEvent.click(within(row).getByRole('checkbox'));
    fireEvent.click(await screen.findByTestId('inc-bulk-cancel'));
    const ok = await screen.findByTestId('chg-bulk-cancel-ok');
    expect((ok as HTMLButtonElement).disabled).toBe(true); // a cancel says why
    fireEvent.change(screen.getByTestId('chg-bulk-cancel-reason'), {
      target: { value: 'Superseded by CHG-9' },
    });
    fireEvent.click(ok);
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes/bulk')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/changes/bulk')[0]?.body).toMatchObject({
      action: 'cancel',
      changes: { reason_text: 'Superseded by CHG-9' },
      record_ids: [CHG_ID],
    });
  });

  it('partial REQ-CHG-101: picked changes close together; assign, take, close, cancel and trash, and skips say why', async () => {
    const JOB_ID = '01a1a2b3-0000-7000-8000-0000000c0d01';
    window.history.pushState({}, '', '/changes');
    const fake = api({
      'GET /api/v1/changes/settings': {
        body: {
          statuses: [],
          closure_codes: [{ code: 'fixed', labels: null, disabled: false }],
          own_lists: {},
        },
      },
      'POST /api/v1/changes/bulk': {
        status: 202,
        body: {
          id: JOB_ID,
          action: 'close',
          status: 'queued',
          total: 1,
          processed: 0,
          done_count: 0,
          skipped_count: 0,
          results: [],
          created_at: '2027-03-01T00:00:00Z',
          started_at: null,
          finished_at: null,
        },
      },
      [`GET /api/v1/changes/bulk-jobs/${JOB_ID}`]: {
        body: {
          id: JOB_ID,
          action: 'close',
          status: 'done',
          total: 1,
          processed: 1,
          done_count: 0,
          skipped_count: 1,
          results: [
            {
              id: CHG_ID,
              display_id: 'CHG-7',
              outcome: 'skipped',
              code: 'stage_move_refused',
              params: { reason: 'children_open', reasons: 'children_open' },
            },
          ],
          created_at: '2027-03-01T00:00:00Z',
          started_at: '2027-03-01T00:00:01Z',
          finished_at: '2027-03-01T00:00:02Z',
        },
      },
    });
    render(<App />);
    const row = await screen.findByTestId('change-row-CHG-7');
    fireEvent.click(within(row).getByRole('checkbox'));
    expect((await screen.findByTestId('inc-selected')).textContent).toBe('1 change selected');
    // Cancel and trash since WP-046a S1 (0141); edit and resolve are not the change list's.
    for (const action of ['close', 'assign', 'take', 'cancel', 'delete']) {
      expect(screen.getByTestId(`inc-bulk-${action}`)).toBeTruthy();
    }
    for (const action of ['edit', 'resolve']) {
      expect(screen.queryByTestId(`inc-bulk-${action}`)).toBeNull();
    }
    fireEvent.click(screen.getByTestId('inc-bulk-close'));
    await choose('chg-bulk-closure-code', 'Fixed');
    fireEvent.change(screen.getByTestId('chg-bulk-closing-text'), {
      target: { value: 'Done in the window.' },
    });
    fireEvent.click(screen.getByTestId('chg-bulk-close-ok'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes/bulk')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/changes/bulk')[0]?.body).toEqual({
      action: 'close',
      changes: { closure_code: 'fixed', resolution: 'Done in the window.' },
      record_ids: [CHG_ID],
      all_matching: false,
    });
    const drawer = await screen.findByTestId('inc-bulk-progress');
    const skipped = await within(drawer).findByTestId('inc-bulk-skipped-CHG-7');
    expect(skipped.textContent).toContain('Close or cancel its child changes and releases first.');
    expect(within(skipped).getByRole('link').getAttribute('href')).toBe(`/changes/${CHG_ID}`);
    expect(within(drawer).getByText('1 change was skipped')).toBeTruthy();
  });

  it('partial REQ-CHG-101: take runs on the change list’s own bulk route, in change words', async () => {
    window.history.pushState({}, '', '/changes');
    const fake = api({
      'POST /api/v1/changes/bulk': {
        status: 202,
        body: {
          id: 'job-take',
          action: 'take',
          status: 'queued',
          total: 1,
          processed: 0,
          done_count: 0,
          skipped_count: 0,
          results: [],
          created_at: '2027-03-01T00:00:00Z',
          started_at: null,
          finished_at: null,
        },
      },
    });
    render(<App />);
    const row = await screen.findByTestId('change-row-CHG-7');
    fireEvent.click(within(row).getByRole('checkbox'));
    fireEvent.click(await screen.findByTestId('inc-bulk-take'));
    const dialog = await screen.findByTestId('inc-bulk-dialog');
    expect(dialog.textContent).toContain(
      'You become the change owner of each change you can take.',
    );
    expect(dialog.textContent).toContain('Take 1 change');
    fireEvent.click(screen.getByTestId('inc-bulk-start'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes/bulk')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/changes/bulk')[0]?.body).toMatchObject({
      action: 'take',
      record_ids: [CHG_ID],
    });
    // Never the incident settings or routes from the change list.
    expect(fake.calls.filter((c) => c.path.startsWith('/api/v1/incidents/'))).toEqual([]);
  });

  it('template B: a new change from the default template, once, then its risk questionnaire', async () => {
    window.history.pushState({}, '', '/changes/new');
    const fake = api();
    render(<App />);
    expect(await screen.findByTestId('change-path')).toBeTruthy();
    const save = screen.getByTestId('change-save');
    expect(save).toHaveProperty('disabled', true); // no title yet
    fireEvent.change(screen.getByTestId('change-subject'), {
      target: { value: 'Core switch firmware 9.3' },
    });
    await choose('change-reason', 'Security fix');
    fireEvent.click(screen.getByTestId('change-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes')).toHaveLength(1);
    });
    const [made] = fake.find('POST', '/api/v1/changes');
    expect(made?.headers.get('Idempotency-Key')).toBeTruthy();
    expect(made?.body).toMatchObject({
      subject: 'Core switch firmware 9.3',
      template_id: TEMPLATE_ID,
      change_reason: 'security_fix',
    });
    // It opens on the Risk tab: the questionnaire is the template's, so the change comes first.
    expect(await screen.findByTestId('change-risk')).toBeTruthy();
    expect(window.location.search).toBe('?tab=risk');
  });

  // Raised from a CI (lane B's WP-053 S5c Raise menu): `?ci=` links it once it is known, shown by
  // its name only; unknown, unseen or without the CMDB in the plan, nothing is linked, quietly.
  const CI_ID = '01a1a2b3-0000-7000-8000-0000000c1c1c';
  const coreSwitch = { id: CI_ID, name: 'Core switch 1', display_id: 'CI-12' } as Ci;

  it('?ci= links a known CI: its name on the form, ci_ids on create', async () => {
    window.history.pushState({}, '', `/changes/new?ci=${CI_ID}`);
    const fake = api({ [`GET /api/v1/cmdb/cis/${CI_ID}`]: { body: coreSwitch } });
    render(<App />);
    expect((await screen.findByTestId('raised-from-ci')).textContent).toBe('Core switch 1');
    expect(document.body.textContent).not.toContain(CI_ID); // never its ID (rule d)
    fireEvent.change(screen.getByTestId('change-subject'), { target: { value: 'Firmware' } });
    fireEvent.click(screen.getByTestId('change-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/changes')[0]?.body).toMatchObject({ ci_ids: [CI_ID] });
  });

  it('?ci= that is unknown, or a plan without the CMDB, links nothing and says nothing', async () => {
    window.history.pushState({}, '', `/changes/new?ci=${CI_ID}`);
    const fake = api({ [`GET /api/v1/cmdb/cis/${CI_ID}`]: { status: 404, body: {} } });
    const { unmount } = render(<App />);
    await waitFor(() => {
      expect(fake.find('GET', `/api/v1/cmdb/cis/${CI_ID}`).length).toBeGreaterThan(0);
    });
    fireEvent.change(await screen.findByTestId('change-subject'), { target: { value: 'Patch' } });
    fireEvent.click(screen.getByTestId('change-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/changes')[0]?.body).not.toHaveProperty('ci_ids');
    expect(screen.queryByTestId('raised-from-ci')).toBeNull();
    expect(document.querySelector('.ant-message-notice')).toBeNull();
    unmount();
    restore();
    const noCmdb = fakeEntitlements();
    window.history.pushState({}, '', `/changes/new?ci=${CI_ID}`);
    const plain = api({
      'GET /api/v1/entitlements': {
        body: { ...noCmdb, features: noCmdb.features.filter((f) => f !== 'cmdb') },
      },
      [`GET /api/v1/cmdb/cis/${CI_ID}`]: { body: coreSwitch },
    });
    render(<App />);
    expect(await screen.findByTestId('change-subject')).toBeTruthy();
    expect(plain.find('GET', `/api/v1/cmdb/cis/${CI_ID}`)).toHaveLength(0); // never asked
    expect(screen.queryByTestId('raised-from-ci')).toBeNull();
  });

  it('an unknown ?template= falls back to the default template, quietly (lane A, #404)', async () => {
    window.history.pushState({}, '', '/changes/new?template=01a1a2b3-0000-7000-8000-0000000dead0');
    const fake = api();
    render(<App />);
    // The default's path shows and the form can be sent, as with no template asked for.
    expect(await screen.findByTestId('change-path')).toBeTruthy();
    fireEvent.change(screen.getByTestId('change-subject'), { target: { value: 'Patch' } });
    expect(screen.getByTestId('change-save')).toHaveProperty('disabled', false);
    fireEvent.click(screen.getByTestId('change-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/changes')[0]?.body).toMatchObject({
      template_id: TEMPLATE_ID,
    });
  });

  it('VMQA-49: every tab the change shows opens when chosen (none falls back to Details)', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}`);
    api();
    render(<App />);
    const tabs = await screen.findByTestId('change-tabs');
    const keys = [...tabs.querySelectorAll('[data-node-key]')].map(
      (node) => node.getAttribute('data-node-key') ?? '',
    );
    expect(keys).toContain('cis'); // the CMDB is licensed here: the tab VMQA-49 lost
    for (const key of keys) {
      const tab = tabs.querySelector(`[data-node-key="${key}"] .ant-tabs-tab-btn`);
      if (tab === null) throw new Error(`no tab ${key}`);
      fireEvent.click(tab);
      await waitFor(() => {
        expect(tabs.querySelector('.ant-tabs-tab-active')?.getAttribute('data-node-key')).toBe(key);
      });
      expect(new URLSearchParams(window.location.search).get('tab')).toBe(
        key === 'details' ? null : key,
      );
    }
  });

  it('template A: the rail, one primary move, and a plan the move needs is named, not typed', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}`);
    api();
    render(<App />);
    expect(await screen.findByTestId('change-stages')).toBeTruthy();
    expect(screen.getByTestId('change-emergency')).toBeTruthy();
    expect(screen.getByTestId('change-props').textContent).toContain('Normal');
    // Canceling is never beside the positive move: it is under More.
    const moves = screen.getByTestId('change-moves');
    expect(within(moves).queryByTestId('move-closure_canceled')).toBeNull();
    fireEvent.click(within(moves).getByTestId('move-planning_awaiting_approval'));
    const dialog = await screen.findByTestId('move-dialog');
    expect(within(dialog).getByTestId('move-plan-backout').textContent).toContain('Backout plan');
    expect(screen.getByTestId('move-ok')).toHaveProperty('disabled', true);
  });

  it('lane C (#844 smoke): an open move dialog follows the refreshed stages, so a plan written meanwhile unblocks it', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    try {
      let written = false;
      const unblocked = {
        ...panel,
        moves: panel.moves.map((m) =>
          m.to_status === 'planning_awaiting_approval' ? { ...m, missing: [] } : m,
        ),
      };
      window.history.pushState({}, '', `/changes/${CHG_ID}`);
      const fake = api({
        [`GET /api/v1/changes/${CHG_ID}/stages`]: () => ({ body: written ? unblocked : panel }),
      });
      render(<App />);
      const moves = await screen.findByTestId('change-moves');
      fireEvent.click(within(moves).getByTestId('move-planning_awaiting_approval'));
      await screen.findByTestId('move-dialog');
      expect(screen.getByTestId('move-ok')).toHaveProperty('disabled', true);
      await waitFor(() => {
        expect(realtime.channels()).toContain(`t:${fakeSession().tenant.id}:wi:${CHG_ID}`);
      });
      // The backout plan is written (here, by the refresh that follows it): the dialog follows.
      written = true;
      const before = fake.find('GET', `/api/v1/changes/${CHG_ID}/stages`).length;
      act(() => {
        realtime.publish(`:wi:${CHG_ID}`, { type: 'refresh', ids: [] });
      });
      await waitFor(() => {
        expect(fake.find('GET', `/api/v1/changes/${CHG_ID}/stages`).length).toBeGreaterThan(before);
      });
      await waitFor(() => {
        expect(screen.getByTestId('move-ok')).toHaveProperty('disabled', false);
      });
      expect(screen.queryByTestId('move-plan-backout')).toBeNull();
    } finally {
      setDefaultClientFactory(inertClientFactory);
    }
  });

  it('QA P5-06: a refusal in the open move dialog goes once the change is updated elsewhere', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    try {
      let version = change.version;
      const unblocked = {
        ...panel,
        moves: panel.moves.map((m) =>
          m.to_status === 'planning_awaiting_approval' ? { ...m, missing: [] } : m,
        ),
      };
      window.history.pushState({}, '', `/changes/${CHG_ID}`);
      api({
        [`GET /api/v1/changes/${CHG_ID}`]: () => ({
          body: { ...change, version },
          headers: { ETag: `"${String(version)}"` },
        }),
        [`GET /api/v1/changes/${CHG_ID}/stages`]: { body: unblocked },
        [`POST /api/v1/changes/${CHG_ID}/moves`]: {
          status: 409,
          // The server refuses a move as stage_move_refused, naming the guard's reason.
          body: problem(409, 'stage_move_refused', {
            params: { reason: 'outcome_required', reasons: 'outcome_required', count: 1 },
          }),
        },
      });
      render(<App />);
      const moves = await screen.findByTestId('change-moves');
      fireEvent.click(within(moves).getByTestId('move-planning_awaiting_approval'));
      fireEvent.click(await screen.findByTestId('move-ok'));
      const dialog = await screen.findByTestId('move-dialog');
      const refused = await within(dialog).findByText(/./, { selector: '.ant-alert-message' });
      const words = refused.textContent;
      await waitFor(() => {
        expect(realtime.channels()).toContain(`t:${fakeSession().tenant.id}:wi:${CHG_ID}`);
      });
      version += 1; // set in another tab
      act(() => {
        realtime.publish(`:wi:${CHG_ID}`, { type: 'work_items.work_item.updated', ids: [CHG_ID] });
      });
      await waitFor(() => {
        expect(within(screen.getByTestId('move-dialog')).queryByText(words)).toBeNull();
      });
    } finally {
      setDefaultClientFactory(inertClientFactory);
    }
  });

  it('partial REQ-CHG-057: the questionnaire scores as you answer; the assessment carries the details version', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}?tab=risk`);
    const fake = api({
      [`PUT /api/v1/changes/${CHG_ID}/risk/assessment`]: {
        body: { ...details, version: 4, risk: 'medium', risk_score: 4 },
      },
    });
    render(<App />);
    const risk = await screen.findByTestId('change-risk');
    expect(screen.getByTestId('change-risk-save')).toHaveProperty('disabled', true);
    // QA P5-04: a question ends with its own "?", never "?:".
    const labels = [...risk.querySelectorAll('.ant-form-item-label > label')];
    expect(labels.length).toBeGreaterThan(0);
    expect(labels.every((l) => l.classList.contains('ant-form-item-no-colon'))).toBe(true);
    fireEvent.click(within(risk).getByLabelText('The whole organisation'));
    fireEvent.click(within(risk).getByLabelText('No'));
    expect(risk.textContent).toContain('Score: 4');
    expect(screen.getByTestId('change-risk-level').textContent).toContain('Medium');
    fireEvent.click(screen.getByTestId('change-risk-save'));
    await waitFor(() => {
      expect(fake.find('PUT', `/api/v1/changes/${CHG_ID}/risk/assessment`)).toHaveLength(1);
    });
    const [sent] = fake.find('PUT', `/api/v1/changes/${CHG_ID}/risk/assessment`);
    expect(sent?.headers.get('If-Match')).toBe('"3"');
    expect(sent?.body).toEqual({ answers: { affected: 'organisation', critical: 'no' } });
  });

  it('partial REQ-CHG-060: setting the risk by hand asks why before it saves', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}`);
    const fake = api({
      [`PATCH /api/v1/changes/${CHG_ID}/details`]: {
        body: { ...details, version: 4, risk: 'high', risk_chosen: 'high' },
      },
      // Nothing approved yet: the new risk sends no stage back.
      [`POST /api/v1/changes/${CHG_ID}/approvals/reapproval-preview`]: { body: [] },
    });
    render(<App />);
    await screen.findByTestId('change-details');
    await choose('change-risk-chosen', 'High');
    const save = await screen.findByTestId('change-details-save');
    expect(save).toHaveProperty('disabled', true);
    fireEvent.change(screen.getByTestId('change-risk-reason'), {
      target: { value: 'Touches the payment core' },
    });
    fireEvent.click(screen.getByTestId('change-details-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/changes/${CHG_ID}/details`)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', `/api/v1/changes/${CHG_ID}/details`);
    expect(sent?.headers.get('If-Match')).toBe('"3"');
    expect(sent?.body).toEqual({ risk_chosen: 'high', risk_reason: 'Touches the payment core' });
  });

  it('partial REQ-CHG-053: a new risk that sends an approved stage back says so before saving', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}`);
    const fake = api({
      [`POST /api/v1/changes/${CHG_ID}/approvals/reapproval-preview`]: {
        body: [
          {
            stage: 'cab_review',
            changes: [{ field: 'risk', before: 'low', after: 'high', effect: 'restart' }],
          },
        ],
      },
      [`PATCH /api/v1/changes/${CHG_ID}/details`]: {
        body: { ...details, version: 4, risk: 'high', risk_chosen: 'high' },
      },
    });
    render(<App />);
    await screen.findByTestId('change-details');
    await choose('change-risk-chosen', 'High');
    fireEvent.change(await screen.findByTestId('change-risk-reason'), {
      target: { value: 'Touches the payment core' },
    });
    fireEvent.click(screen.getByTestId('change-details-save'));
    const warning = await screen.findByTestId('reapproval-warning');
    expect(warning.textContent).toContain('CAB review');
    expect(fake.find('PATCH', `/api/v1/changes/${CHG_ID}/details`)).toHaveLength(0);
    expect(
      fake.find('POST', `/api/v1/changes/${CHG_ID}/approvals/reapproval-preview`)[0]?.body,
    ).toEqual({ risk: 'high' });
    fireEvent.click(screen.getByTestId('reapproval-ok'));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/changes/${CHG_ID}/details`)).toHaveLength(1);
    });
  });

  it('QA-2026-11-11 F-02: the roles tab names the change\'s own requester, not "Nobody yet"', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}?tab=roles`);
    const SANA = '01a1a2b3-0000-7000-8000-00000000aa01';
    api({
      [`GET /api/v1/changes/${CHG_ID}/roles`]: {
        body: {
          version: 4,
          roles: [
            {
              code: 'requester',
              labels: null,
              single: true,
              system: true,
              disabled: false,
              user_ids: [SANA],
              group_ids: [],
              from_record: true,
            },
          ],
          people: { [SANA]: 'Sana Malik' },
        },
      },
    });
    render(<App />);
    const holder = await screen.findByTestId('change-role-requester-holder');
    expect(holder.textContent).toContain('Sana Malik');
    expect(holder.textContent).toContain('Set in the details panel');
    expect(screen.getByTestId('change-roles').textContent).not.toContain('Nobody yet');
  });

  it('QA P5-05: a role held by several gets its people picked, its groups kept', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}?tab=roles`);
    const SANA = '01a1a2b3-0000-7000-8000-00000000aa01';
    const ALI = '01a1a2b3-0000-7000-8000-00000000aa02';
    const DESK = '01a1a2b3-0000-7000-8000-00000000ab01';
    const fake = api({
      [`GET /api/v1/changes/${CHG_ID}/roles`]: {
        body: {
          version: 4,
          roles: [
            {
              code: 'change_manager',
              labels: null,
              single: false,
              system: true,
              disabled: false,
              user_ids: [SANA],
              group_ids: [DESK],
              from_record: false,
            },
          ],
          people: { [SANA]: 'Sana Malik' },
        },
      },
      'GET /api/v1/changes/roles/change_manager/candidates': {
        body: [{ id: ALI, name: 'Ali Raza' }],
      },
      [`PUT /api/v1/changes/${CHG_ID}/roles/change_manager`]: { body: {} },
    });
    render(<App />);
    const row = await screen.findByTestId('change-role-change_manager');
    expect(row.textContent).toContain('Sana Malik'); // a holder by name, never an ID
    fireEvent.mouseDown(within(row).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Ali Raza'));
    await waitFor(() => {
      expect(fake.find('PUT', `/api/v1/changes/${CHG_ID}/roles/change_manager`)).toHaveLength(1);
    });
    expect(fake.find('PUT', `/api/v1/changes/${CHG_ID}/roles/change_manager`)[0]?.body).toEqual({
      user_ids: [SANA, ALI],
      group_ids: [DESK],
    });
  });

  it('a channel catch-up (§8.3) refetches the change and its shared conversation', async () => {
    // The conversation panel keeps its own key, outside the change's detail key: `covers` names it.
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    try {
      window.history.pushState({}, '', `/changes/${CHG_ID}?tab=conversation`);
      const path = `/api/v1/changes/${CHG_ID}/conversation`;
      const fake = api({
        [`GET ${path}`]: { body: { items: [], people: {}, next_cursor: null } },
      });
      render(<App />);
      await screen.findByTestId('change-stages');
      await waitFor(() => {
        expect(fake.find('GET', path).length).toBeGreaterThan(0);
        expect(realtime.channels()).toContain(`t:${fakeSession().tenant.id}:wi:${CHG_ID}`);
      });
      const [record, talk] = [
        fake.find('GET', `/api/v1/changes/${CHG_ID}`).length,
        fake.find('GET', path).length,
      ];
      act(() => {
        realtime.publish(`:wi:${CHG_ID}`, { type: 'refresh', ids: [] });
      });
      await waitFor(() => {
        expect(fake.find('GET', `/api/v1/changes/${CHG_ID}`).length).toBeGreaterThan(record);
        expect(fake.find('GET', path).length).toBeGreaterThan(talk);
      });
    } finally {
      setDefaultClientFactory(inertClientFactory);
    }
  });

  it('QA-2026-11-11 F-03: history shows labels and local times, never codes, UTC or bookkeeping', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}?tab=history`);
    api({
      [`GET /api/v1/changes/${CHG_ID}/history`]: {
        body: {
          items: [
            {
              change_id: 'h-1',
              version: 2,
              kind: 'updated',
              occurred_at: '2026-11-11T14:18:00Z',
              actor_type: 'user',
              actor_id: null,
              actor_name: 'Sana Malik',
              source: 'ui',
              reason: null,
              automation: null,
              changes: [
                { field: 'risk', old: null, new: 'very_high' },
                { field: 'risk_answers', old: null, new: { affected: 'organisation' } },
                { field: 'risk_version', old: null, new: 1 },
                { field: 'scheduled_start', old: null, new: '2026-11-17T21:00:00+00:00' },
                { field: 'change_reason', old: null, new: 'security_fix' },
                { field: 'stage', old: 'planning', new: 'submission' },
                { field: 'reapproval_restarted', old: null, new: ['risk'] },
                { field: 'task.extra_cost', old: null, new: null, hidden: true },
              ],
            },
          ],
          next_cursor: null,
          people: {},
        },
      },
    });
    render(<App />);
    const entry = await screen.findByTestId('inc-history-entry');
    const text = entry.textContent;
    expect(text).toContain('Very high');
    expect(text).not.toContain('very_high');
    expect(text).toContain('Risk assessment answers');
    expect(text).not.toMatch(/Risk Version|risk_version/);
    expect(text).not.toContain('2026-11-17T21:00');
    expect(text).not.toContain('+00:00');
    expect(text).not.toContain('security_fix');
    // The re-check (2d848b42): a stage by its name, and a send-back as one sentence.
    expect(text).toContain('from Planning to Submission');
    expect(text).not.toMatch(/planning to submission|because of to/);
    expect(text).toContain('Sana Malik sent it back for approval again because Risk changed');
    // A task's extra cost not the reader's to see (lane B's #398 review): only that it changed.
    expect(text).toContain('Sana Malik changed Extra cost');
  });

  it('QA-2026-11-11 F-01: a form that remounts keeps its Idempotency-Key, so a repeat never duplicates', async () => {
    window.history.pushState({}, '', '/changes/new');
    const fake = api({
      'POST /api/v1/changes': {
        status: 503,
        body: {
          type: 'urn:supportx:problem:service_unavailable',
          title: 'Service Unavailable',
          status: 503,
          code: 'service_unavailable',
          message_key: 'errors.service_unavailable',
          params: {},
          errors: [],
        },
      },
    });
    const fill = async () => {
      expect(await screen.findByTestId('change-path')).toBeTruthy();
      fireEvent.change(screen.getByTestId('change-subject'), {
        target: { value: 'Core switch firmware 9.3' },
      });
      fireEvent.click(screen.getByTestId('change-save'));
    };
    const first = render(<App />);
    await fill();
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes')).toHaveLength(1);
    });
    first.unmount(); // the page remounts (a banner, a session refetch)
    render(<App />);
    await fill();
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/changes')).toHaveLength(2);
    });
    const [one, two] = fake.find('POST', '/api/v1/changes');
    expect(one?.headers.get('Idempotency-Key')).toBeTruthy();
    expect(two?.headers.get('Idempotency-Key')).toBe(one?.headers.get('Idempotency-Key'));
  });

  it('QA-2026-11-11 F-09: in Submission the primary move is the step forward, never a paused one', async () => {
    window.history.pushState({}, '', `/changes/${CHG_ID}`);
    const move = (to_status: string) => ({
      to_status,
      to_stage: 'submission',
      lands_in: to_status,
      reason_mode: 'none',
      reason_list: null,
      required_fields: [],
      allowed: true,
      reason: null,
      missing: [],
    });
    const status = (code: string, category: string) => ({
      code,
      category,
      colour: '#1677ff',
      labels: null,
      system: false,
      disabled: false,
      resume_on_requester_reply: false,
    });
    api({
      [`GET /api/v1/changes/${CHG_ID}`]: {
        body: { ...change, stage: 'submission', status: 'submission_submitted' },
        headers: { ETag: '"4"' },
      },
      [`GET /api/v1/changes/${CHG_ID}/stages`]: {
        body: {
          ...panel,
          stage: 'submission',
          moves: [move('submission_more_info'), move('submission_awaiting_acceptance')],
        },
      },
      'GET /api/v1/changes/settings': {
        body: {
          statuses: [
            status('submission_submitted', 'open'),
            status('submission_more_info', 'paused'),
            status('submission_awaiting_acceptance', 'open'),
          ],
          closure_codes: [],
          own_lists: {},
        },
      },
    });
    render(<App />);
    const moves = await screen.findByTestId('change-moves');
    await waitFor(() => {
      expect(within(moves).queryByTestId('move-submission_awaiting_acceptance')).not.toBeNull();
    });
    expect(within(moves).queryByTestId('move-submission_more_info')).toBeNull(); // under More
  });

  it("QA 2026-11-12 F-01: a bulk job's list refresh for changes refetches the list", async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    try {
      window.history.pushState({}, '', '/changes');
      const fake = api();
      render(<App />);
      await screen.findByTestId('change-row-CHG-7');
      const lists = () => listCalls(fake, '/api/v1/changes').length;
      await waitFor(() => {
        expect(lists()).toBeGreaterThan(0);
      });
      const before = lists();
      act(() => {
        // Another type's batch leaves the changes list alone.
        realtime.publish(':broadcast', { type: 'work_items.lists_changed', ids: ['incident'] });
      });
      expect(lists()).toBe(before);
      act(() => {
        realtime.publish(':broadcast', { type: 'work_items.lists_changed', ids: ['change'] });
      });
      await waitFor(() => {
        expect(lists()).toBeGreaterThan(before);
      });
    } finally {
      setDefaultClientFactory(inertClientFactory);
    }
  });

  it('QA 2026-11-12 F-08: picked changes that are already cancelled offer only the trash', async () => {
    window.history.pushState({}, '', '/changes');
    api({
      'GET /api/v1/changes': {
        body: {
          items: [{ ...change, status: 'closure_canceled', status_category: 'canceled' }],
          next_cursor: null,
          has_more: false,
          people: {},
        },
      },
    });
    render(<App />);
    const row = await screen.findByTestId('change-row-CHG-7');
    fireEvent.click(within(row).getByRole('checkbox'));
    expect(await screen.findByTestId('inc-bulk-delete')).toBeDefined();
    for (const action of ['take', 'assign', 'close', 'cancel']) {
      expect(screen.queryByTestId(`inc-bulk-${action}`)).toBeNull();
    }
  });
});
