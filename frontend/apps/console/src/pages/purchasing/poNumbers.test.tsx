import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { exampleNumber } from './look';

// D-234: Purchasing › Purchase order numbers (purchase_orders.configure).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const SAVED = {
  prefix: 'PO',
  with_year: false,
  padding: 0,
  restart_yearly: false,
  next_number: 'PO-143',
  version: 0,
};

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

function open(me = ADMIN) {
  const fake = consoleApi({
    me,
    routes: {
      'GET /api/v1/procurement/settings': { body: SAVED, headers: { ETag: '"0"' } },
      'PATCH /api/v1/procurement/settings': {
        body: { ...SAVED, with_year: true, padding: 4, next_number: 'PO-2026-0143', version: 1 },
        headers: { ETag: '"1"' },
      },
    },
  });
  restore = fake.restore;
  window.history.pushState({}, '', '/purchasing/settings');
  render(
    <ConfigProvider theme={{ token: { motion: false } }}>
      <App />
    </ConfigProvider>,
  );
  return fake;
}

describe('Purchase order numbers (D-234)', () => {
  it('the example follows the server rule: prefix, year and padding, never cut', () => {
    expect(exampleNumber({ prefix: 'PO', with_year: false, padding: 0 }, 2026, 142)).toBe('PO-142');
    expect(exampleNumber({ prefix: 'po', with_year: true, padding: 4 }, 2026, 142)).toBe(
      'PO-2026-0142',
    );
    expect(exampleNumber({ prefix: 'PUR', with_year: false, padding: 2 }, 2026, 1234)).toBe(
      'PUR-1234',
    );
  });

  it('an admin sees the next number, and saving sends the changes with If-Match', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = open();
    expect(await screen.findByText('PO-143')).toBeDefined();
    // Restart each year needs the year: off until the year is on.
    const restart = screen.getByTestId('po-numbers-restart');
    expect(
      restart.hasAttribute('disabled') || restart.getAttribute('aria-disabled') === 'true',
    ).toBe(true);
    fireEvent.click(screen.getByTestId('po-numbers-year'));
    fireEvent.change(screen.getByTestId('po-numbers-padding'), { target: { value: '4' } });
    await waitFor(() => {
      expect(screen.getByTestId('po-numbers-preview').textContent).toContain(
        `PO-${String(new Date().getFullYear())}-0142`,
      );
    });
    fireEvent.click(screen.getByTestId('po-numbers-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/procurement/settings')).toHaveLength(1);
    });
    const sent = fake.find('PATCH', '/api/v1/procurement/settings')[0];
    expect(sent?.headers.get('If-Match')).toBe('"0"');
    expect(sent?.body).toMatchObject({ prefix: 'PO', with_year: true, padding: 4 });
  });

  it('without the right the page says so, and asks nothing', async () => {
    setDefaultClientFactory(inertClientFactory);
    const fake = open(fakeSession({ roles: ['technician'] }));
    // NoAccess: the page's own title as a heading over the 403 result.
    expect(await screen.findByRole('heading', { name: 'Purchase order numbers' })).toBeDefined();
    expect(document.querySelector('.ant-result-403')).not.toBeNull();
    expect(fake.find('GET', '/api/v1/procurement/settings')).toHaveLength(0);
  });
});
