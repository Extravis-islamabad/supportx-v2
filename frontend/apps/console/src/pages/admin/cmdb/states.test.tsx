import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// R5-3: a tenant's own CI state takes Arabic and Urdu names too, and can be edited (a typo in
// its name no longer means removing it); a built-in state offers neither.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const OWN = 'a0000000-0000-7000-8000-0000000000b1';
const BUILT_IN = 'a0000000-0000-7000-8000-0000000000b2';
const own = {
  id: OWN,
  api_name: 'ordered',
  built_in: false,
  names: { en: 'Orderd' },
  category: 'active',
  position: 100,
  version: 3,
};
const inUse = {
  id: BUILT_IN,
  api_name: 'in_use',
  built_in: true,
  names: {},
  category: 'active',
  position: 1,
  version: 1,
};

const ADMIN = fakeSession(
  { roles: ['tenant_admin'] },
  {
    permissions: [
      ...fakePermissions('tenant_admin'),
      { key: 'cmdb.configure', scope: 'all', scopes: ['all'], conditional: false },
    ],
  },
);

function api() {
  const fake = consoleApi({
    me: ADMIN,
    routes: {
      'GET /api/v1/cmdb/ci-types': { body: { items: [] } },
      'GET /api/v1/cmdb/ci-states': { body: { items: [inUse, own] } },
      'GET /api/v1/cmdb/settings': { body: { exclude_eol_from_pickers: true, version: 1 } },
      'GET /api/v1/cmdb/relationship-types': { body: { items: [] } },
      [`PATCH /api/v1/cmdb/ci-states/${OWN}`]: {
        body: { ...own, names: { en: 'Ordered', ar: 'مطلوب' }, version: 4 },
      },
    },
  });
  restore = fake.restore;
  return fake;
}

describe('CMDB admin › states (R5-3)', () => {
  it('edits a tenant state with its Arabic name, If-Match its version; built-ins offer no edit', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = api();
    window.history.pushState({}, '', '/admin/cmdb');
    render(
      <ConfigProvider theme={{ token: { motion: false } }}>
        <App />
      </ConfigProvider>,
    );
    const card = await screen.findByTestId('cmdb-states');
    expect(within(card).queryByTestId('cmdb-state-edit-in_use')).toBeNull();
    fireEvent.click(await within(card).findByTestId('cmdb-state-edit-ordered'));
    const name = await screen.findByDisplayValue('Orderd');
    fireEvent.change(name, { target: { value: 'Ordered' } });
    const arabic = screen.getByLabelText('Name (Arabic)');
    fireEvent.change(arabic, { target: { value: 'مطلوب' } });
    const dialog = screen.getByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(fake.find('PATCH', `/api/v1/cmdb/ci-states/${OWN}`)).toHaveLength(1);
    });
    const call = fake.find('PATCH', `/api/v1/cmdb/ci-states/${OWN}`)[0];
    expect(call?.body).toMatchObject({ names: { en: 'Ordered', ar: 'مطلوب' }, category: 'active' });
    expect(call?.headers.get('If-Match')).toBe('"3"');
  });
});
