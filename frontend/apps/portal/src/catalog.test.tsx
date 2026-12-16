import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { CatalogItem } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';

import { App } from './App';

// WP-031 s2: the catalog for requesters: browse, search, an item's form (description first,
// the requester's questions only), sent once; a "report a problem" entry opens the incident form.

const CAT = '01a1a2b3-0000-7000-8000-00000000ca01';
const ITEM = '01a1a2b3-0000-7000-8000-00000000c101';
const ENTRY = '01a1a2b3-0000-7000-8000-00000000c102';
const TEMPLATE = '01a1a2b3-0000-7000-8000-00000000t001';
const SR = '01a1a2b3-0000-7000-8000-00000000c501';
const session = fakeSession({ user_type: 'requester', roles: ['requester'] });

const base: Omit<CatalogItem, 'id' | 'names' | 'kind'> = {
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
  review_step: true,
  price_period: 'once',
  charge_to: 'requested_for_department',
  starter: false,
  questions: [],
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
  asks_needed_by: false,
  missing_translations: [],
  can_manage: false,
  version: 1,
};

const reset: CatalogItem = {
  ...base,
  id: ITEM,
  kind: 'service',
  names: { en: 'Password or MFA reset help', ar: 'المساعدة في إعادة تعيين كلمة المرور' },
  summaries: { en: 'Locked out? Try Forgot password? first.' },
  descriptions: { en: '<p>Before you ask: choose Forgot password? on the sign-in page.</p>' },
  questions: [
    {
      key: 'account',
      restarts_approval: false,
      label: { en: 'Which account' },
      kind: 'text',
      required: true,
      options: [],
      option_labels: {},
      help: {},
      default: null,
      shown_to: ['requester', 'technician', 'approver'],
    },
    {
      key: 'checked_identity',
      restarts_approval: false,
      label: { en: 'Identity checked' },
      kind: 'yes_no',
      required: false,
      options: [],
      option_labels: {},
      help: {},
      default: null,
      shown_to: ['technician'],
    },
  ],
};
const printer: CatalogItem = {
  ...base,
  id: ENTRY,
  kind: 'incident_template',
  template_id: TEMPLATE,
  featured: false,
  names: { en: 'The printer does not print' },
};

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function api(routes: Record<string, unknown> = {}) {
  const fake = fakeApi({
    'GET /api/v1/auth/me': { body: session },
    'GET /api/v1/entitlements': { body: fakeEntitlements() },
    'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
    'GET /api/v1/catalog/categories': {
      body: [
        {
          id: CAT,
          names: { en: 'Accounts and access' },
          descriptions: {},
          sort_order: 0,
          parent_id: null,
          icon: 'account',
          enabled: true,
          version: 1,
        },
      ],
    },
    'GET /api/v1/catalog/items': { body: [reset, printer] },
    [`GET /api/v1/catalog/items/${ITEM}`]: { body: reset },
    'GET /api/v1/catalog/items/search': { body: [reset] },
    'GET /api/v1/portal/incidents/on-behalf-people': { body: [] },
    ...routes,
  });
  restore = fake.restore;
  return fake;
}

