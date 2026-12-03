import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { ApiError, reportConnectivity } from '@supportx/api-client';
import { fakeApi, fakeEntitlements, problem } from '@supportx/api-client/testing';

import { ConnectivityBanner, ErrorBoundary, reportError } from './errors';
import { LicenceBanners, WriteButton } from './licence';
import { renderUi } from './test/render';

describe('licence banners', () => {
  afterEach(() => {
    sessionStorage.clear();
  });

  it('read-only: a persistent banner for everyone, with the reason', () => {
    const entitlements = fakeEntitlements({
      state: 'read_only',
      state_reason: 'expired',
      writable: false,
    });
    renderUi(<LicenceBanners />, { licence: { entitlements, writable: false } });
    const banner = screen.getByTestId('read-only-banner');
    expect(banner.textContent).toContain('Read-only mode: you can view and export data.');
    expect(banner.textContent).toContain('The licence or subscription has expired.');
    expect(screen.queryByRole('button', { name: /close/i })).toBeNull();
  });

  it('read-only: licence admins also see what is paused, in labels (ADR-055)', async () => {
    const entitlements = fakeEntitlements({
      state: 'read_only',
      state_reason: 'suspended',
      writable: false,
    });
    const fake = fakeApi({
      'GET /api/v1/entitlements/paused': {
        body: {
          writable: false,
          state: 'read_only',
          state_reason: 'suspended',
          paused: ['reports', 'topology_import', 'queued_jobs'],
        },
      },
    });
    try {
      renderUi(<LicenceBanners />, { licence: { entitlements, writable: false, isAdmin: true } });
      const list = await screen.findByTestId('read-only-paused');
      expect(list.textContent).toContain('Paused until the licence is renewed:');
      expect(list.textContent).toContain('Scheduled reports');
      expect(list.textContent).toContain('MonetX topology import');
      expect(list.textContent).toContain('Imports and bulk jobs');
      expect(list.textContent).not.toContain('topology_import'); // never the code
      expect(fake.find('GET', '/api/v1/entitlements/paused')).toHaveLength(1);
    } finally {
      fake.restore();
    }
  });

  it('read-only: everyone else gets the banner without asking for the paused list', () => {
    const entitlements = fakeEntitlements({ writable: false, state: 'read_only' });
    const fake = fakeApi({});
    try {
      renderUi(<LicenceBanners />, { licence: { entitlements, writable: false, isAdmin: false } });
      expect(screen.getByTestId('read-only-banner')).toBeDefined();
      expect(screen.queryByTestId('read-only-paused')).toBeNull();
      expect(fake.find('GET', '/api/v1/entitlements/paused')).toHaveLength(0);
    } finally {
      fake.restore();
    }
  });

  it('read-only paused list in Arabic and Urdu', async () => {
    const entitlements = fakeEntitlements({ writable: false, state: 'read_only' });
    for (const [locale, text] of [
      ['ar', 'التقارير المجدولة'],
      ['ur', 'شیڈول شدہ رپورٹس'],
    ] as const) {
      const fake = fakeApi({
        'GET /api/v1/entitlements/paused': {
          body: { writable: false, state: 'read_only', state_reason: null, paused: ['reports'] },
        },
      });
      try {
        const { unmount } = renderUi(<LicenceBanners />, {
          locale,
          licence: { entitlements, writable: false, isAdmin: true },
        });
        expect((await screen.findByTestId('read-only-paused')).textContent).toContain(text);
        unmount();
      } finally {
        fake.restore();
      }
    }
  });

  it('grace: admins get a dismissible banner with the days left; others nothing', () => {
    const entitlements = fakeEntitlements({
      state: 'grace',
      state_reason: 'expired',
      days_left: 11,
      admin_warning: true,
    });
    const { unmount } = renderUi(<LicenceBanners />, { licence: { entitlements, isAdmin: true } });
    expect(screen.getByTestId('grace-banner').textContent).toContain(
      '11 days left before read-only mode',
    );
    fireEvent.click(screen.getByRole('button', { name: /close/i }));
    expect(screen.queryByTestId('grace-banner')).toBeNull();
    unmount();

    renderUi(<LicenceBanners />, {
      licence: { entitlements: { ...entitlements, admin_warning: false }, isAdmin: false },
    });
    expect(screen.queryByTestId('grace-banner')).toBeNull();
  });

  it('grace banner in Arabic uses the right plural form', () => {
    const entitlements = fakeEntitlements({ state: 'grace', days_left: 2, admin_warning: true });
    renderUi(<LicenceBanners />, { locale: 'ar', licence: { entitlements, isAdmin: true } });
    expect(screen.getByTestId('grace-banner').textContent).toContain('تبقّى يومان');
  });

  it('REQ-ADM-110 AC1: at 9 of 10 technicians admins see a warning; others never do', () => {
    const entitlements = fakeEntitlements({
      limits: [
        { key: 'technicians', limit: 10, used: 9, remaining: 1 },
        { key: 'assets', limit: 100, used: 89, remaining: 11 },
        { key: 'desks', limit: null, used: 40, remaining: null },
      ],
    });
    const { unmount } = renderUi(<LicenceBanners />, { licence: { entitlements, isAdmin: true } });
    expect(screen.getByTestId('limit-warning-technicians').textContent).toContain(
      'Technicians: 9 of 10 used.',
    );
    expect(screen.queryByTestId('limit-warning-assets')).toBeNull(); // 89 %
    expect(screen.queryByTestId('limit-warning-desks')).toBeNull(); // unlimited
    fireEvent.click(screen.getByRole('button', { name: /close/i }));
    expect(screen.queryByTestId('limit-warning-technicians')).toBeNull();
    unmount();

    // One more used is a new warning, even after dismissing the last one.
    const more = fakeEntitlements({
      limits: [{ key: 'technicians', limit: 10, used: 10, remaining: 0 }],
    });
    const again = renderUi(<LicenceBanners />, { licence: { entitlements: more, isAdmin: true } });
    expect(screen.getByTestId('limit-warning-technicians').textContent).toContain('10 of 10');
    again.unmount();

    renderUi(<LicenceBanners />, { licence: { entitlements, isAdmin: false } });
    expect(screen.queryByTestId('limit-warning-technicians')).toBeNull();
  });

  it('REQ-ADM-110: expiry warns admins 30, 7 and 1 days ahead, not earlier', () => {
    const inDays = (days: number) =>
      fakeEntitlements({
        state: 'active',
        term: {
          starts_at: '2026-01-01T00:00:00Z',
          expires_at: new Date(Date.now() + days * 86_400_000 - 60_000).toISOString(),
          maintenance_until: null,
          grace_days: 14,
        },
      });
    const early = renderUi(<LicenceBanners />, {
      licence: { entitlements: inDays(31), isAdmin: true },
    });
    expect(screen.queryByTestId('expiry-warning')).toBeNull();
    early.unmount();

    const month = renderUi(<LicenceBanners />, {
      licence: { entitlements: inDays(30), isAdmin: true },
    });
    expect(screen.getByTestId('expiry-warning').textContent).toContain(
      'Your licence ends in 30 days.',
    );
    fireEvent.click(screen.getByRole('button', { name: /close/i }));
    month.unmount();

    // Dismissed at 30 days; the 7-day step shows again.
    renderUi(<LicenceBanners />, { licence: { entitlements: inDays(7), isAdmin: true } });
    expect(screen.getByTestId('expiry-warning').textContent).toContain('7 days');
  });

  it('REQ-ADM-110 in Arabic: the expiry warning uses the right plural form', () => {
    const entitlements = fakeEntitlements({
      state: 'active',
      term: {
        starts_at: '2026-01-01T00:00:00Z',
        expires_at: new Date(Date.now() + 2 * 86_400_000 - 60_000).toISOString(),
        maintenance_until: null,
        grace_days: 14,
      },
    });
    renderUi(<LicenceBanners />, { locale: 'ar', licence: { entitlements, isAdmin: true } });
    expect(screen.getByTestId('expiry-warning').textContent).toContain('بعد يومين');
  });

  it('write buttons are disabled with an explanation in read-only mode', async () => {
    renderUi(<WriteButton>Save</WriteButton>, { licence: { writable: false } });
    expect(screen.getByRole('button', { name: 'Save' }).hasAttribute('disabled')).toBe(true);
    fireEvent.mouseEnter(screen.getByTestId('read-only-action'));
    expect(await screen.findByText(/Not available in read-only mode/)).toBeDefined();
  });
});

