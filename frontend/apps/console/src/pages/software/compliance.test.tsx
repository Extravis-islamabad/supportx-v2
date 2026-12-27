import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { TitleCompliance } from '@supportx/api-client';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// WP-065 L5: the compliance overview (REQ-SAM-015, BETTER: every title on one screen).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const under: TitleCompliance = {
  title_id: '01900000-0000-7000-8000-0000000d0001',
  name: 'Visio 2021',
  status: 'under_licensed',
  installed: 5,
  allowed: 3,
  gap: 2,
};
const unlimited: TitleCompliance = {
  title_id: '01900000-0000-7000-8000-0000000d0002',
  name: '7-Zip',
  status: 'compliant',
  installed: 40,
  allowed: null,
  gap: 0,
};

function complianceApi() {
  return consoleApi({
    me: fakeSession({ roles: ['tenant_admin'] }),
    routes: {
      'GET /api/v1/software/licences': {
        body: { items: [], next_cursor: null, has_more: false, estimated_total: 0 },
      },
      'GET /api/v1/software/licence-types': { body: [] },
      'GET /api/v1/software/compliance': { body: { items: [under, unlimited], after: null } },
    },
  });
}

describe('console: software compliance', () => {
  it('lists every title with its status and gap, unlimited as such', async () => {
    window.history.pushState({}, '', '/software');
    const fake = complianceApi();
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Compliance' }));
    expect((await screen.findByTestId(`compliance-status-${under.title_id}`)).textContent).toBe(
      'Under-licensed',
    );
    expect(screen.getByTestId(`compliance-gap-${under.title_id}`).textContent).toBe('2');
    const row = screen.getByTestId(`compliance-status-${unlimited.title_id}`).closest('tr');
    expect(within(row as HTMLElement).getByText('Unlimited')).toBeTruthy();
    expect(within(row as HTMLElement).queryByText('under_licensed')).toBeNull();
  });

  it('asks the server for one status when filtered', async () => {
    window.history.pushState({}, '', '/software');
    const fake = complianceApi();
    restore = fake.restore;
    render(<App />);
    fireEvent.click(await screen.findByRole('tab', { name: 'Compliance' }));
    const select = await screen.findByTestId('compliance-status');
    fireEvent.mouseDown(within(select).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Under-licensed'));
    await waitFor(() => {
      expect(
        fake
          .find('GET', '/api/v1/software/compliance')
          .some((c) => c.url.searchParams.get('status') === 'under_licensed'),
      ).toBe(true);
    });
  });
});
