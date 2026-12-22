import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { SoftwareInstallation } from '@supportx/api-client';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// WP-065 L4: a title's installations, licensed or not, and auto-allocate (REQ-SAM-005, -013).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const TITLE = '01900000-0000-7000-8000-0000000d0001';
const visio = {
  id: TITLE,
  name: 'Visio',
  version_label: '2021',
  manufacturer_id: null,
  category_id: null,
  type_id: '01900000-0000-7000-8000-0000000d0009',
  is_suite: false,
  description: null,
  cost: null,
  version: 1,
  created_at: '2026-12-16T00:00:00Z',
  updated_at: '2026-12-16T00:00:00Z',
};
const base = {
  title_id: TITLE,
  title_version: '2021',
  user_id: null,
  source: 'manual' as const,
  installed_on: null,
  version: 1,
  created_at: '2026-12-21T00:00:00Z',
};
const licensed: SoftwareInstallation = {
  ...base,
  id: '01900000-0000-7000-8000-0000000e0001',
  asset_id: '01900000-0000-7000-8000-0000000a0001',
  asset_tag: 'AST-1',
  asset_name: 'Aisha laptop',
  licence_id: '01900000-0000-7000-8000-0000000c0001',
  licence_display_id: 'LIC-4',
  allocation_id: '01900000-0000-7000-8000-0000000f0001',
};
const bare: SoftwareInstallation = {
  ...base,
  id: '01900000-0000-7000-8000-0000000e0002',
  asset_id: '01900000-0000-7000-8000-0000000a0002',
  asset_tag: 'AST-2',
  asset_name: 'Spare laptop',
  source: 'import',
  licence_id: null,
  licence_display_id: null,
  allocation_id: null,
};
const page = <T,>(items: T[]) => ({
  items,
  next_cursor: null,
  has_more: false,
  estimated_total: items.length,
});

function installationsApi(roles: string[]) {
  return consoleApi({
    me: fakeSession({ roles }),
    routes: {
      'GET /api/v1/software/licences': { body: page([]) },
      'GET /api/v1/software/licence-types': { body: [] },
      'GET /api/v1/software/titles': { body: page([visio]) },
      'GET /api/v1/software/installations': { body: page([licensed, bare]) },
      [`POST /api/v1/software/titles/${TITLE}/auto-allocate`]: {
        body: { allocated: 1, unlicensed: 0 },
      },
    },
  });
}

async function chooseVisio() {
  fireEvent.click(await screen.findByRole('tab', { name: 'Installations' }));
  const select = await screen.findByTestId('installations-title');
  fireEvent.mouseDown(within(select).getByRole('combobox'));
  fireEvent.click(await screen.findByTitle('Visio 2021'));
}

describe('console: software installations', () => {
  it('lists a title’s installations with their licence, or Unlicensed', async () => {
    window.history.pushState({}, '', '/software');
    const fake = installationsApi(['tenant_admin']);
    restore = fake.restore;
    render(<App />);
    await chooseVisio();
    expect((await screen.findByTestId(`installation-licence-${licensed.id}`)).textContent).toBe(
      'LIC-4',
    );
    expect(screen.getByTestId(`installation-unlicensed-${bare.id}`).textContent).toBe('Unlicensed');
    expect(screen.getByText('Imported')).toBeTruthy();
    expect(
      fake
        .find('GET', '/api/v1/software/installations')
        .some((c) => c.url.searchParams.get('title_id') === TITLE),
    ).toBe(true);
    fireEvent.click(screen.getByTestId('installations-auto-allocate'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/software/titles/${TITLE}/auto-allocate`)).toHaveLength(1);
    });
  });

  it('a technician reads installations but has no add, uninstall or auto-allocate', async () => {
    window.history.pushState({}, '', '/software');
    const fake = installationsApi(['technician']);
    restore = fake.restore;
    render(<App />);
    await chooseVisio();
    expect(await screen.findByTestId(`installation-licence-${licensed.id}`)).toBeTruthy();
    expect(screen.queryByTestId('installations-add')).toBeNull();
    expect(screen.queryByTestId('installations-auto-allocate')).toBeNull();
    expect(screen.queryByTestId(`installation-uninstall-${licensed.id}`)).toBeNull();
  });
});
