import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { CatalogItem, Feature } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';

import { App } from './App';

// D-237: an "attachment" question on a portal request form uploads each file as the requester's
// own draft, and the request sends their IDs as the answer (the server claims them with it).

function file(id: string) {
  return {
    id,
    name: id.slice(2),
    size: 1024,
    content_type: 'image/png',
    kind: 'image',
    state: 'scanning',
    openable: false,
    has_thumbnail: false,
    inline: false,
    created_at: '2026-12-17T08:00:00Z',
    created_by: null,
  };
}

/** Uploads through XMLHttpRequest (uploadFile): each answers with a stored file, scanning. */
function fakeUploads() {
  const sent: URL[] = [];
  class FakeRequest {
    status = 0;
    responseText = '';
    upload: { onprogress: unknown } = { onprogress: null };
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    onabort: (() => void) | null = null;
    private url = '';
    open(_method: string, url: string) {
      this.url = url;
    }
    setRequestHeader() {
      return undefined;
    }
    getResponseHeader() {
      return null;
    }
    abort() {
      return undefined;
    }
    send() {
      const url = new URL(this.url, 'http://portal.test');
      sent.push(url);
      this.status = 201;
      this.responseText = JSON.stringify(file(`f-${url.searchParams.get('name') ?? ''}`));
      // Every upload in flight finishes in the same tick, before the form re-renders: the
      // race where a second file could land on the list the first one saw.
      waiting.push(this);
      if (waiting.length === 1) {
        setTimeout(() => {
          for (const request of waiting.splice(0)) request.onload?.();
        }, 0);
      }
    }
  }
  const waiting: FakeRequest[] = [];
  vi.stubGlobal('XMLHttpRequest', FakeRequest);
  return sent;
}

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
      key: 'photo',
      restarts_approval: false,
      label: { en: 'Photo of the damage' },
      kind: 'attachment',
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
    'GET /api/v1/files/settings/rules': {
      body: { max_file_mb: 25, max_batch: 20, blocked_extensions: ['exe'], version: 0 },
    },
    'GET /api/v1/files/f-a.png': { body: file('f-a.png') },
    'GET /api/v1/files/f-b.png': { body: file('f-b.png') },
    'POST /api/v1/service-requests': {
      status: 201,
      body: { id: SR, display_id: 'SR-71' },
    },
    ...routes,
  });
  restore = fake.restore;
  return fake;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('an attachment question on a portal request form (D-237)', () => {
  it('uploads each file as my own draft and sends their IDs as the answer', async () => {
    const sent = fakeUploads();
    window.history.pushState({}, '', `/catalog/items/${ITEM}`);
    const fake = api();
    render(<App />);
    const drop = await screen.findByTestId('portal-file-answer-drop');
    const input = drop.querySelector('input[type="file"]');
    if (input === null) throw new Error('no file input');
    fireEvent.change(input, {
      target: {
        files: [
          new File(['a'], 'a.png', { type: 'image/png' }),
          new File(['b'], 'b.png', { type: 'image/png' }),
        ],
      },
    });
    await waitFor(() => {
      expect(sent).toHaveLength(2);
    });
    for (const url of sent) {
      expect(url.searchParams.get('owner_type')).toBe('draft');
      expect(url.searchParams.get('owner_id')).toBe(session.user.id); // my own draft
    }
    expect(await screen.findByText('a.png')).toBeDefined();
    expect(await screen.findByText('b.png')).toBeDefined();
    fireEvent.click(screen.getByTestId('portal-cat-send'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/service-requests')).toHaveLength(1);
    });
    const body = fake.find('POST', '/api/v1/service-requests')[0]?.body as {
      answers: Record<string, unknown>;
    };
    expect(body.answers.photo).toEqual(['f-a.png', 'f-b.png']); // both, none lost
  });
});
