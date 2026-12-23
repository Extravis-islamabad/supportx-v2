import { render, screen, within } from '@testing-library/react';
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';
import {
  en,
  forgetEnglishForTests,
  forgetNamespacesForTests,
  isNamespaceLoaded,
  NAMESPACE_LOADERS,
  registerEnglish,
  setNamespaceLoadersForTests,
} from '@supportx/labels';
import { registerPortalFirstLoad } from '@supportx/labels/first/portal';

import { App } from './App';

// WP-066 S2a: the portal starts with only its first-load labels. Its shell and home page render
// with no missing label (no key turned into words, no "[labels] missing" warning) from that set
// alone; every other namespace must come with the screen that uses it.

let restore: () => void = () => undefined;
let warned: string[] = [];

beforeEach(() => {
  forgetEnglishForTests();
  forgetNamespacesForTests();
  registerPortalFirstLoad();
  warned = [];
  vi.spyOn(console, 'warn').mockImplementation((...args: unknown[]) => {
    const text = String(args[0]);
    const found = /\[labels\] missing label for "([^"]+)"/.exec(text);
    if (found?.[1] !== undefined) warned.push(found[1]);
  });
});

afterEach(() => {
  restore();
  vi.restoreAllMocks();
  setNamespaceLoadersForTests();
});

afterAll(() => {
  // The other test files share this process's labels: put every English label back.
  forgetNamespacesForTests();
  registerEnglish(en);
});

const LAPTOP = {
  id: '01900000-0000-7000-8000-00000000d101',
  tag: 'AST-41',
  name: 'Field laptop',
  product_type_id: '01900000-0000-7000-8000-00000000c001',
  state_id: '01900000-0000-7000-8000-00000000a001',
  through_department: false,
  acknowledgement: {
    id: 'k-1',
    status: 'pending',
    comment: null,
    channel: null,
    answered_at: null,
    asked_at: '2026-11-06T08:00:00Z',
  },
};

function api(shell: { readOnly?: boolean; mfaDue?: boolean; idleSeconds?: number } = {}) {
  const fake = fakeApi({
    'GET /api/v1/auth/me': {
      body: {
        ...fakeSession({ user_type: 'requester', roles: ['requester'] }),
        ...(shell.mfaDue === true ? { mfa_due_at: '2027-01-10T09:00:00Z' } : {}),
        ...(shell.idleSeconds === undefined ? {} : { idle_timeout_seconds: shell.idleSeconds }),
      },
    },
    'GET /api/v1/entitlements': {
      body: fakeEntitlements(
        shell.readOnly === true ? { writable: false, state: 'read_only' } : {},
      ),
    },
    'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
    'GET /api/v1/portal/summary': {
      body: {
        open_by_status: [],
        approvals: 0,
        tasks: 0,
        open_by_type: [],
        may_approve: false,
        decided_recently: 0,
        due_soon: 0,
      },
    },
    'GET /api/v1/catalog/items': { body: [] },
    'GET /api/v1/catalog/items/popular': { body: [] },
    'GET /api/v1/assets/mine': { body: [LAPTOP] },
  });
  restore = fake.restore;
}

describe('the portal first load (WP-066 S2a)', () => {
  it('the shell and the home page need no label outside the first-load set', async () => {
    window.history.pushState({}, '', '/');
    api();
    render(<App />);
    await screen.findByTestId('portal-summary');
    expect(warned).toEqual([]);
  });

  it("the shell's own notices (read only licence, MFA due) need no label outside it either", async () => {
    window.localStorage.clear();
    window.history.pushState({}, '', '/');
    api({ readOnly: true, mfaDue: true });
    render(<App />);
    await screen.findByTestId('portal-summary');
    await screen.findByTestId('mfa-reminder');
    await screen.findByTestId('read-only-banner');
    expect(warned).toEqual([]);
  });

  it('a screen outside the first load brings its labels with it: no key on its first render', async () => {
    expect(isNamespaceLoaded('assets', 'en')).toBe(false);
    window.history.pushState({}, '', '/my-assets');
    api();
    render(<App />);
    await screen.findByTestId(`my-asset-${LAPTOP.id}`);
    expect(isNamespaceLoaded('assets', 'en')).toBe(true);
    expect(warned).toEqual([]);
  });

  it('a label chunk that cannot be fetched shows the crash page with Reload, never keys', async () => {
    setNamespaceLoadersForTests({
      ...NAMESPACE_LOADERS,
      assets: {
        en: () => Promise.reject(new Error('offline')),
        ar: () => Promise.reject(new Error('offline')),
        ur: () => Promise.reject(new Error('offline')),
      },
    });
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
    window.history.pushState({}, '', '/my-assets');
    api();
    render(<App />);
    expect(await screen.findByText('Something went wrong on this page')).toBeDefined();
    expect(screen.getByRole('button', { name: 'Reload the page' })).toBeDefined();
    expect(screen.queryByTestId(`my-asset-${LAPTOP.id}`)).toBeNull();
    expect(warned).toEqual([]);
  });

  it('QA-1223-5: the idle warning, shown only after inactivity, needs no label outside it', async () => {
    window.history.pushState({}, '', '/');
    // Under the warning's two minutes from the start: it opens on the watcher's first tick.
    api({ idleSeconds: 60 });
    render(<App />);
    const warning = await screen.findByTestId('idle-warning');
    expect(within(warning.ownerDocument.body).getByTestId('idle-stay')).toBeDefined();
    expect(warned).toEqual([]);
  });
});
