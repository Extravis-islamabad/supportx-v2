import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeIncident, fakeIncidentCatalogue } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { rememberTab } from './tabs';
import { clickAction } from '../../test/actions';

// WP-020e: tasks, worklogs and links on the record. Test names cite parity file 01 criteria.

const SESSION_USER = '01900000-0000-7000-8000-000000000101';
const ITEM = fakeIncident();
const PATH = `/api/v1/incidents/${ITEM.id}`;

let restore: () => void = () => undefined;
function api(routes: Record<string, unknown>) {
  const fake = consoleApi({
    routes: {
      'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
      'GET /api/v1/incidents/categories': { body: [] },
      'GET /api/v1/organization/groups': { body: [] },
      'GET /api/v1/organization/sites': { body: [] },
      [`GET ${PATH}`]: { body: ITEM, headers: { ETag: '"1"' } },
      [`GET ${PATH}/tasks`]: { body: { items: [], done: 0, total: 0 } },
      [`GET ${PATH}/worklogs`]: { body: { items: [], minutes: 0, by_owner: [], by_type: [] } },
      [`GET ${PATH}/links`]: { body: [] },
      ...routes,
    } as Parameters<typeof consoleApi>[0] extends { routes?: infer R } | undefined ? R : never,
  });
  restore = fake.restore;
  return fake;
}

function task(title: string, status: string, position: number) {
  return {
    id: `01900000-0000-7000-8000-00000000a00${String(position)}`,
    work_item_id: ITEM.id,
    title,
    description: null,
    owner_id: null,
    group_id: null,
    status,
    priority: 'normal',
    due_at: null,
    done_at: null,
    position,
    version: 1,
    created_at: '2026-10-28T10:00:00Z',
    updated_at: '2026-10-28T10:00:00Z',
  };
}

