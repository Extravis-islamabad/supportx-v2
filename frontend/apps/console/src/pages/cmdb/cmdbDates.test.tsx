import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// QA P5-14: the CMDB list's "Last changed" read "Nov 24, 2026"; the app writes "24 Nov 2026".

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const ci = {
  id: 'a0000000-0000-7000-8000-0000000000c1',
  display_id: 'CI-1',
  name: 'Mail server',
  type_id: 'a0000000-0000-7000-8000-000000000001',
  state_id: 'a0000000-0000-7000-8000-000000000002',
  site_id: null,
  owner_user_id: null,
  owner_group_id: null,
  managed_by_group_id: null,
  business_impact: null,
  criticality: null,
  asset_id: null,
  source: 'manual',
  updated_at: '2026-11-24T10:00:00Z',
  version: 3,
  description: null,
  created_at: '2026-11-24T10:00:00Z',
  created_by: null,
  updated_by: null,
  deleted_at: null,
  history_count: 0,
  can_edit: true,
  can_delete: true,
  custom: {},
  masked_fields: [],
};

describe('the CMDB list', () => {
  it('shows when a CI last changed in the app’s date format', async () => {
    const fake = consoleApi({
      me: fakeSession(
        { roles: ['tenant_admin'] },
        { permissions: fakePermissions('tenant_admin') },
      ),
      routes: {
        'GET /api/v1/cmdb/ci-types': { body: { items: [] } },
        'GET /api/v1/cmdb/ci-states': { body: { items: [] } },
        'GET /api/v1/cmdb/cis': { body: { items: [ci], has_more: false, next_cursor: null } },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/cmdb');
    render(<App />);
    expect(await screen.findByText(/24 Nov 2026/)).toBeTruthy();
    expect(screen.queryByText(/Nov 24, 2026/)).toBeNull();
  });
});
