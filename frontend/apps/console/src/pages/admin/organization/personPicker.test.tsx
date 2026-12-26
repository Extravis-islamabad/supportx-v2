import { render, screen, waitFor, within, fireEvent } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// VMQA-54: a department's head (and a person's manager) showed "Current person" when the
// picker's first page of people didn't hold them. It names them now, with their e-mail.

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const HEAD = '01900000-0000-7000-8000-0000000000d1';
const DEPARTMENT = {
  id: 'd-1',
  name: 'Finance',
  code: null,
  description: null,
  head_id: HEAD,
  parent_id: null,
  site_id: null,
  member_ids: [],
  disabled: false,
  version: 1,
};

describe('Admin › Organisation › a chosen person by name (VMQA-54)', () => {
  it("names the department's head even when the search page doesn't hold them", async () => {
    const fake = consoleApi({
      me: fakeSession({ roles: ['tenant_admin'] }),
      routes: {
        'GET /api/v1/organization/sites': { body: [] },
        'GET /api/v1/organization/departments': { body: [DEPARTMENT] },
        'GET /api/v1/organization/groups': { body: [] },
        'GET /api/v1/users': { body: { items: [], has_more: false, next_cursor: null } },
        [`GET /api/v1/users/${HEAD}`]: {
          body: { id: HEAD, display_name: 'Tariq Mehmood', email: 'tariq@example.com' },
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/admin/organization/departments');
    render(<App />);
    fireEvent.click(
      await within(await screen.findByTestId('departments-table')).findByText('Finance'),
    );
    const editor = await screen.findByTestId('departments-editor');
    const head = within(editor).getByTestId('unit-head_id');
    await waitFor(() => {
      expect(head.textContent).toContain('Tariq Mehmood (tariq@example.com)');
    });
    expect(head.textContent).not.toContain('Current person');
  });
});
