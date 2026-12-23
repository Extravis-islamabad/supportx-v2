import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { CatalogItem, Feature } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';

import { App } from './App';

// WP-047a S1: quantity (REQ-SR-014, Professional), needed-by and the expected date (REQ-SR-015),
// "request again" (REQ-SR-016) and the subject from the item's template, in the portal.

const CAT = '01a1a2b3-0000-7000-8000-00000000ca71';
const ITEM = '01a1a2b3-0000-7000-8000-00000000c171';
const SR = '01a1a2b3-0000-7000-8000-00000000c571';
const session = fakeSession({ user_type: 'requester', roles: ['requester'] });

const item: CatalogItem = {
  id: ITEM,
  kind: 'service',
  names: { en: 'Monitor' },
  summaries: {},
  descriptions: {},
  keywords: {},
  icon: null,
  category_id: CAT,
  extra_category_ids: [],
  template_id: null,
  audience: 'everyone',
  status: 'published',
  unpublished: false,
  published_version: null,
  enabled: true,
  publish_at: null,
  retire_at: null,
  published_at: '2026-11-04T08:00:00Z',
  owner_id: null,
  featured: true,
  sort_order: 0,
  subject_template: null,
  requesters_see_approval: true,
  price_period: 'once',
  charge_to: 'requested_for_department',
  starter: false,
  questions: [
    {
      key: 'size',
      restarts_approval: false,
      label: { en: 'Size' },
      kind: 'text',
      required: true,
      options: [],
      option_labels: {},
      help: {},
      default: null,
      shown_to: ['requester', 'technician', 'approver'],
    },
  ],
  approval: null,
  plan: [],
  default_priority: 'p3',
  requester_sets_priority: false,
  sla_policy_id: null,
  group_id: null,
  technician_id: null,
  technician_after_approval: false,
  count_approval_time: false,
  auto_fulfil: true,
  max_quantity: 3,
  asks_needed_by: true,
  missing_translations: [],
  can_manage: false,
  version: 1,
  expected_delivery: {
    amount: 3,
    unit: 'business_days',
    around_the_clock: false,
    at: '2026-11-24T10:00:00Z',
  },
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function api(routes: Record<string, unknown> = {}, features?: Feature[]) {
  const fake = fakeApi({
    'GET /api/v1/auth/me': { body: session },
    'GET /api/v1/entitlements': {
      body: features === undefined ? fakeEntitlements() : fakeEntitlements({ features }),
    },
    'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
    'GET /api/v1/catalog/categories': { body: [] },
    'GET /api/v1/catalog/items': { body: [item] },
    [`GET /api/v1/catalog/items/${ITEM}`]: { body: item },
    'GET /api/v1/portal/incidents/on-behalf-people': { body: [] },
    'POST /api/v1/service-requests': {
      status: 201,
      body: { id: SR, display_id: 'SR-71' },
    },
    ...routes,
  });
  restore = fake.restore;
  return fake;
}

describe('raising a request in the portal (WP-047a S1)', () => {
  it('asks a quantity up to the item maximum and shows the expected date', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api();
    render(<App />);
    const quantity = await screen.findByTestId('portal-cat-quantity');
    expect(screen.getByTestId('portal-cat-expected').textContent).toContain('Expected delivery');
    // One delivery line (the coordinator's review): the date alone for a days-long SLA, and no
    // second "usually within" line beside it.
    expect(screen.getByTestId('portal-cat-expected').textContent).not.toMatch(/\d{2}:\d{2}/);
    expect(screen.queryByTestId('portal-cat-delivery')).toBeNull();
    expect(screen.getByTestId('portal-cat-needed-by')).toBeDefined();
    const input = quantity instanceof HTMLInputElement ? quantity : quantity.querySelector('input');
    if (input === null) throw new Error('no quantity input');
    fireEvent.change(input, { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('Size'), { target: { value: '27 inch' } });
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const body = fake.find('POST', '/api/v1/service-requests')[0]?.body as Record<string, unknown>;
    expect(body.quantity).toBe(2);
    expect(body.subject).toBe('Monitor');
  });

  it('on Essentials (no catalogue feature) asks no quantity', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api({}, ['incident', 'service_request', 'knowledge', 'sla']);
    render(<App />);
    await screen.findByTestId('portal-cat-form');
    expect(screen.queryByTestId('portal-cat-quantity')).toBeNull();
    expect(screen.getByTestId('portal-cat-needed-by')).toBeDefined(); // Essentials keeps it
  });

  it('request again fills the earlier answers and says what it left out', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}?again=${SR}`);
    api({
      [`GET /api/v1/portal/service-requests/${SR}/request-again`]: {
        body: {
          catalog_item_id: ITEM,
          available: true,
          reason: null,
          answers: { size: '24 inch' },
          dropped: ['colour'],
        },
      },
    });
    render(<App />);
    expect((await screen.findByTestId('portal-cat-again-dropped')).textContent).toContain(
      '1 earlier answer no longer applies',
    );
    await waitFor(() => {
      expect(screen.getByLabelText<HTMLInputElement>('Size').value).toBe('24 inch');
    });
  });

  it('a templated subject is left to the server when none is typed', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api({
      [`GET /api/v1/catalog/items/${ITEM}`]: {
        body: { ...item, subject_template: 'Monitor {size}' },
      },
    });
    render(<App />);
    const subject = await screen.findByTestId('portal-cat-subject');
    expect((subject as HTMLInputElement).value).toBe('');
    fireEvent.change(screen.getByLabelText('Size'), { target: { value: '27 inch' } });
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const body = fake.find('POST', '/api/v1/service-requests')[0]?.body as Record<string, unknown>;
    expect('subject' in body).toBe(false);
  });
});

describe('request again on a past request (REQ-SR-016)', () => {
  const record = {
    id: SR,
    display_id: 'SR-71',
    subject: 'Monitor',
    portal_status: 'closed',
    reach: 'own',
    requester_id: session.user.id,
    on_behalf_of_id: null,
    catalog_item_id: ITEM,
    answers: { size: '24 inch' },
    approval_status: 'not_needed',
    quantity: null,
    needed_by: null,
    expected_delivery_at: null,
    needed_earlier: false,
    created_at: '2026-11-03T09:00:00Z',
    updated_at: '2026-11-03T10:00:00Z',
    resolution: null,
    resolution_due_at: null,
    version: 2,
  };
  const routes = {
    [`GET /api/v1/portal/service-requests/${SR}`]: { body: record },
    [`GET /api/v1/portal/service-requests/${SR}/steps`]: {
      body: { items: [], done: 0, total: 0 },
    },
    [`GET /api/v1/service-requests/${SR}/approvals`]: { body: [] },
    [`GET /api/v1/portal/service-requests/${SR}/conversation`]: { body: { items: [] } },
  };

  it('offers it on your own request', async () => {
    window.history.pushState({}, '', `/service-requests/${SR}`);
    api({
      ...routes,
      [`GET /api/v1/portal/service-requests/${SR}/request-again`]: {
        body: { catalog_item_id: ITEM, available: true, reason: null, answers: {}, dropped: [] },
      },
    });
    render(<App />);
    expect((await screen.findByTestId('portal-request-again')).textContent).toBe('Request again');
  });

  it('disables it with the reason when the item is retired (AC3)', async () => {
    window.history.pushState({}, '', `/service-requests/${SR}`);
    api({
      ...routes,
      [`GET /api/v1/portal/service-requests/${SR}/request-again`]: {
        body: {
          catalog_item_id: ITEM,
          available: false,
          reason: 'catalog_item_retired',
          answers: {},
          dropped: [],
        },
      },
    });
    render(<App />);
    const disabled = await screen.findByTestId('portal-request-again-disabled');
    expect(disabled.querySelector('button')?.disabled).toBe(true);
  });
});

describe('after submitting, what happens next (REQ-PRT-006)', () => {
  it("names the manager, gives the SLA's delivery date and offers to view the request", async () => {
    const MANAGER = '01a1a2b3-0000-7000-8000-00000000aa01';
    window.history.pushState({}, '', `/service-requests/${SR}?submitted=1`);
    api({
      [`GET /api/v1/portal/service-requests/${SR}`]: {
        body: {
          id: SR,
          display_id: 'SR-72',
          subject: 'Laptop',
          portal_status: 'waiting_for_approval',
          reach: 'own',
          requester_id: session.user.id,
          on_behalf_of_id: null,
          catalog_item_id: ITEM,
          answers: {},
          approval_status: 'pending',
          quantity: null,
          needed_by: null,
          expected_delivery_at: '2026-12-10T09:00:00Z',
          needed_earlier: false,
          created_at: '2026-12-04T09:00:00Z',
          updated_at: '2026-12-04T09:00:00Z',
          resolution: null,
          resolution_due_at: null,
          version: 1,
        },
      },
      [`GET /api/v1/portal/service-requests/${SR}/steps`]: {
        body: { items: [], done: 0, total: 0 },
      },
      [`GET /api/v1/service-requests/${SR}/approvals`]: {
        body: {
          items: [{ id: 'ap-1', state: 'pending', approver_id: MANAGER, origin: 'manager' }],
          people: { [MANAGER]: { id: MANAGER, display_name: 'Sara Khan' } },
        },
      },
      [`GET /api/v1/portal/service-requests/${SR}/conversation`]: { body: { items: [] } },
    });
    render(<App />);
    expect((await screen.findByTestId('portal-next-approval')).textContent).toContain(
      'your manager, Sara Khan',
    );
    expect(screen.getByTestId('portal-next-due')).toBeDefined(); // the SLA's delivery (AC2)
    expect(screen.getByTestId('portal-next-view').getAttribute('href')).toBe(
      `/service-requests/${SR}`,
    );
  });
});

describe('the approvals card on a request (R-09)', () => {
  it('names who decided, when and why; hides a private comment and replaced rows', async () => {
    const SARA = '01a1a2b3-0000-7000-8000-00000000aa01';
    const OMAR = '01a1a2b3-0000-7000-8000-00000000aa02';
    window.history.pushState({}, '', `/service-requests/${SR}`);
    const row = (extra: Record<string, unknown>) => ({
      created_at: '2026-12-04T09:00:00Z',
      decided_at: null,
      decided_by: null,
      comment: null,
      comment_private: false,
      origin: 'named',
      ...extra,
    });
    api({
      [`GET /api/v1/portal/service-requests/${SR}`]: {
        body: {
          id: SR,
          display_id: 'SR-72',
          subject: 'Laptop',
          portal_status: 'in_progress',
          reach: 'own',
          requester_id: session.user.id,
          on_behalf_of_id: null,
          catalog_item_id: ITEM,
          answers: {},
          approval_status: 'approved',
          quantity: null,
          needed_by: null,
          expected_delivery_at: null,
          needed_earlier: false,
          created_at: '2026-12-04T09:00:00Z',
          updated_at: '2026-12-05T09:00:00Z',
          resolution: null,
          resolution_due_at: null,
          version: 2,
        },
      },
      [`GET /api/v1/portal/service-requests/${SR}/steps`]: {
        body: {
          items: [
            { position: 1, title: 'Order the laptop', done: true },
            { position: 2, title: 'Set it up', done: false },
            { position: 3, title: 'Hand it over', done: false },
          ],
          done: 1,
          total: 3,
        },
      },
      [`GET /api/v1/service-requests/${SR}/approvals`]: {
        body: {
          items: [
            row({
              id: 'ap-1',
              state: 'approved',
              approver_id: SARA,
              decided_by: SARA,
              decided_at: '2026-12-05T08:30:00Z',
              comment: 'Fine by me',
            }),
            row({
              id: 'ap-2',
              state: 'approved',
              approver_id: OMAR,
              decided_by: OMAR,
              decided_at: '2026-12-05T08:45:00Z',
              comment: 'Budget code checked',
              comment_private: true,
            }),
            row({ id: 'ap-3', state: 'replaced', approver_id: OMAR }),
          ],
          people: {
            [SARA]: { id: SARA, display_name: 'Sara Khan' },
            [OMAR]: { id: OMAR, display_name: 'Omar Ali' },
          },
        },
      },
      [`GET /api/v1/portal/service-requests/${SR}/conversation`]: { body: { items: [] } },
    });
    render(<App />);
    const card = await screen.findByTestId('portal-service-request-approvals');
    const sara = within(card).getByTestId('portal-approval-ap-1');
    expect(within(sara).getByText('Approved')).toBeDefined();
    // QA-1223-2: the shared tones (readable in light: Ant Design's green tag read 2.21:1).
    expect(within(sara).getByTestId('portal-approval-state-ap-1').getAttribute('data-tone')).toBe(
      'success',
    );
    expect(within(sara).getByText('Sara Khan')).toBeDefined();
    expect(sara.textContent).toContain('Decided');
    expect(within(sara).getByText('Fine by me')).toBeDefined();
    const omar = within(card).getByTestId('portal-approval-ap-2');
    expect(within(omar).queryByText('Budget code checked')).toBeNull(); // private to the approvers
    expect(within(card).queryByTestId('portal-approval-ap-3')).toBeNull(); // replaced
    // R-10: in progress, the first open step is the one being worked on; the rest come next.
    const steps = screen.getByTestId('portal-service-request-steps');
    expect(within(steps).getByTestId('portal-step-1-finish').textContent).toBe('Done');
    expect(within(steps).getByTestId('portal-step-2-process').textContent).toBe('In progress');
    // QA-1223-1: only the first open step comes next; the one after it is later.
    expect(within(steps).getByTestId('portal-step-3-wait').textContent).toBe('Later');
  });
});

describe('report an issue from My assets (REQ-PRT-011 AC1)', () => {
  it('opens the report form with the asset filled in', async () => {
    window.history.pushState({}, '', '/requests/new?asset=01a1a2b3-0000-7000-8000-00000000ab01');
    const fake = api({
      'GET /api/v1/assets/picker': {
        body: [{ id: '01a1a2b3-0000-7000-8000-00000000ab01', tag: 'AST-9', name: 'Laptop' }],
      },
    });
    render(<App />);
    const field = await screen.findByTestId('portal-report-assets');
    // Named by its tag and name at once, never by its ID (rule 5d).
    expect(await within(field).findByText('AST-9 · Laptop')).toBeDefined();
    expect(field.textContent).not.toContain('01a1a2b3-0000-7000-8000-00000000ab01');
    expect(fake.find('GET', '/api/v1/assets/picker').length).toBeGreaterThan(0);
  });
});

describe("an asset link that is not the person's (lane C, rule 5d)", () => {
  it('shows no ID and preselects nothing', async () => {
    const UNKNOWN = '01a1a2b3-0000-7000-8000-00000000ab99';
    window.history.pushState({}, '', `/requests/new?asset=${UNKNOWN}`);
    api({
      'GET /api/v1/assets/picker': {
        body: [{ id: '01a1a2b3-0000-7000-8000-00000000ab01', tag: 'AST-9', name: 'Laptop' }],
      },
    });
    render(<App />);
    const field = await screen.findByTestId('portal-report-assets');
    await waitFor(() => {
      expect(field.querySelector('.ant-select-selection-item')).toBeNull();
    });
    expect(document.body.textContent).not.toContain(UNKNOWN);
  });
});

describe('the announcements page (REQ-PRT-009)', () => {
  it('lists what is live for the person, on its own page', async () => {
    window.history.pushState({}, '', '/announcements');
    api({
      'GET /api/v1/announcements/feed': {
        body: {
          items: [
            {
              id: 'an-1',
              title: 'Mail is slow',
              body: 'We are on it.',
              severity: 'warning',
              published_at: '2026-12-04T08:00:00Z',
              following: false,
            },
          ],
          next_change_in_seconds: null,
        },
      },
    });
    render(<App />);
    expect(await screen.findByTestId('portal-announcement-an-1')).toBeDefined();
  });
});

describe('the conversation on a request (WP-047a S3a; REQ-SR-037)', () => {
  const open = {
    id: SR,
    display_id: 'SR-72',
    subject: 'Monitor',
    portal_status: 'awaiting_approval',
    reach: 'own',
    requester_id: session.user.id,
    on_behalf_of_id: null,
    catalog_item_id: ITEM,
    answers: {},
    approval_status: 'pending',
    quantity: null,
    needed_by: null,
    expected_delivery_at: null,
    needed_earlier: false,
    created_at: '2026-11-03T09:00:00Z',
    updated_at: '2026-11-03T10:00:00Z',
    resolution: null,
    resolution_due_at: null,
    version: 2,
  };

  it("shows the approver's question and sends the requester's answer", async () => {
    window.history.pushState({}, '', `/service-requests/${SR}`);
    const fake = api({
      [`GET /api/v1/portal/service-requests/${SR}`]: { body: open },
      [`GET /api/v1/portal/service-requests/${SR}/steps`]: {
        body: { items: [], done: 0, total: 0 },
      },
      [`GET /api/v1/service-requests/${SR}/approvals`]: { body: [] },
      [`GET /api/v1/portal/service-requests/${SR}/request-again`]: {
        body: { catalog_item_id: ITEM, available: true, reason: null, answers: {}, dropped: [] },
      },
      [`GET /api/v1/portal/service-requests/${SR}/conversation`]: {
        body: {
          items: [
            {
              id: '01a1a2b3-0000-7000-8000-00000000e571',
              kind: 'reply',
              body: '<p>Which size do you need?</p>',
              created_at: '2026-11-24T09:00:00Z',
              author_name: 'Omar Manager',
              by_you: false,
            },
          ],
        },
      },
      [`POST /api/v1/portal/service-requests/${SR}/replies`]: { status: 201, body: open },
    });
    render(<App />);
    const talk = await screen.findByTestId('portal-request-conversation');
    expect(await screen.findByText('Which size do you need?')).toBeDefined();
    expect(talk.textContent).toContain('Omar Manager');
    // R-11: each entry is a message card, the requester's own told apart from the desk's.
    const cards = within(talk).getAllByTestId('portal-message');
    expect(cards.length).toBeGreaterThan(0);
    expect(cards.every((card) => ['true', 'false'].includes(card.dataset.byYou ?? ''))).toBe(true);
    expect(await screen.findByTestId('portal-request-reply-send')).toBeDefined();
    // R-12: the requester's light toolbar: bold, lists and link; no table, code block or headings.
    const reply = screen.getByTestId('portal-request-reply-frame');
    for (const tool of ['rt-bold', 'rt-bullets', 'rt-link']) {
      expect(within(reply).getByTestId(tool)).toBeDefined();
    }
    for (const tool of ['rt-table', 'rt-code-block']) {
      expect(within(reply).queryByTestId(tool)).toBeNull();
    }
    expect(fake.find('GET', `/api/v1/portal/service-requests/${SR}/conversation`)).toHaveLength(1);
  });
});

describe('a request made from mail asks only its missing answers (WP-047a S4)', () => {
  it('REQ-SR-017 AC2: the completion page asks what is missing, then submits', async () => {
    const [size] = item.questions;
    if (size === undefined) throw new Error('the item asks a size');
    const withTwo: CatalogItem = {
      ...item,
      questions: [
        ...item.questions,
        { ...size, key: 'colour', label: { en: 'Colour' }, required: false },
      ],
    };
    window.history.pushState({}, '', `/service-requests/${SR}/complete`);
    const fake = api({
      [`GET /api/v1/catalog/items/${ITEM}`]: { body: withTwo },
      [`GET /api/v1/portal/service-requests/${SR}/missing-answers`]: {
        body: { catalog_item_id: ITEM, missing: ['size'], version: 3 },
      },
      [`PUT /api/v1/portal/service-requests/${SR}/missing-answers`]: {
        body: { id: SR, display_id: 'SR-71' },
      },
    });
    render(<App />);
    await screen.findByTestId('portal-complete');
    expect(screen.queryByLabelText('Colour')).toBeNull(); // only the missing one
    const send = screen.getByTestId('portal-complete-send');
    expect(send).toHaveProperty('disabled', true);
    fireEvent.change(screen.getByLabelText('Size'), { target: { value: '27 inch' } });
    fireEvent.click(send);
    await waitFor(() => {
      expect(
        fake.find('PUT', `/api/v1/portal/service-requests/${SR}/missing-answers`),
      ).toHaveLength(1);
    });
    const sent = fake.find('PUT', `/api/v1/portal/service-requests/${SR}/missing-answers`)[0];
    expect(sent?.body).toEqual({ answers: { size: '27 inch' } });
    expect(sent?.headers.get('If-Match')).toBe('"3"');
  });

  it('a request not waiting for answers says so', async () => {
    window.history.pushState({}, '', `/service-requests/${SR}/complete`);
    api({
      [`GET /api/v1/portal/service-requests/${SR}/missing-answers`]: {
        status: 404,
        body: { code: 'work_item_not_found', message_key: 'errors.work_item_not_found' },
      },
    });
    render(<App />);
    expect(await screen.findByText('This request is not waiting for answers.')).toBeDefined();
  });
});
