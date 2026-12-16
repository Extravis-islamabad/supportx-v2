import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeSession } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// REQ-ADM-032 (D-236): disabling a group warns and lists the routing rules that still send
// tickets to it, and saves only on the person's yes (warn, never block).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const GROUP = {
  id: 'g-1',
  name: 'Network desk',
  description: null,
  desk_id: 'd-1',
  disabled: false,
  email: null,
  lead_id: null,
  member_ids: [],
  sender_name: null,
  site_ids: [],
  version: 3,
};

async function disableGroup(usedBy: Record<string, unknown>) {
  const fake = consoleApi({
    me: fakeSession({ roles: ['tenant_admin'] }),
    routes: {
      'GET /api/v1/organization/sites': { body: [] },
      'GET /api/v1/organization/departments': { body: [] },
      'GET /api/v1/organization/groups': { body: [GROUP] },
      'GET /api/v1/organization/groups/g-1/used-by': { body: usedBy },
      'PATCH /api/v1/organization/groups/g-1': { body: { ...GROUP, disabled: true, version: 4 } },
    },
  });
  restore = fake.restore;
  window.history.pushState({}, '', '/admin/organization/groups');
  render(<App />);
  fireEvent.click(
    await within(await screen.findByTestId('groups-table')).findByText('Network desk'),
  );
  const editor = await screen.findByTestId('groups-editor');
  fireEvent.click(within(editor).getByTestId('unit-disabled'));
  fireEvent.click(within(editor).getByTestId('unit-save'));
  return fake;
}

describe('Admin › Organisation › disabling a group (REQ-ADM-032)', () => {
  it('lists the rules that route to it, says when it is the fallback, and saves only on yes', async () => {
    const fake = await disableGroup({
      automation_rules: {
        count: 23,
        names: ['Printers to the network desk', 'VPN to the network desk'],
        fallback: true,
      },
    });
    const warning = await screen.findByTestId('group-disable-warning');
    expect(within(warning).getByText('Printers to the network desk')).toBeDefined();
    expect(within(warning).getByText('and 21 more')).toBeDefined(); // the count beyond the names
    expect(within(warning).getByTestId('group-disable-fallback').textContent).toBe(
      'This is the fallback group: new tickets that match no rule will have no group.',
    );
    expect(fake.find('PATCH', '/api/v1/organization/groups/g-1')).toHaveLength(0); // not yet
    fireEvent.click(
      within(warning.closest('.ant-modal') ?? warning).getByRole('button', { name: 'Disable' }),
    );
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/organization/groups/g-1')).toHaveLength(1);
    });
  });

  it('shows only a count to someone who may not see the rules, and Cancel saves nothing', async () => {
    const fake = await disableGroup({
      automation_rules: { count: 2, names: null, fallback: false },
    });
    const warning = await screen.findByTestId('group-disable-warning');
    expect(within(warning).getByTestId('group-disable-hidden').textContent).toBe(
      "2 rules you can't see use this group.",
    );
    fireEvent.click(
      within(warning.closest('.ant-modal') ?? warning).getByRole('button', { name: 'Cancel' }),
    );
    // jsdom never ends antd's close animation, so the dialog's node may stay: what matters is
    // that Cancel saves nothing.
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(fake.find('PATCH', '/api/v1/organization/groups/g-1')).toHaveLength(0);
  });

  it('saves at once when nothing routes to the group', async () => {
    const fake = await disableGroup({});
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/organization/groups/g-1')).toHaveLength(1);
    });
    expect(screen.queryByTestId('group-disable-warning')).toBeNull();
  });
});
