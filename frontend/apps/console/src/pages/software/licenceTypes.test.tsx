import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { SoftwareLicenceType } from '@supportx/api-client';
import { fakePermissions } from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// BID-046: the tenant's own licence types beside the built-in ones; software.configure changes
// them, built-ins stay read-only, and a refusal (a type in use) reads as words.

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
const own: SoftwareLicenceType = {
  id: '01900000-0000-7000-8000-0000000e0002',
  code: null,
  name: 'Campus agreement',
  manufacturer_id: null,
  tracked_by: 'user',
  allowance: 'per_user',
  perpetual: false,
  free: false,
  options: ['Faculty'],
  system: false,
  version: 4,
};
const TYPES = '/api/v1/software/licence-types';

const grant = (key: string) => ({
  key,
  scope: 'all' as const,
  scopes: ['all' as const],
  conditional: false,
});

function api(routes = {}, me = fakeSession({ roles: ['tenant_admin'] })) {
  const fake = consoleApi({
    me,
    routes: {
      [`GET ${TYPES}`]: { body: [volume, own] },
      'GET /api/v1/software/licences': {
        body: { items: [], next_cursor: null, has_more: false, estimated_total: 0 },
      },
      ...routes,
    },
  });
  restore = fake.restore;
  return fake;
}

const open = () => {
  window.history.pushState({}, '', '/software?tab=licence_types');
  render(<App />);
};

describe('console: licence types', () => {
  it('lists built-in and own types in words; only an own type can be changed', async () => {
    api();
    open();
    const table = await screen.findByTestId('licence-types');
    await waitFor(() => {
      expect(table.textContent).toContain('Campus agreement');
    });
    expect(table.textContent).toContain('Volume');
    expect(table.textContent).toContain('Built-in');
    expect(table.textContent).toContain('One per user');
    expect(table.textContent).not.toContain('per_user');
    expect(screen.queryByTestId(`licence-type-edit-${volume.id}`)).toBeNull();
    expect(screen.getByTestId(`licence-type-edit-${own.id}`)).toBeTruthy();
  });

  it('adds a type and changes one with If-Match', async () => {
    const fake = api({
      [`POST ${TYPES}`]: { status: 201, body: { ...own, id: 'new', name: 'Site licence' } },
      [`PATCH ${TYPES}/${own.id}`]: { body: { ...own, name: 'Campus', version: 5 } },
    });
    open();
    fireEvent.click(await screen.findByTestId('licence-type-add'));
    const dialog = await screen.findByTestId('licence-type-dialog');
    fireEvent.change(within(dialog).getByTestId('licence-type-name'), {
      target: { value: 'Site licence' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(fake.find('POST', TYPES)).toHaveLength(1);
    });
    expect(fake.find('POST', TYPES)[0]?.body).toMatchObject({
      name: 'Site licence',
      tracked_by: 'computer',
      allowance: 'volume',
    });

    fireEvent.click(await screen.findByTestId(`licence-type-edit-${own.id}`));
    const edit = await screen.findByTestId('licence-type-dialog');
    fireEvent.change(within(edit).getByTestId('licence-type-name'), {
      target: { value: 'Campus' },
    });
    fireEvent.click(within(edit).getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(fake.find('PATCH', `${TYPES}/${own.id}`)).toHaveLength(1);
    });
    const [sent] = fake.find('PATCH', `${TYPES}/${own.id}`);
    expect(sent?.headers.get('If-Match')).toBe('"4"');
    expect(sent?.body).toMatchObject({ name: 'Campus', options: ['Faculty'] });
  });

  it('a type in use is refused in words', async () => {
    api({
      [`DELETE ${TYPES}/${own.id}`]: {
        status: 409,
        body: {
          type: 'about:blank',
          title: 'Conflict',
          status: 409,
          code: 'software_licence_type_in_use',
          message_key: 'errors.software_licence_type_in_use',
          params: { count: 1 },
        },
      },
    });
    open();
    fireEvent.click(await screen.findByTestId(`licence-type-delete-${own.id}`));
    const confirm = await screen.findByRole('tooltip');
    fireEvent.click(within(confirm).getByRole('button', { name: 'Delete' }));
    expect((await screen.findByTestId('licence-types-problem')).textContent).toBe(
      '1 licence uses this type. Change it first.',
    );
  });

  it('without software.configure the types are read only', async () => {
    api(
      {},
      fakeSession(
        { roles: ['technician'] },
        { permissions: [...fakePermissions('technician'), grant('software.view')] },
      ),
    );
    open();
    await screen.findByTestId('licence-types');
    expect(
      screen.getByText('Changing licence types needs the right to configure software.'),
    ).toBeTruthy();
    expect(screen.queryByTestId('licence-type-add')).toBeNull();
    expect(screen.queryByTestId(`licence-type-edit-${own.id}`)).toBeNull();
  });
});
