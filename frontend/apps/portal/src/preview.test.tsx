import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { PREVIEW_HEADER } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';

import { App } from './App';
import { navigation, restorePreview, takeHandoff } from './preview/state';

// PRT-032 (D-143): the portal side of a preview. The console's handoff leaves the address before
// anything else, is claimed for this session, and the tab then runs as the person, read-only.

const PERSON = { id: 'u-9', display_name: 'Bilal Saleh' };
const session = fakeSession({ user_type: 'requester', roles: ['requester'] });
const KEY = 'supportx.preview';

let restore: () => void = () => undefined;
const go = vi.fn<(url: string) => void>();

beforeEach(() => {
  vi.spyOn(navigation, 'go').mockImplementation(go);
  window.sessionStorage.clear();
});
afterEach(() => {
  restore();
  go.mockReset();
  vi.restoreAllMocks();
  window.sessionStorage.clear();
  restorePreview();
});

function api(routes: Record<string, unknown> = {}) {
  const fake = fakeApi({
    'GET /api/v1/auth/me': { body: session },
    'GET /api/v1/entitlements': { body: fakeEntitlements() },
    'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
    'GET /api/v1/portal/summary': {
      body: { open_by_status: [], approvals: 0, tasks: 0, open_by_type: [] },
    },
    'GET /api/v1/catalog/items': { body: [] },
    'GET /api/v1/catalog/items/popular': { body: [] },
    ...routes,
  });
  restore = fake.restore;
  return fake;
}

describe('a portal preview', () => {
  it('takes the handoff off the address first, then claims it for this session', async () => {
    window.history.pushState({}, '', '/preview#h4nd0ff-0123456789abcdef');
    takeHandoff();
    expect(window.location.hash).toBe(''); // gone before the app (or a report) could read it
    const fake = api({
      'POST /api/v1/identity/previews/claim': {
        body: {
          id: 'p-1',
          person_id: PERSON.id,
          started_at: '2026-12-04T06:00:00Z',
          ends_at: '2026-12-04T06:15:00Z',
          ended_at: null,
          end_reason: null,
          person: PERSON,
          server_time: '2026-12-04T06:00:05Z',
        },
      },
    });
    render(<App />);
    await waitFor(() => {
      expect(go).toHaveBeenCalledWith('/');
    });
    const [claim] = fake.find('POST', '/api/v1/identity/previews/claim');
    expect(claim?.body).toEqual({ handoff: 'h4nd0ff-0123456789abcdef' });
    expect(claim?.headers.get(PREVIEW_HEADER)).toBeNull();
    expect(JSON.parse(window.sessionStorage.getItem(KEY) ?? '{}')).toMatchObject({
      id: 'p-1',
      person: PERSON,
    });
  });

  it('a malformed fragment never breaks the page: no handoff, the address cleaned', async () => {
    window.history.pushState({}, '', '/preview#%E0%A4%A');
    expect(() => {
      takeHandoff();
    }).not.toThrow();
    expect(window.location.hash).toBe('');
    const fake = api();
    render(<App />);
    expect(await screen.findByTestId('preview-link-used')).toBeDefined();
    expect(fake.find('POST', '/api/v1/identity/previews/claim')).toHaveLength(0);
  });

  it('runs as the person: banner, header on its calls, submits locked, End ends it', async () => {
    window.sessionStorage.setItem(
      KEY,
      JSON.stringify({
        id: 'p-1',
        endsAt: new Date(Date.now() + 10 * 60_000).toISOString(),
        offsetMs: 0,
        person: PERSON,
      }),
    );
    restorePreview();
    window.history.pushState({}, '', '/');
    const fake = api({ 'POST /api/v1/identity/previews/p-1/end': { body: {} } });
    render(<App />);
    const banner = await screen.findByTestId('preview-banner');
    expect(banner.textContent).toContain('Bilal Saleh');
    expect(screen.getByTestId('preview-time-left').textContent).toMatch(/^(9|10):\d{2} left$/);
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/portal/summary').length).toBeGreaterThan(0);
    });
    const [summary] = fake.find('GET', '/api/v1/portal/summary');
    expect(summary?.headers.get(PREVIEW_HEADER)).toBe('p-1');
    expect(fake.calls.some((c) => c.path.includes('/realtime'))).toBe(false); // no connection
    fireEvent.click(screen.getByTestId('preview-end'));
    await waitFor(() => {
      expect(go).toHaveBeenCalledWith('/preview/ended');
    });
    const [ended] = fake.find('POST', '/api/v1/identity/previews/p-1/end');
    expect(ended?.headers.get(PREVIEW_HEADER)).toBeNull();
    expect(window.sessionStorage.getItem(KEY)).toBeNull();
  });
});
