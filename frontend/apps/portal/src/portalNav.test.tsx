import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeApi, fakeEntitlements, fakeSession } from '@supportx/api-client/testing';

import { App } from './App';

// The portal's top navigation: real links (QA 12-13 P-01) that never put a focusable element
// inside antd's hidden overflow copies (axe aria-hidden-focus; Stack smoke on #898, 12-14).

const BASE = {
  'GET /api/v1/auth/me': { body: fakeSession({ user_type: 'requester', roles: ['requester'] }) },
  'GET /api/v1/entitlements': { body: fakeEntitlements() },
  'GET /api/v1/announcements/feed': { body: { items: [], next_change_in_seconds: null } },
  'GET /api/v1/service-requests/my-approvals': { body: { items: [], people: {} } },
};

/** What a keyboard can reach: links and buttons not taken out of the tab order. */
const FOCUSABLE =
  'a[href]:not([tabindex="-1"]), button:not([disabled]):not([tabindex="-1"]), [tabindex]:not([tabindex="-1"])';

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  window.sessionStorage.clear();
});

describe('portal: top navigation', () => {
  it('hidden overflow copies hold nothing focusable; the items are still links', async () => {
    window.history.pushState({}, '', '/approvals');
    const fake = fakeApi(BASE);
    restore = fake.restore;
    render(<App />);
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
    await waitFor(() => {
      expect(within(nav).getAllByRole('link').length).toBeGreaterThan(1);
    });
    for (const hidden of Array.from(nav.querySelectorAll('[aria-hidden="true"]'))) {
      expect(hidden.querySelectorAll(FOCUSABLE)).toHaveLength(0);
    }
    // Links keep their address (new tab, copy link) but are not a second tab stop.
    for (const link of within(nav).getAllByRole('link')) {
      expect(link.getAttribute('href')).not.toBeNull();
      expect(link.getAttribute('tabindex')).toBe('-1');
    }
  });

  it('Enter on a menu item goes there (the keyboard way)', async () => {
    window.history.pushState({}, '', '/approvals');
    const fake = fakeApi(BASE);
    restore = fake.restore;
    render(<App />);
    const nav = await screen.findByRole('navigation', { name: 'Main navigation' });
    const link = await within(nav).findByRole('link', { name: 'Announcements' });
    const item = link.closest('li');
    if (item === null) throw new Error('no menu item');
    fireEvent.keyDown(item, { key: 'Enter', code: 'Enter', keyCode: 13, which: 13 });
    await waitFor(() => {
      expect(window.location.pathname).toBe('/announcements');
    });
  });
});