describe('portal catalog', () => {
  it("lane C's #659 review: typing narrows a site lookup", async () => {
    const where: CatalogItem = {
      ...reset,
      questions: [
        {
          key: 'where',
          restarts_approval: false,
          label: { en: 'Site' },
          kind: 'site',
          required: false,
          options: [],
          option_labels: {},
          help: {},
          default: null,
          shown_to: ['requester'],
        },
      ],
    };
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api({
      [`GET /api/v1/catalog/items/${ITEM}`]: { body: where },
      'GET /api/v1/organization/sites': {
        body: [
          { id: 's1', name: 'Lahore office', kind: 'site' },
          { id: 's2', name: 'Karachi office', kind: 'site' },
        ],
      },
    });
    render(<App />);
    const field = await screen.findByTestId('sr-q-where');
    const input = within(field).getByRole('combobox');
    fireEvent.mouseDown(input);
    expect(await screen.findByTitle('Karachi office')).toBeTruthy();
    fireEvent.change(input, { target: { value: 'lah' } });
    await waitFor(() => {
      expect(screen.queryByTitle('Karachi office')).toBeNull();
    });
    expect(screen.getByTitle('Lahore office')).toBeTruthy();
  });

  it('WP-047b S2b (REQ-CAT-010 AC1): rows are added up to the maximum and sent as rows', async () => {
    const access: CatalogItem = {
      ...reset,
      questions: [
        {
          key: 'people',
          restarts_approval: false,
          label: { en: 'People' },
          kind: 'table',
          required: true,
          options: [],
          option_labels: {},
          help: {},
          default: null,
          shown_to: ['requester'],
          max_rows: 2,
          columns: [
            {
              key: 'name',
              label: { en: 'Name' },
              kind: 'text',
              required: true,
              options: [],
              option_labels: {},
            },
          ],
        },
      ],
    };
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api({
      [`GET /api/v1/catalog/items/${ITEM}`]: { body: access },
      'POST /api/v1/service-requests': {
        status: 201,
        body: { id: SR, display_id: 'SR-9', version: 1 },
      },
    });
    render(<App />);
    const add = await screen.findByTestId('sr-q-people-add');
    fireEvent.click(add);
    fireEvent.change(await screen.findByTestId('sr-q-people-0-name'), {
      target: { value: 'Sara' },
    });
    fireEvent.click(add);
    fireEvent.change(await screen.findByTestId('sr-q-people-1-name'), {
      target: { value: 'Ali' },
    });
    expect(add).toHaveProperty('disabled', true); // two is the most
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    // G6: Send opens "Check your request"; the request goes from there.
    fireEvent.click(await screen.findByTestId('portal-cat-review-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const [sent] = fake.find('POST', '/api/v1/service-requests');
    expect((sent?.body as { answers: Record<string, unknown> }).answers).toEqual({
      people: [{ name: 'Sara' }, { name: 'Ali' }],
    });
  });

  it('WP-047b S2a (REQ-CAT-011 AC1): a rule shows the laptop section only for a laptop; hidden answers are not sent', async () => {
    const q = (key: string, extra: Partial<CatalogItem['questions'][number]>) => ({
      key,
      restarts_approval: false,
      label: { en: key },
      kind: 'text' as const,
      required: false,
      options: [],
      option_labels: {},
      help: {},
      default: null,
      shown_to: ['requester' as const],
      ...extra,
    });
    const laptop: CatalogItem = {
      ...reset,
      questions: [
        q('device', {
          kind: 'choice',
          required: true,
          options: ['laptop', 'desktop'],
          option_labels: { laptop: { en: 'Laptop' }, desktop: { en: 'Desktop' } },
          label: { en: 'Device' },
        }),
        q('ram', { section: 'laptop_options', required: true, label: { en: 'Memory' } }),
      ],
      form_sections: [{ key: 'laptop_options', label: { en: 'Laptop options' }, help: {} }],
      form_rules: [
        {
          id: 'only_laptop',
          when: { field: 'device', op: 'ne', value: 'laptop' },
          then: [{ do: 'hide', field: 'section.laptop_options' }],
        },
      ],
    };
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api({
      [`GET /api/v1/catalog/items/${ITEM}`]: { body: laptop },
      'POST /api/v1/service-requests': {
        status: 201,
        body: { id: SR, display_id: 'SR-9', version: 1 },
      },
    });
    render(<App />);
    // Nothing chosen yet: "not a laptop" holds, so the section is hidden.
    await screen.findByTestId('portal-cat-questions');
    expect(screen.queryByTestId('portal-cat-questions-section-laptop_options')).toBeNull();
    fireEvent.click(screen.getByLabelText('Laptop'));
    const section = await screen.findByTestId('portal-cat-questions-section-laptop_options');
    expect(section.textContent).toContain('Laptop options');
    expect(screen.getByTestId('portal-cat-send')).toHaveProperty('disabled', true); // Memory
    fireEvent.change(screen.getByTestId('sr-q-ram'), { target: { value: '16 GB' } });
    // A desktop after all: the section goes, its answer is not required and not sent.
    fireEvent.click(screen.getByLabelText('Desktop'));
    await waitFor(() => {
      expect(screen.queryByTestId('portal-cat-questions-section-laptop_options')).toBeNull();
    });
    expect(screen.getByTestId('portal-cat-send')).toHaveProperty('disabled', false);
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    // G6: Send opens "Check your request"; the request goes from there.
    fireEvent.click(await screen.findByTestId('portal-cat-review-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const [sent] = fake.find('POST', '/api/v1/service-requests');
    expect((sent?.body as { answers: Record<string, unknown> }).answers).toEqual({
      device: 'desktop',
    });
  });

  it('WP-047b S1: a shown price per month, and the estimate follows the chosen option', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const priced: CatalogItem = {
      ...reset,
      price: '40.00',
      price_period: 'month',
      currency: 'USD',
      questions: [
        {
          key: 'tier',
          label: { en: 'Tier' },
          kind: 'choice',
          required: true,
          options: ['basic', 'plus'],
          option_labels: { basic: { en: 'Basic' }, plus: { en: 'Plus' } },
          option_prices: { plus: '10.00' },
          help: {},
          default: null,
          shown_to: ['requester'],
          restarts_approval: false,
        },
      ],
    };
    api({ [`GET /api/v1/catalog/items/${ITEM}`]: { body: priced } });
    render(<App />);
    expect((await screen.findByTestId('portal-cat-price')).textContent).toBe('$40.00 per month');
    expect(screen.getByTestId('portal-cat-estimate').textContent).toBe(
      'Estimated cost: $40.00 per month',
    );
    fireEvent.click(screen.getByLabelText('Plus'));
    await waitFor(() => {
      expect(screen.getByTestId('portal-cat-estimate').textContent).toBe(
        'Estimated cost: $50.00 per month',
      );
    });
  });

  it('WP-047b S1: no price is shown when the server sends none (D-184: off by default)', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api();
    render(<App />);
    await screen.findByTestId('portal-cat-description');
    expect(screen.queryByTestId('portal-cat-price')).toBeNull();
    expect(screen.queryByTestId('portal-cat-estimate')).toBeNull();
  });

  it('shows the featured items and the categories, and a problem entry opens the incident form', async () => {
    window.history.pushState({}, '', '/catalog');
    api();
    render(<App />);
    expect((await screen.findByTestId(`portal-cat-item-${ITEM}`)).textContent).toContain(
      'Password or MFA reset help',
    );
    expect(await screen.findByTestId(`portal-cat-category-${CAT}`)).toBeDefined();
    fireEvent.click(await screen.findByTestId(`portal-cat-category-${CAT}`));
    const entry = await screen.findByTestId(`portal-cat-item-${ENTRY}`);
    expect(entry.getAttribute('href')).toBe(`/requests/new?template=${TEMPLATE}`);
  });

  it('searches across the catalog', async () => {
    window.history.pushState({}, '', '/catalog');
    const fake = api();
    render(<App />);
    fireEvent.change(await screen.findByTestId('portal-cat-search'), {
      target: { value: 'parol' },
    });
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/catalog/items/search').length).toBeGreaterThan(0);
    });
    expect(await screen.findByTestId(`portal-cat-item-${ITEM}`)).toBeDefined();
  });

  it('a search that finds nothing says so and offers to report an issue', async () => {
    window.history.pushState({}, '', '/catalog');
    api({ 'GET /api/v1/catalog/items/search': { body: [] } });
    render(<App />);
    fireEvent.change(await screen.findByTestId('portal-cat-search'), {
      target: { value: 'zz-nothing' },
    });
    const empty = await screen.findByTestId('portal-cat-no-match');
    expect(empty.textContent).toContain('Try other words');
    fireEvent.click(within(empty).getByTestId('portal-cat-report'));
    await waitFor(() => {
      expect(window.location.pathname).toBe('/requests/new');
    });
  });

  it('an item shows its description before the form and sends only the requester’s answers', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api({
      'POST /api/v1/service-requests': {
        status: 201,
        body: { id: SR, display_id: 'SR-9', version: 1 },
      },
    });
    render(<App />);
    const about = await screen.findByTestId('portal-cat-description');
    expect(about.textContent).toContain('Forgot password?');
    expect(screen.queryByText('Identity checked')).toBeNull(); // technicians only
    const send = screen.getByTestId('portal-cat-send');
    expect(send).toHaveProperty('disabled', true); // a required answer is missing
    fireEvent.change(screen.getByTestId('sr-q-account'), { target: { value: 'sara@demo.test' } });
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    // G6: Send opens "Check your request"; the request goes from there.
    fireEvent.click(await screen.findByTestId('portal-cat-review-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const [sent] = fake.find('POST', '/api/v1/service-requests');
    expect(sent?.body).toMatchObject({
      subject: 'Password or MFA reset help',
      catalog_item_id: ITEM,
      answers: { account: 'sara@demo.test' },
    });
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it('D-237: an item with the review step off sends at once, without "Check your request"', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api({
      [`GET /api/v1/catalog/items/${ITEM}`]: { body: { ...reset, review_step: false } },
      'POST /api/v1/service-requests': {
        status: 201,
        body: { id: SR, display_id: 'SR-9', version: 1 },
      },
    });
    render(<App />);
    await screen.findByTestId('portal-cat-description');
    fireEvent.change(screen.getByTestId('sr-q-account'), { target: { value: 'sara@demo.test' } });
    const send = screen.getByTestId('portal-cat-send');
    expect(send.textContent).toBe('Send the request'); // not "Review your request"
    fireEvent.click(send);
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    expect(screen.queryByTestId('portal-cat-review')).toBeNull();
  });

  it('G6: Send shows "Check your request"; Back keeps the answers; one key for the form', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    let calls = 0;
    const fake = api({
      'POST /api/v1/service-requests': () => {
        calls += 1;
        // The first try fails on the way (a dropped connection): the same form is sent again.
        return calls === 1
          ? {
              status: 503,
              body: {
                status: 503,
                code: 'unavailable',
                message_key: 'errors.unavailable',
                params: {},
                errors: [],
              },
            }
          : { status: 201, body: { id: SR, display_id: 'SR-9', version: 1 } };
      },
    });
    render(<App />);
    await screen.findByTestId('portal-cat-description');
    fireEvent.change(screen.getByTestId('sr-q-account'), { target: { value: 'sara@demo.test' } });
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    // The review: what was answered, nothing sent yet, the focus on its heading.
    const review = await screen.findByTestId('portal-cat-review');
    expect(within(review).getByText('sara@demo.test')).toBeDefined();
    expect(within(review).getByText('For me')).toBeDefined();
    // The approval path as the item gives it: this item has no approval stage.
    expect(within(review).getByTestId('portal-cat-review-approval').textContent).toBe(
      'No approval needed',
    );
    expect(document.activeElement).toBe(screen.getByTestId('portal-cat-review-heading'));
    expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(0);
    fireEvent.click(within(review).getByTestId('portal-cat-review-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    // Back to the form: the answer kept, the focus on Send, and said to screen readers.
    fireEvent.click(screen.getByTestId('portal-cat-review-back'));
    expect(screen.queryByTestId('portal-cat-review')).toBeNull();
    expect(screen.getByTestId<HTMLInputElement>('sr-q-account').value).toBe('sara@demo.test');
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByTestId('portal-cat-send'));
    });
    expect(screen.getByTestId('portal-cat-announce').textContent).toBe(
      'Back to the form; your answers are kept.',
    );
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    fireEvent.click(await screen.findByTestId('portal-cat-review-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(2);
    });
    // One request: the same idempotency key both times (the server makes it once).
    const [first, second] = fake.find('POST', '/api/v1/service-requests');
    expect(second?.headers.get('Idempotency-Key')).toBe(first?.headers.get('Idempotency-Key'));
  });

  it('G6: no approval line where the tenant hides approvals from requesters (REQ-SR-024 AC3)', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api({
      [`GET /api/v1/catalog/items/${ITEM}`]: { body: { ...reset, requesters_see_approval: false } },
    });
    render(<App />);
    await screen.findByTestId('portal-cat-description');
    expect(screen.queryByTestId('portal-cat-approval')).toBeNull();
    fireEvent.change(screen.getByTestId('sr-q-account'), { target: { value: 'sara@demo.test' } });
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    await screen.findByTestId('portal-cat-review');
    expect(screen.queryByTestId('portal-cat-review-approval')).toBeNull();
  });

  it('QA 12-13 P-09: Cancel leaves at once when nothing was typed, and asks first when it was', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api({ [`GET /api/v1/catalog/items/${ITEM}`]: { body: reset } });
    render(<App />);
    // The lazy item route and the item's read can pass the default 1 s on a busy runner (#985's
    // ready run): the first render gets 5 s.
    fireEvent.click(await screen.findByTestId('portal-cat-cancel', {}, { timeout: 5000 }));
    await waitFor(() => {
      expect(window.location.pathname).toBe('/catalog');
    });

    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    window.dispatchEvent(new PopStateEvent('popstate'));
    const subject = await screen.findByTestId('portal-cat-subject', {}, { timeout: 5000 });
    fireEvent.change(subject, { target: { value: 'Locked out again' } });
    fireEvent.click(screen.getByTestId('portal-cat-cancel'));
    const dialog = await screen.findByRole('dialog');
    expect(window.location.pathname).toBe(`/catalog/items/${ITEM}`); // still here, asked first
    fireEvent.click(within(dialog).getByRole('button', { name: 'Keep editing' }));
    expect(window.location.pathname).toBe(`/catalog/items/${ITEM}`);
  });

  it('Haider 2026-11-10 (F): the item says what is included and who approves; Cancel then Send, Send says why it is off', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api({
      [`GET /api/v1/catalog/items/${ITEM}`]: {
        body: {
          ...reset,
          approval: {
            approvers: [{ kind: 'requested_for_manager', person_id: null }],
            comments_required: false,
            self_approval: false,
          },
          plan: [
            { title: { en: 'Check who you are' }, internal: false, required: true },
            { title: { en: 'Unlock in the directory' }, internal: true, required: true },
          ],
          expected_delivery: { amount: 4, unit: 'hours', around_the_clock: false },
        },
      },
    });
    render(<App />);
    const included = (await screen.findByTestId('portal-cat-included')).textContent;
    expect(included).toContain('Check who you are');
    expect(included).not.toContain('Unlock in the directory'); // internal
    expect(screen.getByTestId('portal-cat-approval').textContent).toContain(
      'Your manager approves this first',
    );
    expect(screen.getByTestId('portal-cat-delivery').textContent).toBe(
      'Usually delivered within 4 working hours',
    );
    const footer = screen.getByTestId('portal-cat-footer');
    const buttons = [...footer.querySelectorAll('button')].map((b) =>
      b.getAttribute('data-testid'),
    );
    expect(buttons).toEqual(['portal-cat-cancel', 'portal-cat-send']);
    expect(screen.getByTestId('portal-cat-why').textContent).toBe(
      'Answer the questions marked as required.',
    );
  });

  it('G7: an item card shows its summary on up to two lines, the whole text kept for readers', async () => {
    const long = {
      ...reset,
      summaries: {
        en: 'Work from outside the office over a secure connection, with the same apps and files as at your desk.',
      },
    };
    window.history.pushState({}, '', '/catalog');
    api({ 'GET /api/v1/catalog/items': { body: [long, printer] } });
    render(<App />);
    // A first render: 5 s under a loaded run (as P-09).
    const summary = await screen.findByTestId(`portal-cat-summary-${ITEM}`, {}, { timeout: 5000 });
    expect(summary.textContent).toBe(long.summaries.en); // all of it, never cut in the page
    expect(summary.className).toContain('ant-typography-ellipsis-multiple-line'); // a 2-line clamp
    expect(summary.style.webkitLineClamp).toBe('2');
  });

  it('QA6-PRT-01: category tiles show their icon and item count; items show their icon', async () => {
    window.history.pushState({}, '', '/catalog');
    api();
    render(<App />);
    const tile = await screen.findByTestId(`portal-cat-category-${CAT}`);
    expect(tile.querySelector('[data-icon="account"]')).not.toBeNull();
    await waitFor(() => {
      expect(screen.getByTestId(`portal-cat-count-${CAT}`).textContent).toBe('2 items');
    });
    const item = await screen.findByTestId(`portal-cat-item-${ITEM}`);
    expect(item.querySelector('[data-testid="catalog-icon"]')).not.toBeNull();
  });

  it('QA6-PRT-01: with nothing featured, the most requested items are shown instead', async () => {
    window.history.pushState({}, '', '/catalog');
    const unfeatured = { ...reset, featured: false };
    const fake = api({
      'GET /api/v1/catalog/items': ({ url }: { url: URL }) => ({
        body: url.searchParams.get('featured') === 'true' ? [] : [unfeatured, printer],
      }),
      'GET /api/v1/catalog/items/popular': { body: [unfeatured] },
    });
    render(<App />);
    const section = await screen.findByRole('region', { name: 'Popular' });
    await waitFor(() => {
      expect(section.querySelector(`[data-testid="portal-cat-item-${ITEM}"]`)).not.toBeNull();
    });
    expect(fake.find('GET', '/api/v1/catalog/items/popular').length).toBeGreaterThan(0);
  });

  it('QA6-PRT-01: a request asks "What do you need?", not what is wrong', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api();
    render(<App />);
    await screen.findByTestId('portal-cat-subject');
    expect(screen.getByText('What do you need?')).toBeDefined();
    expect(screen.queryByText('In a few words, what is wrong')).toBeNull();
  });

  it('QA6-PRT-02: the request form sits on a card', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api();
    render(<App />);
    const card = await screen.findByTestId('portal-cat-form');
    expect(card.className).toContain('ant-card');
    expect(card.querySelector('[data-testid="portal-cat-subject"]')).not.toBeNull();
  });
});