describe('error reporting', () => {
  it('shows a refusal translated, never the code, and without a reference (QA WP-029 BUG-02)', async () => {
    renderUi(<span />);
    act(() => {
      reportError(
        new ApiError(403, problem(403, 'technician_limit_reached', { request_id: 'req-41' }), null),
      );
    });
    expect(await screen.findByText(/All technician seats/)).toBeDefined();
    expect(screen.queryByText(/technician_limit_reached/)).toBeNull();
    expect(screen.queryByRole('button', { name: /Copy reference/ })).toBeNull();
  });

  it('shows a real failure as a translated toast with a copy-reference action', async () => {
    renderUi(<span />);
    act(() => {
      reportError(
        new ApiError(500, problem(500, 'internal_error', { request_id: 'req-42' }), null),
      );
    });
    expect(screen.queryByText(/internal_error/)).toBeNull();
    const copy = await screen.findByRole('button', { name: /Copy reference/ });
    expect(copy.getAttribute('data-reference')).toBe('req-42');
    fireEvent.click(copy);
    expect(await screen.findByText('Reference copied')).toBeDefined();
  });

  it('shows the reconnecting banner during an outage and clears it when the API answers', async () => {
    const fake = fakeApi({ 'GET /api/v1/health': { body: { status: 'ok', version: '1' } } });
    renderUi(<ConnectivityBanner />);
    expect(screen.queryByTestId('reconnecting-banner')).toBeNull();
    act(() => {
      reportConnectivity('offline');
    });
    expect(screen.getByTestId('reconnecting-banner').textContent).toContain('Reconnecting');
    await waitFor(
      () => {
        expect(screen.queryByTestId('reconnecting-banner')).toBeNull();
      },
      { timeout: 5000 },
    );
    expect(fake.find('GET', '/api/v1/health').length).toBeGreaterThan(0);
    fake.restore();
  });

  it('catches a crash and shows a friendly page with a reference', () => {
    const quiet = console.error;
    console.error = () => undefined;
    function Broken(): never {
      throw new Error('boom');
    }
    renderUi(
      <ErrorBoundary>
        <Broken />
      </ErrorBoundary>,
    );
    console.error = quiet;
    expect(screen.getByText('Something went wrong on this page')).toBeDefined();
    expect(screen.queryByText(/boom/)).toBeNull();
    expect(screen.getByRole('button', { name: /Copy reference/ })).toBeDefined();
  });
});