describe('Incident parts (WP-020e)', () => {
  afterEach(() => {
    restore();
  });

  it('QA 12-14 R5-UX-17: with no tasks, only "No tasks yet" is said, never "Done: 0 of 0"', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'tasks');
    api({ [`GET ${PATH}/tasks`]: { body: { items: [], done: 0, total: 0 } } });
    render(<App />);
    await screen.findByTestId('inc-tasks');
    // The live region stays (the first task added is announced), saying nothing yet.
    expect(screen.getByTestId('inc-tasks-count').textContent).toBe('');
    expect(screen.queryByText(/Done: 0 of 0/)).toBeNull();
  });

  it('REQ-INC-072 AC1: the tasks tab says done over total; a task is added', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'tasks');
    const fake = api({
      [`GET ${PATH}/tasks`]: {
        body: {
          items: [task('Check cable', 'done', 0), task('Swap printer', 'open', 1)],
          done: 1,
          total: 2,
        },
      },
      [`POST ${PATH}/tasks`]: { status: 201, body: task('Order toner', 'open', 2) },
    });
    render(<App />);
    expect((await screen.findByTestId('inc-tab-tasks')).textContent).toBe('Tasks 1/2');
    expect(screen.getByTestId('inc-tasks-count').textContent).toBe('Done: 1 of 2');
    fireEvent.change(screen.getByTestId('inc-task-title'), { target: { value: 'Order toner' } });
    fireEvent.click(screen.getByTestId('inc-task-add'));
    await waitFor(() => {
      expect(fake.find('POST', `${PATH}/tasks`)).toHaveLength(1);
    });
    expect(fake.find('POST', `${PATH}/tasks`)[0]?.body).toMatchObject({
      title: 'Order toner',
      status: 'open',
    });
  });

  it('Haider 2026-11-10 (A8): a disabled Add task says why, reachable by keyboard', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'tasks');
    api({});
    render(<App />);
    const add = await screen.findByTestId('inc-task-add');
    expect((add as HTMLButtonElement).disabled).toBe(true);
    const wrapper = add.closest('[data-testid="disabled-why"]');
    if (wrapper === null) throw new Error('no reason around the disabled button');
    expect(wrapper.getAttribute('tabindex')).toBe('0'); // a keyboard reaches the reason
    fireEvent.mouseEnter(wrapper);
    expect(await screen.findByText('Give the task a title first.')).toBeDefined();
  });

  it('D-154d: a done task says who did it', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'tasks');
    const by = '01900000-0000-7000-8000-0000000003c1';
    api({
      [`GET ${PATH}/tasks`]: {
        body: {
          items: [
            { ...task('Check cable', 'done', 0), done_by: by },
            task('Swap printer', 'open', 1),
          ],
          done: 1,
          total: 2,
        },
      },
      'GET /api/v1/users': {
        body: {
          items: [{ id: by, display_name: 'Omar Farooq', email: 'omar@demo.test' }],
          has_more: false,
          next_cursor: null,
        },
      },
    });
    render(<App />);
    const doneBy = await screen.findByTestId('inc-task-done-by-0');
    await waitFor(() => {
      expect(doneBy.textContent).toBe('Done by Omar Farooq');
    });
    expect(screen.queryByTestId('inc-task-done-by-1')).toBeNull(); // open: nobody did it yet
  });

  it('REQ-INC-072: what is typed while a task saves is kept (found by the e2e in CI)', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'tasks');
    let finish: () => void = () => undefined;
    const fake = api({
      [`GET ${PATH}/tasks`]: { body: { items: [], done: 0, total: 0 } },
      [`POST ${PATH}/tasks`]: async () => {
        await new Promise<void>((resolve) => {
          finish = resolve;
        });
        return { status: 201, body: task('First', 'open', 0) };
      },
    });
    render(<App />);
    const title = await screen.findByTestId<HTMLInputElement>('inc-task-title');
    fireEvent.change(title, { target: { value: 'First' } });
    fireEvent.click(screen.getByTestId('inc-task-add'));
    await waitFor(() => {
      expect(fake.find('POST', `${PATH}/tasks`)).toHaveLength(1);
    });
    fireEvent.change(title, { target: { value: 'Second' } });
    await act(async () => {
      finish();
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    await waitFor(() => {
      expect(screen.getByTestId<HTMLButtonElement>('inc-task-add').disabled).toBe(false);
    });
    expect(title.value).toBe('Second');
  });

  it('REQ-INC-067: no worklog is saved without a start and an end or a duration', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'worklogs');
    api({});
    render(<App />);
    fireEvent.click(await screen.findByTestId('inc-worklog-open'));
    const form = await screen.findByTestId('inc-worklog-form');
    expect(within(form).getByTestId<HTMLButtonElement>('inc-worklog-add').disabled).toBe(true);
    // Disabled only with the reason beside it (Haider, 2026-11-10).
    expect(within(form).getByTestId('inc-worklog-why').textContent).not.toBe('');
  });

  it('Haider 2026-11-10: the worklog footer is Cancel then Log time; Cancel clears and closes', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'worklogs');
    api({});
    render(<App />);
    expect(screen.queryByTestId('inc-worklog-form')).toBeNull(); // closed until asked for
    fireEvent.click(await screen.findByTestId('inc-worklog-open'));
    const form = await screen.findByTestId('inc-worklog-form');
    const buttons = [...form.querySelectorAll('button')].map((b) => b.getAttribute('data-testid'));
    expect(buttons.slice(-2)).toEqual(['inc-worklog-cancel', 'inc-worklog-add']);
    expect(form.querySelectorAll('[data-testid="time-zone-note"]')).toHaveLength(1); // one note
    fireEvent.change(within(form).getByRole('textbox', { name: 'What was done' }), {
      target: { value: 'Swapped the toner' },
    });
    fireEvent.click(within(form).getByTestId('inc-worklog-cancel'));
    expect(screen.queryByTestId('inc-worklog-form')).toBeNull();
    fireEvent.click(screen.getByTestId('inc-worklog-open'));
    const reopened = await screen.findByTestId('inc-worklog-form');
    expect(
      within(reopened).getByRole<HTMLTextAreaElement>('textbox', { name: 'What was done' }).value,
    ).toBe(''); // cleared, not kept
  });

  // WP-046a S3 (REQ-INC-068): money only with the type's cost right; the server decides.
  const WORKLOG = {
    id: '01900000-0000-7000-8000-00000000b001',
    owner_id: SESSION_USER,
    worklog_type: 'fix',
    started_at: '2026-11-12T09:00:00Z',
    ended_at: '2026-11-12T10:30:00Z',
    minutes: 90,
    description: null,
    version: 1,
    created_by: SESSION_USER,
    stage: null,
    billable: true,
    draft: false,
  };

  it('REQ-INC-068 AC2: without the cost right no money shows, only time and billable', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'worklogs');
    api({
      [`GET ${PATH}/worklogs`]: {
        body: {
          items: [
            { ...WORKLOG, money_hidden: true, cost_rate: null, technician_cost: null, costs: [] },
          ],
          minutes: 90,
          by_owner: [],
          by_type: [],
          billable_minutes: 90,
          non_billable_minutes: 0,
          money_hidden: true,
          currency: null,
          technician_cost: null,
          other_cost: null,
          total_cost: null,
        },
      },
    });
    render(<App />);
    const totals = await screen.findByTestId('inc-worklog-totals');
    await waitFor(() => {
      expect(totals.textContent).toContain('Billable time');
    });
    expect(totals.textContent).not.toContain('Total cost');
    expect(screen.queryByTestId(`inc-worklog-cost-${WORKLOG.id}`)).toBeNull();
    fireEvent.click(screen.getByTestId('inc-worklog-open'));
    const form = await screen.findByTestId('inc-worklog-form');
    expect(within(form).getByTestId('inc-worklog-billable')).toBeTruthy();
    expect(within(form).queryByTestId('inc-worklog-costs')).toBeNull(); // no cost entry either
  });

  it('REQ-INC-068 AC1: with the cost right the costs show, and another currency needs its rate', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'worklogs');
    api({
      [`GET ${PATH}/worklogs`]: {
        body: {
          items: [
            {
              ...WORKLOG,
              money_hidden: false,
              cost_rate: '40.00',
              technician_cost: '60.00',
              costs: [],
            },
          ],
          minutes: 90,
          by_owner: [],
          by_type: [],
          billable_minutes: 90,
          non_billable_minutes: 0,
          money_hidden: false,
          currency: 'USD',
          technician_cost: '60.00',
          other_cost: '0.00',
          total_cost: '60.00',
        },
      },
    });
    render(<App />);
    const totals = await screen.findByTestId('inc-worklog-totals');
    await waitFor(() => {
      expect(totals.textContent).toMatch(/USD\s60(?!\d)/);
    });
    expect(screen.getByTestId(`inc-worklog-cost-${WORKLOG.id}`).textContent).toMatch(
      /USD\s60(?!\d)/,
    );
    fireEvent.click(screen.getByTestId('inc-worklog-open'));
    const form = await screen.findByTestId('inc-worklog-form');
    fireEvent.click(within(form).getByTestId('inc-cost-add'));
    expect(within(form).queryByTestId('inc-cost-rate-0')).toBeNull(); // the base currency: no rate
    fireEvent.change(within(form).getByTestId('inc-cost-currency-0'), { target: { value: 'eur' } });
    expect(within(form).getByTestId<HTMLInputElement>('inc-cost-currency-0').value).toBe('EUR');
    expect(within(form).getByTestId('inc-cost-rate-0')).toBeTruthy();
  });

  it('REQ-INC-069: start your timer; stopping opens the worklog form prefilled, logging nothing', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'worklogs');
    const running = {
      id: '01900000-0000-7000-8000-00000000c001',
      work_item_id: ITEM.id,
      started_at: '2026-11-12T09:00:00Z',
      comment: 'Swapping the fuser',
      auto_started: false,
      version: 1,
    };
    let timer: typeof running | null = null;
    const fake = api({
      [`GET ${PATH}/timer`]: () => ({ body: timer }),
      [`POST ${PATH}/timer`]: () => {
        timer = running;
        return { status: 201, body: running };
      },
      [`POST ${PATH}/timer/stop`]: () => {
        timer = null;
        return {
          body: {
            started_at: '2026-11-12T09:00:00Z',
            ended_at: '2026-11-12T09:25:00Z',
            minutes: 25,
            comment: 'Swapping the fuser',
          },
        };
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('inc-timer-start'));
    await waitFor(() => {
      expect(fake.find('POST', `${PATH}/timer`)).toHaveLength(1);
    });
    fireEvent.click(await screen.findByTestId('inc-timer-stop'));
    const form = await screen.findByTestId('inc-worklog-form');
    expect(
      within(form).getByRole<HTMLTextAreaElement>('textbox', { name: 'What was done' }).value,
    ).toBe('Swapping the fuser');
    expect(fake.find('POST', `${PATH}/worklogs`)).toHaveLength(0); // nothing logged yet
  });

  it('REQ-INC-069 AC2: a timer draft shows as such, and its owner confirms it', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'worklogs');
    const draft = {
      id: '01900000-0000-7000-8000-00000000d001',
      owner_id: SESSION_USER,
      worklog_type: 'other',
      started_at: '2026-11-12T09:00:00Z',
      ended_at: '2026-11-12T09:40:00Z',
      minutes: 40,
      description: null,
      version: 1,
      created_by: SESSION_USER,
      stage: null,
      billable: false,
      draft: true,
      money_hidden: true,
      cost_rate: null,
      technician_cost: null,
      costs: [],
    };
    const fake = api({
      [`GET ${PATH}/timer`]: { body: null },
      [`GET ${PATH}/worklogs`]: {
        body: { items: [draft], minutes: 0, by_owner: [], by_type: [], money_hidden: true },
      },
      [`PATCH ${PATH}/worklogs/${draft.id}`]: { body: { ...draft, draft: false, version: 2 } },
    });
    render(<App />);
    expect(await screen.findByTestId(`inc-worklog-draft-${draft.id}`)).toBeTruthy();
    fireEvent.click(screen.getByTestId(`inc-worklog-confirm-${draft.id}`));
    await waitFor(() => {
      expect(fake.find('PATCH', `${PATH}/worklogs/${draft.id}`)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', `${PATH}/worklogs/${draft.id}`);
    expect(sent?.headers.get('If-Match')).toBe('"1"');
    expect(sent?.body).toEqual({ draft: false, worklog_type: 'other' });
  });

  it('REQ-INC-084 AC3: a link to a record you cannot see shows without its ID or subject', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'links');
    api({
      [`GET ${PATH}/links`]: {
        body: [
          {
            id: 'l1',
            kind: 'related',
            relation: 'related',
            other_id: null,
            other_display_id: null,
            other_subject: null,
            comment: null,
            version: 1,
            created_at: '2026-10-28T10:00:00Z',
          },
          {
            id: 'l2',
            kind: 'follows',
            relation: 'followed_by',
            other_id: '01900000-0000-7000-8000-0000000009f9',
            other_display_id: 'INC-9',
            other_subject: 'Printer again',
            comment: 'Same printer',
            version: 1,
            created_at: '2026-10-28T10:00:00Z',
          },
        ],
      },
    });
    render(<App />);
    const hidden = await screen.findByTestId('inc-link-hidden');
    expect(hidden.textContent).toContain('An incident you cannot see');
    expect(hidden.textContent).toContain('Related to');
    const shown = screen.getByTestId('inc-link-INC-9');
    expect(shown.textContent).toContain('Followed by');
    expect(shown.textContent).toContain('INC-9 · Printer again');
    expect(shown.textContent).toContain('Same printer');
  });

  it('QA10-P1-03: a cause has no delete (it is unlinked in its own place); a related link has one', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'links');
    api({
      [`GET ${PATH}/links`]: {
        body: [
          {
            id: 'l3',
            kind: 'caused_by',
            relation: 'caused_by',
            other_id: '01900000-0000-7000-8000-0000000009f4',
            other_display_id: 'PRB-4',
            other_subject: 'VPN drops',
            comment: null,
            version: 1,
            created_at: '2026-10-28T10:00:00Z',
          },
          {
            id: 'l4',
            kind: 'related',
            relation: 'related',
            other_id: '01900000-0000-7000-8000-0000000009f8',
            other_display_id: 'INC-8',
            other_subject: 'Printer',
            comment: null,
            version: 1,
            created_at: '2026-10-28T10:00:00Z',
          },
        ],
      },
    });
    render(<App />);
    expect(await screen.findByTestId('inc-link-PRB-4')).toBeDefined();
    expect(screen.queryByTestId('inc-link-delete-PRB-4')).toBeNull();
    expect(screen.getByTestId('inc-link-delete-INC-8')).toBeDefined();
  });

  it('VMQA-50: a change raised from the incident shows in its links, opening the change, no delete', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'links');
    const CHG = '01900000-0000-7000-8000-0000000009c5';
    api({
      [`GET ${PATH}/links`]: {
        body: [
          {
            id: 'l5',
            kind: 'change_for',
            relation: 'change_raised',
            other_id: CHG,
            other_type: 'change',
            other_display_id: 'CHG-5',
            other_subject: 'Replace the switch',
            comment: null,
            version: 1,
            created_at: '2026-12-25T10:00:00Z',
          },
        ],
      },
    });
    render(<App />);
    const shown = await screen.findByTestId('inc-link-CHG-5');
    expect(shown.textContent).toContain('Change raised');
    expect(within(shown).getByRole('link').getAttribute('href')).toBe(`/changes/${CHG}`);
    // The change's own link: removed from the change, never from here.
    expect(screen.queryByTestId('inc-link-delete-CHG-5')).toBeNull();
  });

  it('VMQA-50: "Raise a change" from the incident opens the change form prefilled from it', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    api({
      'GET /api/v1/changes/prefill': {
        body: { from_record_id: ITEM.id, subject: ITEM.subject, description: null },
      },
    });
    render(<App />);
    await clickAction('inc-op-raise-change');
    await waitFor(() => {
      expect(window.location.pathname).toBe('/changes/new');
    });
    expect(new URLSearchParams(window.location.search).get('from')).toBe(ITEM.id);
  });

  it('REQ-INC-071: the Time tab shows open and paused time, per status, in the hours it says', async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'time');
    api({
      [`GET ${PATH}/time-analysis`]: {
        body: {
          business_hours: true,
          as_of: '2026-11-12T10:00:00Z',
          open_seconds: 3 * 3600,
          paused_seconds: 3600,
          by_status: [
            { key: 'in_progress', seconds: 2 * 3600 },
            { key: 'awaiting_requester', seconds: 3600 },
          ],
          by_group: [{ key: null, seconds: 3 * 3600 }],
          by_technician: [{ key: null, seconds: 3 * 3600 }],
        },
      },
    });
    render(<App />);
    const hours = await screen.findByTestId('inc-time-hours');
    expect(hours.textContent).toContain('working hours'); // AC2: it says which
    const totals = screen.getByTestId('inc-time-totals');
    expect(totals.textContent).toContain('3 h 0 min');
    expect(totals.textContent).toContain('1 h 0 min');
    const statuses = screen.getByTestId('inc-time-status');
    expect(statuses.textContent).toContain('2 h 0 min');
    expect(screen.getByTestId('inc-time-group').textContent).toContain('No group');
    expect(screen.getByTestId('inc-time-technician').textContent).toContain('Nobody');
  });

  it("REQ-INC-071 (lane C's #432 review): a failed time analysis says so, never Loading for ever", async () => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    rememberTab(SESSION_USER, 'time');
    api({ [`GET ${PATH}/time-analysis`]: { status: 500, body: {} } });
    render(<App />);
    expect(
      await screen.findByText('The time analysis could not be loaded. Try again later.'),
    ).toBeTruthy();
  });
});
