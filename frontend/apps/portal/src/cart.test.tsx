import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { CatalogItem } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from './App';

// WP-047b S4b-2 (REQ-SR-013 AC4): the portal cart. Add to cart checks the line on the server
// first; the header shows the server's count, live; the cart page sends one order.

const ITEM = '01a1a2b3-0000-7000-8000-00000000c101';
const OTHER = '01a1a2b3-0000-7000-8000-00000000c102';
const ORDER = '01a1a2b3-0000-7000-8000-00000000d001';
const session = fakeSession({ user_type: 'requester', roles: ['requester'] });

const MODEL: CatalogItem['questions'][number] = {
  key: 'model',
  restarts_approval: false,
  label: { en: 'Model' },
  kind: 'text',
  required: true,
  options: [],
  option_labels: {},
  help: {},
  default: null,
  shown_to: ['requester'],
};

const item: CatalogItem = {
  id: ITEM,
  kind: 'service',
  names: { en: 'New laptop' },
  summaries: {},
  descriptions: {},
  keywords: {},
  icon: null,
  category_id: null,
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
  questions: [MODEL],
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

const lineOf = (model: string, catalog = ITEM) => ({
  catalog_item_id: catalog,
  answers: { model },
  subject: 'New laptop',
});

function cart(lines: ReturnType<typeof lineOf>[], version = 3) {
  return {
    form_key: 'cart',
    version,
    updated_at: '2026-12-16T09:00:00Z',
    expires_at: '2027-01-15T09:00:00Z',
    unreadable: false,
    values: { lines },
  };
}

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

function api(routes: Record<string, unknown> = {}) {
  const fake = fakeApi({
    'GET /api/v1/auth/me': { body: session },
    'GET /api/v1/entitlements': { body: fakeEntitlements() },
    'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
    [`GET /api/v1/catalog/items/${ITEM}`]: { body: item },
    [`GET /api/v1/catalog/items/${OTHER}`]: {
      body: { ...item, id: OTHER, names: { en: 'Old phone' } },
    },
    'GET /api/v1/portal/incidents/on-behalf-people': { body: [] },
    ...routes,
  });
  restore = fake.restore;
  return fake;
}

async function answer(model: string) {
  fireEvent.change(await screen.findByTestId('sr-q-model'), { target: { value: model } });
}

describe('portal cart', () => {
  it('Add to cart checks the line first, then keeps it in a new cart', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api({
      'POST /api/v1/service-requests/orders/check-line': { status: 204 },
      'PUT /api/v1/drafts/cart': { body: { ...cart([lineOf('air')], 1), values: null } },
    });
    render(<App />);
    await answer('air');
    fireEvent.click(screen.getByTestId('portal-cat-add-to-cart'));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/drafts/cart')).toHaveLength(1);
    });
    const [checked] = fake.find('POST', '/api/v1/service-requests/orders/check-line');
    expect(checked?.body).toEqual({
      catalog_item_id: ITEM,
      answers: { model: 'air' },
      subject: 'New laptop',
    });
    const [kept] = fake.find('PUT', '/api/v1/drafts/cart');
    expect(kept?.headers.get('If-Match')).toBe('"0"'); // no cart yet (404): a new one
    expect(kept?.body).toEqual({ values: { lines: [checked?.body] } });
    expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(0); // nothing raised
    expect(await screen.findByText('Added to your cart.')).toBeTruthy();
  });

  it('Edit from the cart opens the item filled from that line, and Save to cart replaces it', async () => {
    window.history.pushState({}, '', `/catalog/items/${ITEM}?cart=1`);
    const fake = api({
      'GET /api/v1/drafts/cart': { body: cart([lineOf('air'), lineOf('pro')]) },
      'POST /api/v1/service-requests/orders/check-line': { status: 204 },
      'PUT /api/v1/drafts/cart': { body: { ...cart([], 4), values: null } },
    });
    render(<App />);
    const field = await screen.findByTestId('sr-q-model');
    await waitFor(() => {
      expect((field as HTMLInputElement).value).toBe('pro'); // line 1's own answer
    });
    expect(screen.queryByTestId('portal-cat-send')).toBeNull(); // editing a line, not raising
    fireEvent.change(field, { target: { value: 'max' } });
    fireEvent.click(screen.getByTestId('portal-cat-save-line'));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/drafts/cart')).toHaveLength(1);
    });
    const [kept] = fake.find('PUT', '/api/v1/drafts/cart');
    expect(kept?.headers.get('If-Match')).toBe('"3"');
    expect(kept?.body).toEqual({ values: { lines: [lineOf('air'), lineOf('max')] } });
    await waitFor(() => {
      expect(window.location.pathname).toBe('/cart');
    });
  });

  it("an item that asks for files can't go in the cart, and says why", async () => {
    const files: CatalogItem = {
      ...item,
      questions: [
        ...item.questions,
        { ...MODEL, key: 'docs', kind: 'attachment', required: false },
      ],
    };
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    api({ [`GET /api/v1/catalog/items/${ITEM}`]: { body: files } });
    render(<App />);
    await answer('air');
    expect(screen.getByTestId('portal-cat-add-to-cart')).toHaveProperty('disabled', true);
    expect(screen.getByTestId('portal-cat-send')).toHaveProperty('disabled', false); // on its own
  });

  it('the cart lists its items, marks one no longer offered and holds the order back', async () => {
    window.history.pushState({}, '', '/cart');
    const fake = api({
      'GET /api/v1/drafts/cart': { body: cart([lineOf('air'), lineOf('x', OTHER)]) },
      'GET /api/v1/drafts/cart/offered': { body: { offered: [true, false] } },
      'GET /api/v1/drafts/cart/count': { body: { count: 2 } },
      'PUT /api/v1/drafts/cart': { body: { ...cart([lineOf('air')], 4), values: null } },
    });
    render(<App />);
    const rows = await screen.findAllByTestId('portal-cart-line');
    expect(rows).toHaveLength(2);
    const gone = rows[1];
    if (gone === undefined) throw new Error('two rows expected');
    expect(within(gone).getByTestId('portal-cart-not-offered')).toBeTruthy();
    expect(screen.getByTestId('portal-cart-submit')).toHaveProperty('disabled', true);
    expect(screen.getByTestId('portal-cart-expires').textContent).toContain('2027');
    fireEvent.click(within(gone).getByTestId('portal-cart-remove'));
    await waitFor(() => {
      expect(fake.find('PUT', '/api/v1/drafts/cart')).toHaveLength(1);
    });
    const [kept] = fake.find('PUT', '/api/v1/drafts/cart');
    expect(kept?.headers.get('If-Match')).toBe('"3"');
    expect(kept?.body).toEqual({ values: { lines: [lineOf('air')] } });
  });

  it('Submit all sends one order at the cart version and opens it', async () => {
    window.history.pushState({}, '', '/cart');
    const fake = api({
      'GET /api/v1/drafts/cart': { body: cart([lineOf('air'), lineOf('pro')]) },
      'GET /api/v1/drafts/cart/offered': { body: { offered: [true, true] } },
      'POST /api/v1/service-requests/orders': {
        status: 201,
        body: {
          id: ORDER,
          display_id: 'ORD-7',
          status: 'open',
          source: 'cart',
          bundle_item_id: null,
          requester_id: session.user.id,
          created_at: '2026-12-16T09:00:00Z',
          closed_at: null,
          version: 1,
          requests: [],
          hidden: 0,
          progress: [],
        },
      },
      [`GET /api/v1/service-requests/orders/${ORDER}`]: { status: 404, body: {} },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('portal-cart-submit'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests/orders')).toHaveLength(1);
    });
    const [sent] = fake.find('POST', '/api/v1/service-requests/orders');
    expect(sent?.body).toEqual({ lines: [lineOf('air'), lineOf('pro')], cart_version: 3 });
    expect(sent?.headers.get('Idempotency-Key')).toBeTruthy();
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/service-requests/orders/${ORDER}`);
    });
  });

  it('a cart changed in another window is refused and said so, never sent in part', async () => {
    window.history.pushState({}, '', '/cart');
    api({
      'GET /api/v1/drafts/cart': { body: cart([lineOf('air')]) },
      'GET /api/v1/drafts/cart/offered': { body: { offered: [true] } },
      'POST /api/v1/service-requests/orders': {
        status: 409,
        body: {
          type: 'urn:supportx:problem:cart_changed',
          title: 'Conflict',
          status: 409,
          code: 'cart_changed',
          message_key: 'errors.cart_changed',
          params: {},
          errors: [],
        },
      },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('portal-cart-submit'));
    expect(
      await screen.findByText('Your cart changed in another window. Check it and submit again.'),
    ).toBeTruthy();
    expect(window.location.pathname).toBe('/cart');
  });

  it('the header shows the count from the server and follows the cart live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/');
    let count = 0;
    const fake = api({
      'GET /api/v1/drafts/cart/count': () => ({ body: { count } }),
    });
    render(<App />);
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/drafts/cart/count').length).toBeGreaterThan(0);
    });
    expect(screen.queryByTestId('portal-cart-button')).toBeNull(); // nothing in it: no button
    count = 2;
    await waitFor(() => {
      expect(realtime.channels().some((c) => c.endsWith(`:user:${session.user.id}`))).toBe(true);
    });
    act(() => {
      realtime.publish(`:user:${session.user.id}`, {
        type: 'work_items.draft_changed',
        ids: ['cart'],
      });
    });
    const button = await screen.findByTestId('portal-cart-button');
    expect(button.getAttribute('aria-label')).toBe('Cart, 2 items');
  });
});
