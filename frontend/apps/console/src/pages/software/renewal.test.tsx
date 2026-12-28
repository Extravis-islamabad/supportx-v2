import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { SoftwareLicenceRow, SoftwareLicenceType } from '@supportx/api-client';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// WP-065 L6: licence expiry and renewal (REQ-SAM-019).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const volume: SoftwareLicenceType = {
  id: '01900000-0000-7000-8000-0000000e0001',
  code: 'volume',
  name: null,
  manufacturer_id: null,
  tracked_by: 'computer',
  allowance: 'volume',
  perpetual: true,
  free: false,
  options: [],
  system: true,
  version: 1,
};
const office: SoftwareLicenceRow = {
  id: '01900000-0000-7000-8000-0000000c0001',
  display_id: 'LIC-1',
  title_id: '01900000-0000-7000-8000-0000000d0001',
  licence_type_id: volume.id,
  kind: 'standard',
  upgrades_id: null,
  name: null,
  option: null,
  org_wide: true,
  site_id: null,
  renewal: 'annual',
  renewal_months: null,
  acquired_on: null,
  expires_on: '2027-06-30',
  currency: null,
  vendor_id: null,
  department_id: null,
  owner_id: null,
  cost_centre_id: null,
  purchase_order_line_id: null,
  purchase_order_id: null,
  contract_id: null,
  description: null,
  version: 4,
  created_at: '2026-12-16T00:00:00Z',
  updated_at: '2026-12-16T00:00:00Z',
  title_version: null,
  manufacturer_name: null,
  quantity: 50,
  key_count: 0,
  title_name: 'Microsoft 365 E3',
  vendor_name: null,
  vendor_restricted: false,
  purchase_order_display_id: null,
  purchase_order_restricted: false,
  contract_restricted: false,
};
const page = <T,>(items: T[]) => ({
  items,
  next_cursor: null,
  has_more: false,
  estimated_total: items.length,
});

function renewalApi() {
  return consoleApi({
    me: fakeSession({ roles: ['tenant_admin'] }),
    routes: {
      'GET /api/v1/software/licences': { body: page([office]) },
      'GET /api/v1/software/licence-types': { body: [volume] },
      'GET /api/v1/software/titles': { body: page([]) },
      'GET /api/v1/software/manufacturers': { body: [] },
      'GET /api/v1/software/categories': { body: [] },
      'GET /api/v1/software/types': { body: [] },
      'GET /api/v1/software/compliance': { body: { items: [], after: null } },
      'GET /api/v1/procurement/vendors': { body: page([]) },
      'GET /api/v1/procurement/purchase-orders': { body: page([]) },
      [`GET /api/v1/software/licences/${office.id}/rights`]: {
        body: { title_ids: [], titles: [], allocated_to_downgrades: 0 },
      },
      [`GET /api/v1/software/licences/${office.id}/reminders`]: {
        body: [
          { days: 60, sent: false },
          { days: 30, sent: true },
        ],
      },
      [`POST /api/v1/software/licences/${office.id}/renew`]: {
        body: { ...office, expires_on: '2028-06-30', version: 5 },
      },
    },
  });
}

describe('console: licence expiry and renewal', () => {
  it('shows the next renewal and its reminders, and renews one period on', async () => {
    window.history.pushState({}, '', '/software?tab=licences');
    const fake = renewalApi();
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByRole('button', { name: /Microsoft 365 E3/ }));
    const renewal = await screen.findByTestId('licence-renewal');
    expect(within(renewal).getByTestId('licence-renewal-next').textContent).toContain('Yearly');
    const chips = await within(renewal).findByTestId('licence-reminders');
    expect(chips.textContent).toContain('60 days before: passed over');
    expect(chips.textContent).toContain('30 days before: reminded');
    fireEvent.click(within(renewal).getByTestId('licence-renew'));
    await waitFor(() => {
      const sent = fake.find('POST', `/api/v1/software/licences/${office.id}/renew`)[0];
      expect(sent?.body).toEqual({ expires_on: null });
      expect(sent?.headers.get('If-Match')).toBe('"4"');
    });
  });

  it('asks the server for the licences ending within the chosen days', async () => {
    window.history.pushState({}, '', '/software?tab=licences');
    const fake = renewalApi();
    restore = fake.restore;
    render(<App />);
    const select = await screen.findByTestId('licences-expiring');
    fireEvent.mouseDown(within(select).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Ending within 30 days'));
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/software/licences')
          .some((c) => c.url.searchParams.get('expiring_within') === '30'),
      ).toBe(true);
    });
  });
});
