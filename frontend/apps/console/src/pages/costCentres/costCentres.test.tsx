import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { costCentreLabel } from './look';

// WP-065 B7 (D-231): Admin › Organisation › Cost centres, and the asset form's picker label.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ACTIVE = {
  id: 'a0000000-0000-7000-8000-0000000000e1',
  code: 'CC-4100',
  names: { en: 'Branch Operations', ar: 'عمليات الفروع' },
  owner_id: null,
  is_active: true,
  version: 1,
};
const RETIRED = {
  ...ACTIVE,
  id: 'a0000000-0000-7000-8000-0000000000e2',
  code: 'CC-OLD',
  names: { en: 'Old office' },
  is_active: false,
};

const ADMIN = fakeSession(
  { roles: ['tenant_admin'] },
  {
    permissions: [
      ...fakePermissions('tenant_admin'),
      {
        key: 'cost_centres.manage',
        scope: 'all' as const,
        scopes: ['all' as const],
        conditional: false,
      },
    ],
  },
);

function api() {
  const fake = consoleApi({
    me: ADMIN,
    routes: {
      'GET /api/v1/organization/cost-centres': { body: [ACTIVE, RETIRED] },
      'POST /api/v1/organization/cost-centres': {
        status: 201,
        body: { ...ACTIVE, id: 'a0000000-0000-7000-8000-0000000000e3', code: 'CC-5000' },
      },
    },
  });
  restore = fake.restore;
  return fake;
}

describe('Cost centres (WP-065 B7)', () => {
  it('a picker reads the code and the name in the reader language', () => {
    expect(costCentreLabel(ACTIVE, 'ar')).toBe('CC-4100 · عمليات الفروع');
    expect(costCentreLabel(ACTIVE, 'ur')).toBe('CC-4100 · Branch Operations');
    expect(costCentreLabel({ ...ACTIVE, names: { en: 'CC-4100' } }, 'en')).toBe('CC-4100');
  });

  it('admins list them, a retired one marked, and add one with its English name', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', '/admin/organization/cost_centres');
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <App />
      </ConfigProvider>,
    );
    const table = await screen.findByTestId('cost-centres-table');
    expect(await within(table).findByText('CC-4100')).toBeDefined();
    expect(within(table).getByText('Branch Operations')).toBeDefined();
    expect(within(table).getByText('Retired')).toBeDefined();
    fireEvent.click(screen.getByTestId('cost-centres-new'));
    const dialog = await screen.findByTestId('cost-centre-dialog');
    fireEvent.change(within(dialog).getByTestId('cost-centre-code'), {
      target: { value: 'CC-5000' },
    });
    fireEvent.change(within(dialog).getByTestId('cost-centre-name-en'), {
      target: { value: 'Treasury' },
    });
    fireEvent.click(screen.getByTestId('cost-centre-save'));
    await waitFor(() => {
      expect(fake.find('POST', '/api/v1/organization/cost-centres')).toHaveLength(1);
    });
    expect(fake.find('POST', '/api/v1/organization/cost-centres')[0]?.body).toEqual({
      code: 'CC-5000',
      names: { en: 'Treasury' },
      owner_id: null,
    });
  });
});
