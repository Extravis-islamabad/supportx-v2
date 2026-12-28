import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { CatalogItem } from '@supportx/api-client';
import {
  fakeConversationEntry,
  fakeIncident,
  fakeIncidentCatalogue,
  fakeSession,
  problem,
} from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, listCalls } from '../../test/api';
import { actionItem, clickAction } from '../../test/actions';

// WP-030 s1: service requests in the console: the list, raising one from the catalog, one record.

const ITEM_ID = '01a1a2b3-0000-7000-8000-00000000c001';
const SR_ID = '01a1a2b3-0000-7000-8000-00000000c501';

const laptop: CatalogItem = {
  id: ITEM_ID,
  names: { en: 'New laptop', ar: 'حاسوب جديد' },
  summaries: {},
  descriptions: {},
  keywords: {},
  icon: null,
  category_id: null,
  extra_category_ids: [],
  kind: 'service',
  unpublished: false,
  published_version: null,
  template_id: null,
  audience: 'everyone',
  status: 'published',
  enabled: true,
  publish_at: null,
  retire_at: null,
  published_at: null,
  owner_id: null,
  featured: false,
  sort_order: 0,
  subject_template: null,
  requesters_see_approval: true,
  price_period: 'once',
  charge_to: 'requested_for_department',
  starter: false,
  missing_translations: [],
  questions: [
    {
      key: 'model',
      restarts_approval: false,
      label: { en: 'Model' },
      kind: 'choice',
      required: true,
      options: ['air', 'pro'],
    },
  ],
  approval: {
    approvers: [{ kind: 'requested_for_manager', person_id: null }],
    comments_required: false,
    rule: 'any',
    self_approval: false,
    escalate_to: 'backup',
    link_only: false,
  },
  plan: [],
  default_priority: 'p2',
  requester_sets_priority: false,
  sla_policy_id: null,
  group_id: null,
  technician_id: null,
  technician_after_approval: false,
  count_approval_time: false,
  auto_fulfil: true,
  asks_needed_by: false,
  can_manage: true,
  version: 1,
};

const request = fakeIncident({
  id: SR_ID,
  display_id: 'SR-1',
  subject: 'Laptop for Sara',
  status: 'awaiting_approval',
  catalog_item_id: ITEM_ID,
  answers: { model: 'air' },
  approval_status: 'pending',
  priority: 'p2',
  priority_source: 'catalog_item',
});

const APPROVAL_ID = '01a1a2b3-0000-7000-8000-00000000a001';
const MANAGER = '01a1a2b3-0000-7000-8000-00000000b001';
const pendingApproval = {
  id: APPROVAL_ID,
  stage: 1,
  approver_id: MANAGER,
  origin: 'manager',
  route_reason: null,
  state: 'pending',
  decided_at: null,
  decided_by: null,
  channel: null,
  comment: null,
  comment_private: false,
  comments_required: false,
  self_approved: false,
  can_decide: true,
  created_at: '2026-11-04T08:00:00Z',
  version: 1,
};
const approvalsBody = {
  items: [pendingApproval],
  people: { [MANAGER]: { display_name: 'Omar Manager', email: 'omar@example.com' } },
};

// Someone who may see a request's workflows (workflows.run) and the request itself.
const WORKFLOW_RUNNER = fakeSession(
  { roles: ['tenant_admin'] },
  {
    permissions: ['service_requests.view', 'service_requests.edit', 'workflows.run'].map((key) => ({
      key,
      scope: 'all' as const,
      scopes: ['all' as const],
      conditional: false,
    })),
  },
);

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function api(routes: Record<string, unknown> = {}, me?: ReturnType<typeof fakeSession>) {
  const fake = consoleApi({
    ...(me === undefined ? {} : { me }),
    routes: {
      'GET /api/v1/catalog/items': { body: [laptop] },
      [`GET /api/v1/catalog/items/${ITEM_ID}`]: { body: laptop },
      'GET /api/v1/service-requests': {
        body: {
          items: [{ ...request, catalog_item_id: ITEM_ID, approval_status: 'pending' }],
          next_cursor: null,
          has_more: false,
          people: {},
        },
      },
      'GET /api/v1/service-requests/views': {
        body: [
          { view: 'pending_approval', count: 1, capped: false },
          { view: 'awaiting_fulfilment', count: 0, capped: false },
        ],
      },
      [`GET /api/v1/service-requests/${SR_ID}`]: { body: request },
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: { body: approvalsBody },
      [`GET /api/v1/service-requests/${SR_ID}/tasks`]: { body: { items: [], done: 0, total: 0 } },
      ...routes,
    },
  });
  restore = fake.restore;
  return fake;
}

