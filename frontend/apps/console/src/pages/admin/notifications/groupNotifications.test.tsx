import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakePermissions, fakeSession } from '@supportx/api-client/testing';

import { App } from '../../../App';
import { consoleApi } from '../../../test/api';

// WP-056 S2c (REQ-NTF-026): a support group's own notifications, in its drawer in
// Admin › Organisation (mounted in lane B's screen for an existing group).

let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}
afterEach(() => {
  restore();
});

const GROUP = {
  id: 'g-1',
  name: 'QA Group Alpha',
  description: null,
  desk_id: 'desk-1',
  disabled: false,
  email: null,
  lead_id: null,
  member_ids: [],
  sender_name: null,
  site_ids: [],
  version: 1,
};
const SUBS = `/api/v1/notifications/groups/${GROUP.id}/subscriptions`;
const subscriptions = (over: Record<string, unknown> = {}) => ({
  group_id: GROUP.id,
  version: 0,
  events: [
    {
      event_code: 'incident.created_in_group',
      record_type: 'incident',
      category: 'created',
      audience: null,
      turned_off: false,
    },
    {
      event_code: 'incident.updated_in_group',
      record_type: 'incident',
      category: 'following',
      audience: null,
      turned_off: false,
    },
  ],
  ...over,
});

function routes(extra: Record<string, unknown> = {}) {
  return {
    'GET /api/v1/organization/sites': { body: [] },
    'GET /api/v1/organization/departments': { body: [] },
    'GET /api/v1/organization/groups': { body: [GROUP] },
    'GET /api/v1/incidents/assignees': { body: [] },
    [`GET ${SUBS}`]: { body: subscriptions() },
    ...extra,
  } as NonNullable<Parameters<typeof consoleApi>[0]>['routes'];
}

async function openGroup() {
  window.history.pushState({}, '', '/admin/organization/groups');
  render(<App />);
  fireEvent.click(
    await within(await screen.findByTestId('groups-table')).findByText('QA Group Alpha'),
  );
  return screen.findByTestId('group-notifications');
}

describe('Admin › Organisation › a group’s notifications (REQ-NTF-026)', () => {
  it('AC1: the group subscribes its members on its own and saves with If-Match', async () => {
    const fake = api({
      me: fakeSession({ roles: ['tenant_admin'] }),
      routes: routes({
        [`PUT ${SUBS}`]: {
          body: subscriptions({
            version: 1,
            events: [
              { ...subscriptions().events[0], audience: 'members' },
              subscriptions().events[1],
            ],
          }),
        },
      }),
    });
    const section = await openGroup();
    // "Updated" warns that every update reaches the whole audience (coordinator).
    expect(section.textContent).toContain('Every update notifies the whole audience');
    const select = within(section).getByTestId('group-notification-incident.created_in_group');
    fireEvent.mouseDown(select.querySelector('input') ?? select);
    fireEvent.click(await screen.findByText('All members'));
    fireEvent.click(within(section).getByTestId('group-notifications-save'));
    await waitFor(() => {
      expect(fake.find('PUT', SUBS)).toHaveLength(1);
    });
    const sent = fake.find('PUT', SUBS)[0];
    expect(sent?.headers.get('If-Match')).toBe('"0"');
    expect(sent?.body).toEqual({
      events: { 'incident.created_in_group': 'members', 'incident.updated_in_group': null },
    });
  });

  it('AC2: an event the organisation turned off shows as off, with the reason', async () => {
    api({
      me: fakeSession({ roles: ['tenant_admin'] }),
      routes: routes({
        [`GET ${SUBS}`]: {
          body: subscriptions({
            events: [{ ...subscriptions().events[0], turned_off: true }],
          }),
        },
      }),
    });
    const section = await openGroup();
    expect(
      within(section).getByTestId('group-notification-off-incident.created_in_group').textContent,
    ).toContain('Turned off for the whole organisation');
  });

  it('is not shown to someone who may not manage notifications', async () => {
    api({
      // An admin of the organisation's structure, without notifications.manage (lane B).
      me: fakeSession(
        { roles: ['tenant_admin'] },
        {
          permissions: fakePermissions('tenant_admin').filter(
            (grant) => grant.key !== 'notifications.manage',
          ),
        },
      ),
      routes: routes({ [`GET ${SUBS}`]: { status: 403, body: null } }),
    });
    window.history.pushState({}, '', '/admin/organization/groups');
    render(<App />);
    fireEvent.click(
      await within(await screen.findByTestId('groups-table')).findByText('QA Group Alpha'),
    );
    await screen.findByTestId('groups-editor');
    expect(screen.queryByTestId('group-notifications')).toBeNull();
  });
});
