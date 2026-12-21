import { render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// WP-065 B2: Purchasing › Approval limits (purchase_orders.configure).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const LEAD = 'a0000000-0000-7000-8000-00000000b001';
const FINANCE = 'a0000000-0000-7000-8000-00000000b002';
const ROLE = 'a0000000-0000-7000-8000-00000000b003';

const ADMIN = fakeSession(
  { roles: ['tenant_admin'] },
  {
    permissions: [
      ...fakePermissions('tenant_admin'),
      {
        key: 'purchase_orders.configure',
        scope: 'all' as const,
        scopes: ['all' as const],
        conditional: false,
      },
    ],
  },
);

const LIMITS = {
  items: [
    {
      id: 'a0000000-0000-7000-8000-00000000c001',
      position: 1,
      currency: 'PKR',
      min_total: '100000.00',
      max_total: '1000000.00',
      stages: [{ approvers: [{ kind: 'person', id: LEAD }], rule: 'any' }],
      version: 1,
    },
    {
      id: 'a0000000-0000-7000-8000-00000000c002',
      position: 2,
      currency: 'PKR',
      min_total: '1000000.00',
      max_total: null,
      stages: [
        { approvers: [{ kind: 'person', id: LEAD }], rule: 'any' },
        {
          approvers: [
            { kind: 'group', id: FINANCE },
            { kind: 'role', id: ROLE },
          ],
          rule: 'all',
        },
      ],
      version: 3,
    },
  ],
  people: { [LEAD]: 'Aisha Lead' },
};

function Shown() {
  return (
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>
  );
}

describe('Approval limits (WP-065 B2)', () => {
  it('lists each band with its stages by name, never an ID', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = consoleApi({
      me: ADMIN,
      routes: {
        'GET /api/v1/procurement/approval-limits': { body: LIMITS },
        'GET /api/v1/roles': { body: [{ id: ROLE, name: 'Finance approvers', key: 'custom' }] },
        'GET /api/v1/units': {
          body: { items: [{ id: FINANCE, name: 'Finance', kind: 'group' }] },
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/purchasing/approval-limits');
    render(<Shown />);
    const table = await screen.findByTestId('approval-limits-table');
    await waitFor(() => {
      expect(within(table).getAllByTestId('approval-limit-range')).toHaveLength(2);
    });
    const stages = within(table).getAllByTestId('approval-limit-stages');
    expect(stages[0]?.textContent).toContain('Aisha Lead');
    expect(stages[0]?.textContent).toContain('Any one approves');
    expect(stages[1]?.textContent).toContain('Everyone approves');
    expect(table.textContent).not.toContain(LEAD); // never a raw ID (rule d)
    expect(within(table).getAllByTestId('approval-limit-range')[1]?.textContent).toContain(
      'and above',
    );
  });

  it('is closed to someone without the configure right', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = consoleApi({
      me: fakeSession({ roles: ['technician'] }, { permissions: fakePermissions('technician') }),
      routes: {},
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/purchasing/approval-limits');
    render(<Shown />);
    await waitFor(() => {
      expect(screen.queryByTestId('approval-limits-table')).toBeNull();
    });
    expect(fake.find('GET', '/api/v1/procurement/approval-limits')).toHaveLength(0);
  });
});