describe('console: service requests', () => {
  it('WP-047a S5 (REQ-SR-053 AC1): the request says what its workflow waits for', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api(
      {
        [`GET /api/v1/automation/workflows/records/service_request/${SR_ID}`]: {
          body: [
            {
              instance: {
                id: '01a1a2b3-0000-7000-8000-0000000e0f11',
                workflow_id: '01a1a2b3-0000-7000-8000-0000000e0f12',
                version_number: 1,
                record_type: 'service_request',
                record_id: SR_ID,
                status: 'waiting',
                failure: null,
                wake_at: null,
                started_how: 'catalog_item',
                started_at: '2026-11-11T10:00:00Z',
                finished_at: null,
                stopped_reason: null,
                version: 2,
              },
              workflow_name: 'Laptop fulfilment',
              definition: { format: 1, nodes: [], links: [], variables: [] },
              current_nodes: ['wait_needed'],
              steps: [],
              waiting_for: [
                { node: 'wait_needed', kind: 'field', fields: ['needed_by'], events: [] },
              ],
            },
          ],
        },
      },
      WORKFLOW_RUNNER,
    );
    render(<App />);
    const banner = await screen.findByTestId('workflow-waiting-wait_needed');
    expect(banner.textContent).toContain('Laptop fulfilment: Waiting for a field');
    expect(banner.textContent).toContain('Fill in Needed by to let it go on.');
  });

  it('QA 12-14 R4-5: the panel names the catalogue item, never its icon alone', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api();
    render(<App />);
    const chip = await screen.findByTestId('sr-panel-item');
    expect(chip.textContent).toContain('New laptop');
    expect(screen.queryByTestId('sr-panel-item-loading')).toBeNull();
  });

  it('QA 12-14 R4-5: a request with no catalogue item never waits on one', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}`]: { body: { ...request, catalog_item_id: null } },
    });
    render(<App />);
    await screen.findByTestId('sr-panel-status');
    expect(screen.queryByTestId('sr-panel-item-loading')).toBeNull();
    expect(screen.queryByTestId('sr-panel-item')).toBeNull();
  });

  it('lists requests with their item and approval status', async () => {
    window.history.pushState({}, '', '/requests');
    api();
    render(<App />);
    const row = (await screen.findByTestId('sr-row-SR-1')).closest('tr');
    expect(row).not.toBeNull();
    expect(within(row as HTMLElement).getByText('New laptop')).toBeDefined();
    // A-15 (Haider 12-17): the status chip says "Awaiting approval" and the approval column
    // "Pending", so the column is never blank while it waits.
    expect(within(row as HTMLElement).getAllByText('Awaiting approval')).toHaveLength(1);
    expect(within(row as HTMLElement).getByText('Pending')).toBeDefined();
    // A-05: no technician yet reads "Unassigned", never a blank cell.
    expect(within(row as HTMLElement).getByTestId('list-unassigned').textContent).toBe(
      'Unassigned',
    );
  });

  it('Haider 2026-11-10: the list is the list template; a resized column is kept under its own settings', async () => {
    window.history.pushState({}, '', '/requests');
    const fake = api({
      'GET /api/v1/service-requests/list-settings/all': {
        body: { view_key: 'all', columns: [], sort: null, page_size: 50, version: null },
      },
      'PUT /api/v1/service-requests/list-settings/all': (call: { body: unknown }) => ({
        body: { view_key: 'all', version: 1, ...(call.body as object) },
        headers: { ETag: '"1"' },
      }),
    });
    render(<App />);
    expect(await screen.findByTestId('sr-filterbar')).toBeDefined(); // the one toolbar
    const [id] = await screen.findAllByRole('separator', { name: /ID/ });
    if (id === undefined) throw new Error('no resize handle on the ID');
    fireEvent.keyDown(id, { key: 'ArrowRight' });
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/service-requests/list-settings/all')).toHaveLength(1);
    });
    const [saved] = fake.find('PUT', '/api/v1/service-requests/list-settings/all');
    const columns = (saved?.body as { columns: { key: string; width: number | null }[] }).columns;
    // One step wider than the width it was drawn at: with the list fitted to its pane (R5-UX-18),
    // an unmeasured pane (jsdom) draws the ID at its minimum, 90.
    expect(columns.find((c) => c.key === 'id')?.width).toBe(106);
    expect(fake.find('PUT', '/api/v1/incidents/list-settings/all')).toHaveLength(0);
  });

  it('narrows the list to an approval view, with its count', async () => {
    window.history.pushState({}, '', '/requests');
    const fake = api();
    render(<App />);
    await screen.findByTestId('sr-row-SR-1');
    fireEvent.mouseDown(screen.getByRole('combobox', { name: 'View' }));
    fireEvent.click(await screen.findByTitle('Pending approval (1)'));
    await waitFor(() => {
      const asked = listCalls(fake, '/api/v1/service-requests');
      expect(asked.some((r) => r.url.searchParams.get('view') === 'pending_approval')).toBe(true);
    });
  });

  it('QA10V-05: the approval filter and the search go to the server as the filter DSL', async () => {
    window.history.pushState({}, '', '/requests');
    const fake = api();
    render(<App />);
    await screen.findByTestId('sr-row-SR-1');
    fireEvent.mouseDown(screen.getByRole('combobox', { name: 'Approval' }));
    fireEvent.click(await screen.findByTitle('Approved'));
    fireEvent.change(
      screen.getByTestId('sr-search').querySelector('input') ?? screen.getByTestId('sr-search'),
      {
        target: { value: 'laptop' },
      },
    );
    await waitFor(() => {
      const filters = listCalls(fake, '/api/v1/service-requests')
        .map((r) => r.url.searchParams.get('filter'))
        .filter((f): f is string => f !== null)
        .map((f) => JSON.parse(f) as unknown);
      expect(filters).toContainEqual({
        and: [
          { field: 'approval_status', op: 'eq', value: 'approved' },
          { field: 'subject', op: 'contains', value: 'laptop' },
        ],
      });
    });
    // Never the old parameter the route does not read.
    expect(
      listCalls(fake, '/api/v1/service-requests').some((r) =>
        r.url.searchParams.has('approval_status'),
      ),
    ).toBe(false);
  });

  it('raises one from the catalog with the form’s answers, once', async () => {
    window.history.pushState({}, '', '/requests/new');
    const fake = api({ 'POST /api/v1/service-requests': { status: 201, body: request } });
    render(<App />);
    fireEvent.click(await screen.findByTestId(`sr-item-${ITEM_ID}`));
    fireEvent.change(await screen.findByTestId('sr-subject'), {
      target: { value: ' Laptop for Sara ' },
    });
    // Up to four choices show as radio buttons (WP-031's question renderer).
    fireEvent.click(screen.getByRole('radio', { name: 'air' }));
    fireEvent.click(screen.getByTestId('sr-send'));
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/requests/${SR_ID}`);
    });
    const [sent] = fake.find('POST', '/api/v1/service-requests');
    expect(sent?.body).toMatchObject({
      subject: 'Laptop for Sara',
      catalog_item_id: ITEM_ID,
      answers: { model: 'air' },
    });
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it('QA P4-04: with a subject template the subject may stay empty, and is left out', async () => {
    window.history.pushState({}, '', `/requests/new?item=${ITEM_ID}`);
    const fake = api({
      [`GET /api/v1/catalog/items/${ITEM_ID}`]: {
        body: { ...laptop, subject_template: 'Laptop {model} for {person}' },
      },
      'POST /api/v1/service-requests': { status: 201, body: request },
    });
    render(<App />);
    expect(await screen.findByText('Leave it empty to build it from the answers.')).toBeTruthy();
    fireEvent.click(screen.getByRole('radio', { name: 'air' }));
    expect(screen.queryByTestId('sr-send-why')).toBeNull();
    fireEvent.click(screen.getByTestId('sr-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const sent = fake.find('POST', '/api/v1/service-requests')[0]?.body as Record<string, unknown>;
    expect('subject' in sent).toBe(false);
  });
  it('QA P4-05: an item not for the chosen person is said at Requested for', async () => {
    window.history.pushState({}, '', `/requests/new?item=${ITEM_ID}`);
    const fake = api({
      'POST /api/v1/service-requests': {
        status: 422,
        body: problem(422, 'validation_failed', {
          errors: [
            {
              field: 'body.for_person',
              code: 'catalog_item_not_for_person',
              message_key: 'errors.field.catalog_item_not_for_person',
              params: {},
            },
          ],
        }),
      },
    });
    render(<App />);
    fireEvent.change(await screen.findByTestId('sr-subject'), { target: { value: 'Laptop' } });
    fireEvent.click(screen.getByRole('radio', { name: 'air' }));
    fireEvent.click(screen.getByTestId('sr-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const field = (
      await screen.findByText("This item isn't available to the person you're requesting for.")
    ).closest('.ant-form-item');
    expect(field?.textContent).toContain('Requested for');
    expect(screen.queryByText('Some fields need your attention.')).toBeNull();
  });

  it('Haider 2026-11-10 (F): the item form is template B, its context first; Raise says what is missing', async () => {
    window.history.pushState({}, '', `/requests/new?item=${ITEM_ID}`);
    api({
      [`GET /api/v1/catalog/items/${ITEM_ID}`]: {
        body: {
          ...laptop,
          plan: [
            { title: { en: 'Order the laptop' }, internal: false, required: true },
            { title: { en: 'Image it' }, internal: true, required: true },
          ],
          expected_delivery: { amount: 3, unit: 'business_days', around_the_clock: false },
        },
      },
    });
    render(<App />);
    const context = await screen.findByTestId('sr-context');
    expect(within(context).getByTestId('sr-context-approval').textContent).toContain(
      "The requester's manager approves this first",
    );
    // F2: how long it usually takes, from the SLA that would apply.
    expect(within(context).getByTestId('sr-context-delivery').textContent).toBe(
      'Usually delivered within 3 working days',
    );
    // What's included: what a requester may see, never the internal steps.
    const included = within(context).getByTestId('sr-context-included').textContent;
    expect(included).toContain('Order the laptop');
    expect(included).not.toContain('Image it');
    // One footer, Cancel before Raise; Raise off only with the reason beside it.
    const footer = screen.getByTestId('sr-new-footer');
    const buttons = [...footer.querySelectorAll('button')].map((b) =>
      b.getAttribute('data-testid'),
    );
    expect(buttons).toEqual(['sr-cancel', 'sr-send']);
    expect(screen.getByTestId<HTMLButtonElement>('sr-send').disabled).toBe(true);
    expect(screen.getByTestId('sr-send-why').textContent).toBe(
      'Give the request a subject to raise it.',
    );
    fireEvent.change(screen.getByTestId('sr-subject'), { target: { value: 'Laptop' } });
    expect(screen.getByTestId('sr-send-why').textContent).toBe(
      'Answer the questions marked as required.',
    );
    fireEvent.click(screen.getByRole('radio', { name: 'air' }));
    expect(screen.queryByTestId('sr-send-why')).toBeNull();
    expect(screen.getByTestId<HTMLButtonElement>('sr-send').disabled).toBe(false);
    // Raised for yourself by default, and the field says so.
    expect(screen.getByTestId('sr-section-request').textContent).toContain('For yourself');
  });

  it('QA10-P1-11: the catalog is a library: a tab per category, each item with its description', async () => {
    window.history.pushState({}, '', '/requests/new');
    const CAT = '01a1a2b3-0000-7000-8000-00000000ca01';
    api({
      'GET /api/v1/catalog/items': {
        // Rich text, as the catalogue editor saves it (QA10V-01: never shown as markup).
        body: [
          {
            ...laptop,
            category_id: CAT,
            descriptions: { en: '<p>A <strong>work</strong> laptop</p>' },
          },
        ],
      },
      'GET /api/v1/catalog/categories': {
        body: [
          {
            id: CAT,
            names: { en: 'Hardware' },
            descriptions: {},
            enabled: true,
            icon: null,
            parent_id: null,
            sort_order: 1,
            version: 1,
          },
        ],
      },
    });
    render(<App />);
    expect(await screen.findByRole('tab', { name: /Hardware/ })).toBeDefined();
    expect(await screen.findByText('A work laptop')).toBeDefined();
    expect(document.body.textContent).not.toContain('<p>');
    expect(document.body.textContent).not.toContain('<strong>');
    expect(screen.getByTestId(`sr-item-${ITEM_ID}`)).toBeDefined();
  });

  it('QA 12-13 R2-7: items are cards with their icon and summary; the keyboard opens one; search filters', async () => {
    window.history.pushState({}, '', '/requests/new');
    const OTHER = '01a1a2b3-0000-7000-8000-0000000000c2';
    api({
      'GET /api/v1/catalog/items': {
        body: [
          { ...laptop, icon: 'laptop', summaries: { en: 'For new starters' } },
          // No summary: the card falls back to the description's words.
          {
            ...laptop,
            id: OTHER,
            names: { en: 'Monitor' },
            descriptions: { en: '<p>A second <em>screen</em></p>' },
          },
        ],
      },
      [`GET /api/v1/catalog/items/${OTHER}`]: { body: { ...laptop, id: OTHER } },
    });
    render(<App />);
    const card = await screen.findByTestId(`sr-item-${ITEM_ID}`);
    expect(card.getAttribute('role')).toBe('button');
    expect(screen.getByTestId(`sr-item-text-${ITEM_ID}`).textContent).toBe('For new starters');
    expect(screen.getByTestId(`sr-item-text-${OTHER}`).textContent).toBe('A second screen');

    fireEvent.change(screen.getByTestId('sr-catalog-search'), { target: { value: 'starters' } });
    await waitFor(() => {
      expect(screen.queryByTestId(`sr-item-${OTHER}`)).toBeNull();
    });
    fireEvent.keyDown(screen.getByTestId(`sr-item-${ITEM_ID}`), { key: 'Enter' });
    expect(await screen.findByTestId('sr-subject')).toBeDefined();
  });

  it('an item in two categories is listed once; an empty category says so', async () => {
    window.history.pushState({}, '', '/requests/new');
    const HW = '01a1a2b3-0000-7000-8000-00000000ca01';
    const OFFICE = '01a1a2b3-0000-7000-8000-00000000ca02';
    const EMPTY = '01a1a2b3-0000-7000-8000-00000000ca03';
    const category = (id: string, name: string, order: number) => ({
      id,
      names: { en: name },
      descriptions: {},
      enabled: true,
      icon: null,
      parent_id: null,
      sort_order: order,
      version: 1,
    });
    api({
      'GET /api/v1/catalog/items': {
        body: [{ ...laptop, category_id: HW, extra_category_ids: [OFFICE] }],
      },
      'GET /api/v1/catalog/categories': {
        body: [
          category(HW, 'Hardware', 1),
          category(OFFICE, 'Office', 2),
          category(EMPTY, 'Moves', 3),
        ],
      },
    });
    render(<App />);
    expect(await screen.findAllByTestId(`sr-item-${ITEM_ID}`)).toHaveLength(1);
    fireEvent.click(screen.getByRole('tab', { name: /Moves/ }));
    expect(await screen.findByText('No requests in this category yet.')).toBeDefined();
  });

  it('D-154 E1: every task done with nobody on it, the request says it is ready to fulfil', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const done = {
      id: 't-1',
      work_item_id: SR_ID,
      title: 'Order the laptop',
      description: null,
      owner_id: null,
      group_id: null,
      status: 'done',
      priority: 'normal',
      due_at: null,
      done_at: '2026-11-10T09:00:00Z',
      done_by: null,
      position: 0,
      from_plan: true,
      required: true,
      internal: false,
      version: 2,
      created_at: '2026-11-10T08:00:00Z',
      updated_at: '2026-11-10T09:00:00Z',
    };
    api({
      [`GET /api/v1/service-requests/${SR_ID}`]: {
        body: { ...request, status: 'in_progress', status_category: 'open', technician_id: null },
      },
      [`GET /api/v1/service-requests/${SR_ID}/tasks`]: {
        body: { items: [done], done: 1, total: 1 },
      },
    });
    render(<App />);
    expect((await screen.findByTestId('sr-ready-to-fulfil')).textContent).toContain(
      'Every task is done, but nobody has taken it yet',
    );
    expect(screen.queryByTestId('sr-ready-to-start')).toBeNull();
  });

  it('A-13: approved, nobody on it, work still to do: it says to take it, never "every task is done"', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}`]: {
        body: {
          ...request,
          status: 'in_progress',
          status_category: 'open',
          technician_id: null,
          approval_status: 'approved',
        },
      },
      [`GET /api/v1/service-requests/${SR_ID}/tasks`]: { body: { items: [], done: 0, total: 0 } },
    });
    render(<App />);
    expect((await screen.findByTestId('sr-ready-to-start')).textContent).toBe(
      'Approved. Take this request to start fulfilment.',
    );
    expect(screen.queryByTestId('sr-ready-to-fulfil')).toBeNull();
  });

  it('Haider E3: the panel shows the service level and who decided each approval', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}`]: {
        body: { ...request, approval_status: 'approved', status: 'in_progress' },
      },
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: {
          items: [
            {
              ...pendingApproval,
              state: 'approved',
              decided_at: '2026-11-04T09:00:00Z',
              decided_by: MANAGER,
            },
          ],
          people: approvalsBody.people,
        },
      },
      [`GET /api/v1/service-requests/${SR_ID}/sla`]: {
        body: {
          policy_id: '01a1a2b3-0000-7000-8000-00000000d001',
          policy_name: 'Requests',
          reason: 'created',
          applied_at: '2026-11-04T08:00:00Z',
          may_set_due_dates: true,
          targets: [],
        },
      },
    });
    render(<App />);
    // The SLA details sit folded under the status card (QA 12-12): open them.
    fireEvent.click(await screen.findByTestId('sr-panel-sla-toggle'));
    const card = await screen.findByTestId('sr-sla-card');
    await waitFor(() => {
      expect(card.textContent).toContain('Requests');
    });
    // Read-only on a request: due dates by hand are incidents' own (no change button).
    expect(card.querySelector('[data-testid$="-change"]')).toBeNull();
    const summary = await screen.findByTestId('sr-approvals-summary');
    expect(summary.textContent).toContain('Approved');
    expect(summary.textContent).toContain('Omar Manager');
    expect(summary.textContent).not.toContain('{{'); // every value given
  });

  it('Haider E2: a request has the incident actions, and a move goes through its own route', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const working = {
      ...request,
      status: 'assigned',
      status_category: 'open',
      technician_id: '01900000-0000-7000-8000-000000000101',
      group_id: 'g-a',
      approval_status: 'approved',
      actions: request.actions.map((a) =>
        a.action === 'start_work' ? { ...a, allowed: true, reason: null } : a,
      ),
      operations: [
        { action: 'assign', allowed: true, reason: null },
        { action: 'take', allowed: false, reason: 'already_yours' },
      ],
    };
    const fake = api({
      [`GET /api/v1/service-requests/${SR_ID}`]: { body: working },
      'GET /api/v1/service-requests/settings': { body: fakeIncidentCatalogue() },
      [`POST /api/v1/service-requests/${SR_ID}/actions/start_work`]: {
        body: { ...working, status: 'in_progress', version: working.version + 1 },
      },
    });
    render(<App />);
    await screen.findByTestId('sr-actions-more');
    // E4: the Conversation tab counts what it lists, as on incidents (the description too).
    expect(screen.getByTestId('sr-tab-conversation').textContent).toBe(
      `Conversation (${String(working.conversation_count + 1)})`,
    );
    // A button when the bar has room, else in More actions: either way it is offered.
    const assign =
      screen.queryByTestId('sr-op-assign') ?? (await actionItem('sr-op-assign', 'sr-actions'));
    expect(assign).toBeDefined();
    fireEvent.keyDown(document.body, { key: 'Escape' });
    // The SLA details sit folded under the status card (QA 12-12): open them, so they load.
    fireEvent.click(await screen.findByTestId('sr-panel-sla-toggle'));
    const slaPath = `/api/v1/service-requests/${SR_ID}/sla`;
    await waitFor(() => {
      expect(fake.find('GET', slaPath).length).toBeGreaterThan(0);
    });
    const slaBefore = fake.find('GET', slaPath).length;
    await clickAction('inc-action-start_work', 'sr-actions');
    await waitFor(() => {
      expect(
        fake.find('POST', `/api/v1/service-requests/${SR_ID}/actions/start_work`),
      ).toHaveLength(1);
    });
    expect(fake.find('POST', `/api/v1/incidents/${SR_ID}/actions/start_work`)).toHaveLength(0);
    // The SLA panel follows a save (lane B, #346: it sits under the request's detail key).
    await waitFor(() => {
      expect(fake.find('GET', slaPath).length).toBeGreaterThan(slaBefore);
    });
  });

  it('shows one request with its item details and approval status', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api();
    render(<App />);
    // One status chip; the pending approval is not said twice (UI pass 3, Haider).
    expect((await screen.findByTestId('sr-status')).textContent).toBe('Awaiting approval');
    // QA10V-13: the dot chip of the other record headers.
    expect(screen.getByTestId('sr-status').querySelector('.ant-badge')).not.toBeNull();
    expect(screen.queryByTestId('sr-approval')).toBeNull();
    // QA10V-13: the requester is a row of the one Properties card, as on incidents.
    expect(within(screen.getByTestId('sr-details')).getByTestId('sr-requester').textContent).toBe(
      'Rana Requester',
    );
    expect(screen.getByTestId('sr-panel').textContent).not.toContain('rana@demo.test');
    fireEvent.click(await screen.findByTestId('sr-tab-details'));
    const answers = await screen.findByTestId('sr-answers');
    await waitFor(() => {
      expect(within(answers).getByText('air')).toBeDefined();
    });
  });

  it('shows the approvals and the approver approves with If-Match', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const fake = api({
      [`POST /api/v1/service-requests/${SR_ID}/approvals/${APPROVAL_ID}/decision`]: {
        body: { ...pendingApproval, state: 'approved', can_decide: false, version: 2 },
      },
    });
    render(<App />);
    const entry = await screen.findByTestId(`sr-approval-${APPROVAL_ID}`);
    expect(within(entry).getByText('Omar Manager')).toBeDefined();
    expect(within(entry).getByTestId('approval-state').textContent).toBe('Waiting');
    fireEvent.click(within(entry).getByTestId('approval-approve'));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(
        fake.find('POST', `/api/v1/service-requests/${SR_ID}/approvals/${APPROVAL_ID}/decision`),
      ).toHaveLength(1);
    });
    const [sent] = fake.find(
      'POST',
      `/api/v1/service-requests/${SR_ID}/approvals/${APPROVAL_ID}/decision`,
    );
    expect(sent?.body).toEqual({ decision: 'approve', comment: null, private: false });
    expect(sent?.headers.get('If-Match')).toBe('"1"');
  });

  it('QA P4-07: a request has a History tab, and its System view never says incident', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const fake = api({
      [`GET /api/v1/service-requests/${SR_ID}/history`]: {
        body: {
          items: [
            {
              change_id: 'c-1',
              version: 2,
              kind: 'updated',
              occurred_at: '2026-11-04T09:00:00Z',
              actor_id: null,
              actor_name: 'Sana Malik',
              actor_type: 'user',
              source: 'ui',
              reason: null,
              automation: null,
              changes: [{ field: 'urgency', old: 'low', new: 'high' }],
            },
          ],
          next_cursor: null,
          people: {},
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: /Conversation/ }));
    fireEvent.click(await screen.findByText('System'));
    expect(await screen.findByText(/Notifications sent about this request/)).toBeTruthy();
    expect(screen.queryByText(/about this incident/)).toBeNull();
    fireEvent.click(screen.getByTestId('sr-tab-history'));
    expect((await screen.findAllByText(/Sana Malik/)).length).toBeGreaterThan(0);
    expect(fake.find('GET', `/api/v1/service-requests/${SR_ID}/history`).length).toBeGreaterThan(0);
  });

  it('a rejection cannot be sent without a reason', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api();
    render(<App />);
    const entry = await screen.findByTestId(`sr-approval-${APPROVAL_ID}`);
    fireEvent.click(within(entry).getByTestId('approval-reject'));
    const dialog = await screen.findByRole('dialog');
    const send = within(dialog).getByRole('button', { name: 'Reject' });
    expect((send as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(within(dialog).getByTestId('approval-comment'), {
      target: { value: 'Not in budget' },
    });
    expect((send as HTMLButtonElement).disabled).toBe(false);
  });

  it('the header drawer lists the approvals waiting for me', async () => {
    window.history.pushState({}, '', '/requests');
    api({
      'GET /api/v1/service-requests/my-approvals': {
        body: {
          items: [
            {
              approval_id: APPROVAL_ID,
              approval_version: 1,
              record_id: SR_ID,
              display_id: 'SR-1',
              subject: 'Laptop for Sara',
              requester_id: MANAGER,
              on_behalf_of_id: null,
              catalog_item_id: ITEM_ID,
              comments_required: false,
              created_at: '2026-11-04T08:00:00Z',
            },
          ],
          people: { [MANAGER]: { display_name: 'Omar Manager', email: 'omar@example.com' } },
        },
      },
    });
    render(<App />);
    const opener = await screen.findByRole('button', { name: '1 approval waiting for you' });
    fireEvent.click(opener);
    const row = await screen.findByTestId('my-approval-SR-1');
    expect(within(row).getByText('For Omar Manager', { exact: false })).toBeDefined();
  });

  it('QA10-P1-08: a problem approval waiting for me counts in the badge and opens its problem', async () => {
    window.history.pushState({}, '', '/requests');
    api({
      'GET /api/v1/problems/my-approvals': {
        body: {
          items: [
            {
              approval_id: APPROVAL_ID,
              approval_version: 1,
              record_id: SR_ID,
              display_id: 'PRB-6',
              subject: 'VPN drops',
              requester_id: MANAGER,
              on_behalf_of_id: null,
              catalog_item_id: null,
              comments_required: false,
              created_at: '2026-11-04T08:00:00Z',
            },
          ],
          people: {},
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: '1 approval waiting for you' }));
    const row = await screen.findByTestId('my-approval-PRB-6');
    expect(within(row).getByRole('link').getAttribute('href')).toBe(`/problems/${SR_ID}`);
    expect(within(row).getByText('Open it to approve or reject', { exact: false })).toBeDefined();
  });

  it('QA P4-14: a tick refused for an empty required field names it and marks it', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const task = {
      id: '01a1a2b3-0000-7000-8000-00000000d003',
      work_item_id: SR_ID,
      title: 'Prepare kit',
      description: null,
      owner_id: null,
      group_id: null,
      status: 'open',
      priority: 'normal',
      due_at: null,
      done_at: null,
      position: 0,
      from_plan: true,
      required: true,
      internal: false,
      kind: 'standard',
      needs_review: false,
      fields: [
        {
          key: 'serial',
          kind: 'text',
          label: { en: 'Serial number' },
          required: true,
          requester_visible: false,
        },
      ],
      field_values: {},
      version: 2,
      created_at: '2026-11-04T08:00:00Z',
      updated_at: '2026-11-04T08:00:00Z',
    };
    api({
      [`GET /api/v1/service-requests/${SR_ID}/tasks`]: {
        body: { items: [task], done: 0, total: 1 },
      },
      [`PATCH /api/v1/service-requests/${SR_ID}/tasks/${task.id}`]: {
        status: 422,
        body: problem(422, 'validation_failed', {
          errors: [
            {
              field: 'body.field_values.serial',
              code: 'task_field_required',
              message_key: 'errors.field.task_field_required',
              params: {},
            },
          ],
        }),
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-tasks'));
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Prepare kit' }));
    expect(await screen.findByText('Fill in Serial number first.')).toBeTruthy();
    const parts = await screen.findByTestId('plan-task-parts');
    expect(within(parts).getByText('Fill this in before completing the task.')).toBeTruthy();
    expect(screen.queryByText('Some fields need your attention.')).toBeNull();
  });
  it('QA P4-06: saved task fields show at once, and the tick after sends the new version', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    let task = {
      id: '01a1a2b3-0000-7000-8000-00000000d002',
      work_item_id: SR_ID,
      title: 'Prepare kit',
      description: null,
      owner_id: null,
      group_id: null,
      status: 'open',
      priority: 'normal',
      due_at: null,
      done_at: null,
      position: 0,
      from_plan: true,
      required: true,
      internal: false,
      kind: 'standard',
      needs_review: false,
      fields: [
        {
          key: 'serial',
          kind: 'text',
          label: { en: 'Serial number' },
          required: false,
          requester_visible: false,
        },
      ],
      field_values: {} as Record<string, string>,
      version: 2,
      created_at: '2026-11-04T08:00:00Z',
      updated_at: '2026-11-04T08:00:00Z',
    };
    const path = `/api/v1/service-requests/${SR_ID}/tasks/${task.id}`;
    const fake = api({
      [`GET /api/v1/service-requests/${SR_ID}/tasks`]: () => ({
        body: { items: [task], done: 0, total: 1 },
      }),
      [`PATCH ${path}`]: () => {
        task = { ...task, field_values: { serial: 'SN-43' }, version: task.version + 1 };
        return { body: task };
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-tasks'));
    fireEvent.click(await screen.findByTestId('sr-task-parts-0'));
    fireEvent.change(await screen.findByLabelText('Serial number'), {
      target: { value: 'SN-43' },
    });
    fireEvent.click(screen.getByTestId('plan-task-save-fields'));
    await waitFor(() => {
      expect(screen.queryByTestId('plan-task-parts')).toBeNull(); // closed on save
    });
    await waitFor(() => {
      expect(fake.find('GET', `/api/v1/service-requests/${SR_ID}/tasks`).length).toBeGreaterThan(1);
    });
    fireEvent.click(screen.getByTestId('sr-task-parts-0'));
    expect((await screen.findByLabelText<HTMLInputElement>('Serial number')).value).toBe('SN-43');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Prepare kit' }));
    await waitFor(() => {
      expect(fake.find('PATCH', path)).toHaveLength(2);
    });
    expect(fake.find('PATCH', path)[1]?.headers.get('If-Match')).toBe('"3"');
  });

  it('ticks a fulfilment task done with If-Match', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const task = {
      id: '01a1a2b3-0000-7000-8000-00000000d001',
      work_item_id: SR_ID,
      title: 'Order the laptop',
      description: null,
      owner_id: null,
      group_id: null,
      status: 'open',
      priority: 'normal',
      due_at: null,
      done_at: null,
      position: 0,
      from_plan: true,
      required: true,
      internal: false,
      version: 2,
      created_at: '2026-11-04T08:00:00Z',
      updated_at: '2026-11-04T08:00:00Z',
    };
    const path = `/api/v1/service-requests/${SR_ID}/tasks/${task.id}`;
    const fake = api({
      [`GET /api/v1/service-requests/${SR_ID}/tasks`]: {
        body: { items: [task], done: 0, total: 1 },
      },
      [`PATCH ${path}`]: { body: { ...task, status: 'done', version: 3 } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-tasks')); // fulfilment is a tab (template A)
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Order the laptop' }));
    await waitFor(() => {
      expect(fake.find('PATCH', path)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', path);
    expect(sent?.body).toEqual({ status: 'done' });
    expect(sent?.headers.get('If-Match')).toBe('"2"');
  });

  it('WP-047a S5: steps that wait show as a flow; a hand-over is never ticked done', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const base = {
      work_item_id: SR_ID,
      description: null,
      owner_id: null,
      group_id: null,
      priority: 'normal',
      due_at: null,
      done_at: null,
      blocked_by: [],
      overdue: false,
      from_plan: true,
      required: true,
      internal: false,
      version: 1,
      created_at: '2026-11-04T08:00:00Z',
      updated_at: '2026-11-04T08:00:00Z',
    };
    const order = {
      ...base,
      id: 't-order',
      title: 'Order',
      status: 'open',
      position: 0,
      depends_on: [],
    };
    const give = {
      ...base,
      id: 't-give',
      title: 'Give the laptop',
      status: 'open',
      position: 1,
      kind: 'asset_handover',
      depends_on: ['t-order'],
      blocked_by: ['t-order'],
    };
    api({
      [`GET /api/v1/service-requests/${SR_ID}/tasks`]: {
        body: { items: [order, give], done: 0, total: 2 },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-tasks'));
    expect((await screen.findByTestId('sr-flow-0')).textContent).toContain('Order');
    expect(screen.getByTestId('sr-flow-1').textContent).toContain('Give the laptop');
    expect(screen.getByTestId('sr-flow-1').textContent).toContain('Waiting');
    const tick = screen.getByRole('checkbox', { name: 'Give the laptop' });
    expect(tick.hasAttribute('disabled')).toBe(true);
    expect(screen.getByTestId('sr-task-parts-1').textContent).toBe('Hand over');
  });
});

describe('console: the service request record (template A)', () => {
  it("QA P1-01: a saved note refreshes the request's own files, not an incident's", async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const fake = api({
      [`GET /api/v1/service-requests/${SR_ID}`]: { body: { ...request, status: 'in_progress' } },
      [`GET /api/v1/service-requests/${SR_ID}/conversation`]: {
        body: { items: [], people: {}, next_cursor: null },
      },
      [`POST /api/v1/service-requests/${SR_ID}/conversation`]: {
        status: 201,
        body: { entry: fakeConversationEntry(), not_notified: [], people: {} },
      },
      [`GET /api/v1/files/records/service_request/${SR_ID}`]: { body: [] },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-conversation'));
    fireEvent.click(await screen.findByTestId('conv-add-note'));
    const composer = await screen.findByTestId('conv-composer');
    const editor = await within(composer).findByTestId('conv-editor');
    // Typing into ProseMirror in jsdom is unreliable; Tiptap hangs its editor on the DOM node.
    const tiptap = (
      editor as HTMLElement & { editor: { commands: { insertContent: (h: string) => void } } }
    ).editor;
    act(() => {
      tiptap.commands.insertContent('Laptop collected');
    });
    await waitFor(() => {
      expect(screen.getByTestId<HTMLButtonElement>('conv-send').disabled).toBe(false);
    });
    const before = fake.find('GET', `/api/v1/files/records/service_request/${SR_ID}`).length;
    fireEvent.click(screen.getByTestId('conv-send'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/service-requests/${SR_ID}/conversation`)).toHaveLength(1);
    });
    // The note's files (moved onto it after the save) show at once: the request's files refetch.
    await waitFor(() => {
      expect(
        fake.find('GET', `/api/v1/files/records/service_request/${SR_ID}`).length,
      ).toBeGreaterThan(before);
    });
    expect(fake.calls.filter((c) => c.path.includes('/records/incident/'))).toEqual([]);
  });

  it("shows the requester and the conversation from the request's own routes", async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const fulfilled = { ...request, status: 'in_progress', approval_status: 'approved' };
    const fake = api({
      [`GET /api/v1/service-requests/${SR_ID}`]: { body: fulfilled },
      [`GET /api/v1/service-requests/${SR_ID}/conversation`]: {
        body: { items: [], people: {}, next_cursor: null },
      },
      [`GET /api/v1/files/records/service_request/${SR_ID}`]: { body: [] },
    });
    render(<App />);
    expect((await screen.findByTestId('sr-status')).textContent).toBe('In progress');
    // A decided approval adds its words in the panel; the requester is there too.
    expect((await screen.findByTestId('sr-approval')).textContent).toBe('Approved');
    expect(screen.getByTestId('sr-panel').textContent).toContain('Requester');
    await waitFor(() => {
      expect(fake.find('GET', `/api/v1/service-requests/${SR_ID}/conversation`)).toHaveLength(1);
    });
    expect(fake.find('GET', `/api/v1/incidents/${SR_ID}/conversation`)).toHaveLength(0);
    // Never an incident path for a request (two 404 toasts, the coordinator's QA of #304):
    // its history, files and every other part come from its own type's routes.
    await waitFor(() => {
      expect(fake.find('GET', `/api/v1/files/records/service_request/${SR_ID}`)).toHaveLength(1);
    });
    const strays = fake.calls.filter(
      (c) =>
        c.path.includes(SR_ID) &&
        (c.path.startsWith('/api/v1/incidents/') || c.path.includes('/records/incident/')),
    );
    expect(strays.map((c) => c.path)).toEqual([]);
  });

  it('WP-047a S1: requests can be picked for a bulk change; ticking a row never opens it', async () => {
    window.history.pushState({}, '', '/requests');
    api();
    render(<App />);
    const row = (await screen.findByTestId('sr-row-SR-1')).closest('tr');
    if (row === null) throw new Error('no row');
    const tick = row.querySelector('input[type="checkbox"]');
    if (tick === null) throw new Error('no checkbox on the row');
    fireEvent.click(tick);
    expect((await screen.findByText('1 request selected')).textContent).toBe('1 request selected');
    expect(window.location.pathname).toBe('/requests');
  });

  it('WP-047a S1: the record shows how many, when needed and when expected, and a sooner need', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}`]: {
        body: {
          ...request,
          quantity: 2,
          needed_by: '2026-11-20T09:00:00Z',
          expected_delivery_at: '2026-11-24T10:00:00Z',
          needed_earlier: true,
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-details'));
    expect((await screen.findByTestId('sr-quantity')).textContent).toBe('2');
    expect(screen.getByTestId('sr-expected').textContent).not.toBe('');
    expect(screen.getByTestId('sr-needed-earlier').textContent).toContain(
      'Needed earlier than expected',
    );
  });
});

// WP-047a S2a (REQ-SR-030, -032): a staged request's approvals on the record.
describe('console: service request stages', () => {
  it('numbers the stages, marks a parallel one and says why one was skipped, in words', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: {
          items: [
            {
              ...pendingApproval,
              id: '01a1a2b3-0000-7000-8000-00000000a011',
              approver_id: null,
              origin: 'administrators',
              state: 'skipped',
              skip_reason: 'condition_not_met',
              condition: { field: 'model', op: 'eq', value: 'pro' },
              can_decide: false,
            },
            { ...pendingApproval, stage: 2, branch: 'p2' },
          ],
          people: approvalsBody.people,
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-approvals'));
    const skipped = await screen.findByTestId('sr-approval-01a1a2b3-0000-7000-8000-00000000a011');
    expect(within(skipped).getByTestId('approval-stage').textContent).toBe('Stage 1');
    expect(within(skipped).getByTestId('approval-state').textContent).toBe('Skipped');
    const why = within(skipped).getByTestId('approval-skip-reason').textContent;
    expect(why).toContain('Skipped because its condition did not apply');
    expect(why).toContain('Model is pro'); // the question's label, never its key or a code
    // A skipped stage names nobody: no "approval administrators" on it, and no buttons.
    expect(skipped.textContent).not.toContain('administrators');
    expect(within(skipped).queryByTestId('approval-approve')).toBeNull();
    const waiting = screen.getByTestId(`sr-approval-${APPROVAL_ID}`);
    expect(within(waiting).getByText('Runs in parallel')).toBeDefined();
    expect(within(waiting).getByText('Omar Manager')).toBeDefined();
  });
});

describe('console: automatic approval and changing approvers (WP-047a S2b)', () => {
  it('REQ-SR-033: says which stage or rule approved it automatically, never the keys as codes', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: {
          items: [
            { ...pendingApproval, state: 'approved', can_decide: false },
            {
              ...pendingApproval,
              id: '01a1a2b3-0000-7000-8000-00000000a021',
              stage: 2,
              state: 'approved',
              channel: 'automatic',
              auto_reason: 'approved_earlier',
              auto_ref: 1,
              decided_at: '2026-11-24T09:00:00Z',
              can_decide: false,
            },
            {
              ...pendingApproval,
              id: '01a1a2b3-0000-7000-8000-00000000a022',
              stage: 3,
              approver_id: null,
              origin: 'administrators',
              state: 'approved',
              channel: 'automatic',
              auto_reason: 'rule_matched',
              auto_ref: 1,
              auto_rule: { en: 'Air laptops are pre-approved' },
              auto_keys: ['model'],
              decided_at: '2026-11-24T09:00:00Z',
              can_decide: false,
            },
          ],
          people: approvalsBody.people,
          modify_refused: 'approval_not_running',
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-approvals'));
    const earlier = await screen.findByTestId('sr-approval-01a1a2b3-0000-7000-8000-00000000a021');
    expect(within(earlier).getByTestId('approval-auto-reason').textContent).toBe(
      'Approved automatically: already approved at stage 1',
    );
    const ruled = screen.getByTestId('sr-approval-01a1a2b3-0000-7000-8000-00000000a022');
    const why = within(ruled).getByTestId('approval-auto-reason').textContent;
    expect(why).toContain('Approved automatically: Air laptops are pre-approved');
    expect(why).toContain('Model'); // the question's label
    expect(why).not.toContain('model'); // never its key
  });

  it('REQ-SR-042 AC2: without the right the actions stay visible, disabled, with the reason', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: { ...approvalsBody, modify_refused: 'no_permission' },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-approvals'));
    const add = await screen.findByTestId('approvers-add');
    expect((add as HTMLButtonElement).disabled).toBe(true);
    const replace = screen.getByTestId('approver-replace');
    expect((replace as HTMLButtonElement).disabled).toBe(true);
    fireEvent.mouseEnter(add.closest("[data-testid='disabled-why']") ?? add);
    expect(
      await screen.findByText('You need the right to change approvers to do this.'),
    ).toBeDefined();
  });

  it('REQ-SR-042: replacing an approver sends the person and the reason with If-Match', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const fake = api({
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: { ...approvalsBody, modify_refused: null },
      },
      'GET /api/v1/users': {
        body: {
          items: [
            {
              id: '01a1a2b3-0000-7000-8000-00000000b002',
              display_name: 'Sara Second',
              email: 'sara@example.com',
              status: 'active',
            },
          ],
          next_cursor: null,
          has_more: false,
        },
      },
      [`POST /api/v1/service-requests/${SR_ID}/approvals/${APPROVAL_ID}/replace`]: {
        body: approvalsBody,
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-approvals'));
    fireEvent.click(await screen.findByTestId('approver-replace'));
    const picker = await screen.findByRole('combobox', { name: 'Approver' });
    fireEvent.mouseDown(picker);
    fireEvent.click(await screen.findByText('Sara Second'));
    fireEvent.change(screen.getByTestId('approvers-reason'), {
      target: { value: 'Omar is away' },
    });
    fireEvent.click(screen.getByTestId('approvers-send'));
    await waitFor(() => {
      const [sent] = fake.find(
        'POST',
        `/api/v1/service-requests/${SR_ID}/approvals/${APPROVAL_ID}/replace`,
      );
      expect(sent?.body).toEqual({
        approver_id: '01a1a2b3-0000-7000-8000-00000000b002',
        reason: 'Omar is away',
      });
      expect(sent?.headers.get('If-Match')).toBe(`"${String(request.version)}"`);
    });
  });
});

describe('console: approval reminders, escalation and clarification (WP-047a S3a)', () => {
  const ESCALATED = '01a1a2b3-0000-7000-8000-00000000a031';
  const BACKUP = '01a1a2b3-0000-7000-8000-00000000b031';

  it('REQ-SR-034/-036: an escalated approval names whom it was escalated from', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: {
          items: [
            pendingApproval,
            {
              ...pendingApproval,
              id: ESCALATED,
              approver_id: BACKUP,
              origin: 'escalated',
              escalated_from_id: APPROVAL_ID,
              can_decide: false,
            },
          ],
          people: {
            ...approvalsBody.people,
            [BACKUP]: { display_name: 'Bea Backup', email: 'bea@example.com' },
          },
          modify_refused: null,
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-approvals'));
    const row = await screen.findByTestId(`sr-approval-${ESCALATED}`);
    expect(within(row).getByText('Escalated to')).toBeDefined();
    expect(within(row).getByTestId('approval-escalated-from').textContent).toBe(
      'Added after Omar Manager was reminded without answering',
    );
  });

  it('REQ-SR-037: shows an open question and its answer, in words', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: {
          ...approvalsBody,
          items: [
            {
              ...pendingApproval,
              clarification: {
                id: '01a1a2b3-0000-7000-8000-00000000c031',
                state: 'answered',
                addressee: 'requester',
                asked_by: MANAGER,
                asked_at: '2026-11-24T09:00:00Z',
                ended_at: '2026-11-24T10:00:00Z',
                question: '<p>Which colour?</p>',
                answer: '<p>Silver, please</p>',
              },
            },
          ],
          modify_refused: null,
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-approvals'));
    const asked = await screen.findByTestId('approval-clarification');
    expect(within(asked).getByTestId('approval-clarification-state').textContent).toBe('Answered');
    expect(within(asked).getByText(/Asked of the Requester/)).toBeDefined();
    expect(within(asked).getByTestId('approval-clarification-question').textContent).toBe(
      'Which colour?',
    );
    expect(within(asked).getByTestId('approval-clarification-answer').textContent).toBe(
      'Silver, please',
    );
  });

  it('REQ-SR-037 AC1: asking sends the question and whom it is for, with If-Match', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    const fake = api({
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: { ...approvalsBody, modify_refused: null },
      },
      [`POST /api/v1/service-requests/${SR_ID}/approvals/${APPROVAL_ID}/clarification`]: {
        body: { ...pendingApproval, version: 2 },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-approvals'));
    fireEvent.click(await screen.findByTestId('approval-ask'));
    const send = await screen.findByTestId('clarification-send');
    expect((send as HTMLButtonElement).disabled).toBe(true); // nothing asked yet
    fireEvent.change(screen.getByTestId('clarification-question'), {
      target: { value: '  Which colour?  ' },
    });
    fireEvent.click(screen.getByTestId('clarification-send'));
    await waitFor(() => {
      const [sent] = fake.find(
        'POST',
        `/api/v1/service-requests/${SR_ID}/approvals/${APPROVAL_ID}/clarification`,
      );
      expect(sent?.body).toEqual({ question: 'Which colour?', addressee: 'requester' });
      expect(sent?.headers.get('If-Match')).toBe('"1"');
    });
  });
});

describe('console: approval delegation and restart (WP-047a S3b)', () => {
  const DELEGATE = '01a1a2b3-0000-7000-8000-00000000b041';

  it('REQ-SR-035 AC2 and 041: "A on behalf of B", and an earlier round marked', async () => {
    window.history.pushState({}, '', `/requests/${SR_ID}`);
    api({
      [`GET /api/v1/service-requests/${SR_ID}/approvals`]: {
        body: {
          items: [
            {
              ...pendingApproval,
              state: 'approved',
              decided_by: MANAGER,
              decided_at: '2026-11-24T09:00:00Z',
              channel: 'app',
              round: 1,
              can_decide: false,
            },
            {
              ...pendingApproval,
              id: '01a1a2b3-0000-7000-8000-00000000a041',
              approver_id: DELEGATE,
              on_behalf_of_id: MANAGER,
              state: 'approved',
              decided_by: DELEGATE,
              decided_at: '2026-11-24T10:00:00Z',
              channel: 'app',
              round: 2,
              can_decide: false,
            },
          ],
          people: {
            ...approvalsBody.people,
            [DELEGATE]: { display_name: 'Dana Delegate', email: 'dana@example.com' },
          },
          modify_refused: null,
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('sr-tab-approvals'));
    const earlier = await screen.findByTestId(`sr-approval-${APPROVAL_ID}`);
    expect(within(earlier).getByTestId('approval-earlier-round').textContent).toBe(
      'Round 1 (before a restart)',
    );
    const delegated = screen.getByTestId('sr-approval-01a1a2b3-0000-7000-8000-00000000a041');
    expect(delegated.textContent).toContain('Dana Delegate on behalf of Omar Manager');
    expect(within(delegated).queryByTestId('approval-earlier-round')).toBeNull();
  });
});
