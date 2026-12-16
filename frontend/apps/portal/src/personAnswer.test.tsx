import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { CatalogItem, Feature } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';

import { App } from './App';

// The D-237 person picker: a "person" question on a portal request form searches people by name
// (the server decides whom, in the tenant's scope); the answer sent is the chosen person's ID,
// and the form never shows an ID, even for an answer it has no name for.

const CAT = '01a1a2b3-0000-7000-8000-00000000ca71';
const ITEM = '01a1a2b3-0000-7000-8000-00000000c171';
const SR = '01a1a2b3-0000-7000-8000-00000000c571';
const PERSON = '01a1a2b3-0000-7000-8000-00000000be71';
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
      key: 'who',
      restarts_approval: false,
      label: { en: 'Who needs access' },
      kind: 'person',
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
    'GET /api/v1/portal/people': {
      body: { items: [{ id: PERSON, display_name: 'Sana Near' }] },
    },
    'POST /api/v1/service-requests': {
      status: 201,
      body: { id: SR, display_id: 'SR-71' },
    },
    ...routes,
  });
  restore = fake.restore;
  return fake;
}

describe('a person question on a portal request form (D-237)', () => {
  it('searches by name from two letters and sends the chosen person', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api();
    render(<App />);
    const field = await screen.findByTestId('portal-person-answer');
    const input = field.querySelector('input');
    if (input === null) throw new Error('no search input');
    fireEvent.mouseDown(input);
    fireEvent.change(input, { target: { value: 's' } });
    expect((await screen.findByTestId('portal-person-none')).textContent).toBe(
      'Type at least two letters',
    );
    expect(fake.find('GET', '/api/v1/portal/people')).toHaveLength(0); // one letter: no call
    fireEvent.change(input, { target: { value: 'sana' } });
    fireEvent.click(await screen.findByText('Sana Near'));
    const [call] = fake.find('GET', '/api/v1/portal/people');
    expect(call?.url.searchParams.get('search')).toBe('sana');
    expect([...(call?.url.searchParams.keys() ?? [])]).toEqual(['search']); // no scope: the server's
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const body = fake.find('POST', '/api/v1/service-requests')[0]?.body as {
      answers: Record<string, unknown>;
    };
    expect(body.answers.who).toBe(PERSON);
  });

  it('says so when nobody matches, and never shows an ID', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api({ 'GET /api/v1/portal/people': { body: { items: [] } } });
    render(<App />);
    const field = await screen.findByTestId('portal-person-answer');
    const input = field.querySelector('input');
    if (input === null) throw new Error('no search input');
    fireEvent.mouseDown(input);
    fireEvent.change(input, { target: { value: 'zz' } });
    await waitFor(() => {
      expect(screen.getByTestId('portal-person-none').textContent).toBe(
        'Nobody by that name you can choose. Try another spelling.',
      );
    });
    expect(document.body.textContent).not.toContain(PERSON);
  });
});
