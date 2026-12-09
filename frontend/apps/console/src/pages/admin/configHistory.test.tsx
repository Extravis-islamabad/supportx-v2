import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import {
  fakeIncidentCatalogue,
  fakeNotificationRule,
  fakeSession,
  fakeUser,
} from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// REQ-RUL-026: a configuration object's history, a version against today's in words, and a
// restore that lists what changes first and sends the version read (If-Match).

let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ADMIN = fakeSession({ roles: ['tenant_admin'] });
const CODE = 'incident.assigned';
const HISTORY = `/api/v1/notifications/rules/${CODE}/history`;
const USER = '0193f4b2-0000-7000-8000-000000000001';

describe('Configuration history', () => {
  it('AC1/AC2: shows a version against today in words, confirms, and restores with If-Match', async () => {
    const rule = fakeNotificationRule({
      event_code: CODE,
      recipients: ['assignee'],
      is_default: false,
      version: 4,
    });
    const fake = api({
      me: ADMIN,
      routes: {
        'GET /api/v1/notifications/rules': { body: [rule] },
        [`GET ${HISTORY}`]: {
          body: {
            truncated: false,
            gap: false,
            versions: [
              {
                version: 4,
                at: '2026-12-09T10:00:00Z',
                actor_type: 'user',
                actor_id: USER,
                kind: 'updated',
                changed: ['recipients'],
              },
              {
                version: 3,
                at: '2026-12-08T10:00:00Z',
                actor_type: 'user',
                actor_id: USER,
                kind: 'updated',
                changed: ['recipients'],
              },
            ],
          },
        },
        [`GET ${HISTORY}/3`]: {
          body: {
            version: {
              version: 3,
              at: '2026-12-08T10:00:00Z',
              actor_type: 'user',
              actor_id: USER,
              kind: 'updated',
              changed: ['recipients'],
            },
            content: { recipients: ['assignee', 'followers'] },
            current_version: 4,
            differences: [
              {
                field: 'recipients',
                version_value: ['assignee', 'followers'],
                current_value: ['assignee'],
              },
            ],
          },
        },
        [`POST ${HISTORY}/3/restore`]: { body: { ...rule, version: 5 } },
      },
    });
    window.history.pushState({}, '', '/admin/notifications');
    render(<App />);
    fireEvent.click(await screen.findByTestId(`rule-history-${CODE}`));
    const drawer = await screen.findByTestId('config-history');
    expect(await within(drawer).findByText('Version 3')).toBeTruthy();
    expect(within(drawer).getAllByText('Changed: Recipients')).toHaveLength(2);
    fireEvent.click(within(drawer).getByTestId('config-show-3'));
    const differences = await within(drawer).findByTestId('config-differences');
    // In words, never codes: the recipients by their labels.
    expect(await within(differences).findByText('Assigned technician, Followers')).toBeTruthy();
    expect(differences.textContent).not.toContain('followers');
    fireEvent.click(within(drawer).getByTestId('config-restore'));
    const listed = await screen.findByTestId('config-restore-list');
    const line = within(listed).getByTestId('config-restore-line-recipients');
    expect(line.textContent).toBe(
      'RecipientsfromAssigned technicianback toAssigned technician, Followers',
    );
    fireEvent.click(screen.getByTestId('config-restore-ok'));
    await waitFor(() => {
      expect(fake.find('POST', `${HISTORY}/3/restore`)).toHaveLength(1);
    });
    expect(fake.find('POST', `${HISTORY}/3/restore`)[0]?.headers.get('If-Match')).toBe('"4"');
  });

  it('a version holding a secret cannot be restored, and a gap is said in words', async () => {
    const rule = fakeNotificationRule({ event_code: CODE, is_default: false, version: 2 });
    api({
      me: ADMIN,
      routes: {
        'GET /api/v1/notifications/rules': { body: [rule] },
        [`GET ${HISTORY}`]: {
          body: {
            truncated: false,
            gap: true,
            versions: [
              {
                version: 2,
                at: '2026-12-09T10:00:00Z',
                actor_type: 'system',
                actor_id: null,
                kind: 'updated',
                changed: ['conditions'],
              },
              {
                version: 1,
                at: '2026-12-08T10:00:00Z',
                actor_type: 'system',
                actor_id: null,
                kind: 'created',
                changed: [],
              },
            ],
          },
        },
        [`GET ${HISTORY}/1`]: {
          body: {
            version: {
              version: 1,
              at: '2026-12-08T10:00:00Z',
              actor_type: 'system',
              actor_id: null,
              kind: 'created',
              changed: [],
            },
            content: {},
            current_version: 2,
            differences: [
              { field: 'conditions', version_value: { redacted: true }, current_value: [] },
            ],
          },
        },
      },
    });
    window.history.pushState({}, '', '/admin/notifications');
    render(<App />);
    fireEvent.click(await screen.findByTestId(`rule-history-${CODE}`));
    const drawer = await screen.findByTestId('config-history');
    expect(await within(drawer).findByTestId('config-gap')).toBeTruthy();
    fireEvent.click(await within(drawer).findByTestId('config-show-1'));
    expect(await within(drawer).findByText('A secret (not kept in history)')).toBeTruthy();
    expect(within(drawer).getByTestId('config-restore').hasAttribute('disabled')).toBe(true);
  });

  it('lane C: people and groups by name, never an ID or a code', async () => {
    const GROUP = '0193f4b2-0000-7000-8000-0000000000aa';
    const rule = fakeNotificationRule({ event_code: CODE, is_default: false, version: 2 });
    const version = {
      version: 1,
      at: '2026-12-08T10:00:00Z',
      actor_type: 'user',
      actor_id: USER,
      kind: 'updated',
      changed: ['user_ids', 'group_ids'],
    };
    api({
      me: ADMIN,
      routes: {
        'GET /api/v1/notifications/rules': { body: [rule] },
        [`GET /api/v1/users/${USER}`]: {
          body: fakeUser({ id: USER, display_name: 'Bilal Ahmed' }),
        },
        'GET /api/v1/organization/groups': { body: [{ id: GROUP, name: 'Network team' }] },
        [`GET ${HISTORY}`]: {
          body: {
            truncated: false,
            gap: false,
            versions: [{ ...version, version: 2 }, version],
          },
        },
        [`GET ${HISTORY}/1`]: {
          body: {
            version,
            content: {},
            current_version: 2,
            differences: [
              { field: 'user_ids', version_value: [USER], current_value: [] },
              { field: 'group_ids', version_value: [GROUP], current_value: [] },
            ],
          },
        },
      },
    });
    window.history.pushState({}, '', '/admin/notifications');
    render(<App />);
    fireEvent.click(await screen.findByTestId(`rule-history-${CODE}`));
    const drawer = await screen.findByTestId('config-history');
    fireEvent.click(await within(drawer).findByTestId('config-show-1'));
    const differences = await within(drawer).findByTestId('config-differences');
    expect(await within(differences).findByText('Network team')).toBeTruthy();
    expect((await within(differences).findAllByText('Bilal Ahmed')).length).toBeGreaterThan(0);
    fireEvent.click(within(drawer).getByTestId('config-restore'));
    const listed = await screen.findByTestId('config-restore-list');
    await within(listed).findByText('Network team');
    const shown = `${drawer.textContent} ${listed.textContent}`;
    expect(shown).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/);
    expect(shown).not.toContain('user_ids');
    expect(shown).not.toContain(CODE);
  });

  it("lane C: a rule's condition values read in words (a group by name, a priority by label)", async () => {
    const GROUP = '0193f4b2-0000-7000-8000-0000000000bb';
    const RULE = '0193f4b2-0000-7000-8000-0000000000cc';
    const RULES = `/api/v1/automation/rules/${RULE}/history`;
    const tree = (priority: string) => ({
      and: [
        { field: 'group_id', op: 'eq', value: GROUP },
        { field: 'priority', op: 'eq', value: priority },
      ],
    });
    const version = {
      version: 1,
      at: '2026-12-08T10:00:00Z',
      actor_type: 'user',
      actor_id: USER,
      kind: 'created',
      changed: [],
    };
    api({
      me: ADMIN,
      routes: {
        'GET /api/v1/access-settings': {
          body: { technician_scope: 'group', answered_at: '2026-10-27T08:00:00Z', version: 1 },
        },
        'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
        'GET /api/v1/custom-fields': { body: [] },
        'GET /api/v1/organization/groups': {
          body: [{ id: GROUP, name: 'Network team', disabled: false, version: 1 }],
        },
        'GET /api/v1/organization/sites': { body: [] },
        'GET /api/v1/organization/departments': { body: [] },
        'GET /api/v1/automation/fields': {
          body: [
            { name: 'group_id', kind: 'reference', values: null, settable: true, derived: false },
            {
              name: 'priority',
              kind: 'code',
              values: ['p1', 'p2'],
              settable: true,
              derived: false,
            },
          ],
        },
        'GET /api/v1/automation/rules': {
          body: [
            {
              id: RULE,
              record_type: 'incident',
              name: 'Network first',
              description: null,
              events: ['create'],
              conditions: tree('p2'),
              actions: [{ kind: 'set', field: 'priority', value: 'p1', mode: 'overwrite' }],
              stop_after: false,
              state: 'enabled',
              position: 1,
              site_id: null,
              owner_id: null,
              updated_at: '2026-10-27T08:00:00Z',
              version: 2,
            },
          ],
        },
        'GET /api/v1/automation/routing': { body: [] },
        'GET /api/v1/automation/routing-settings': {
          body: {
            record_type: 'incident',
            fallback_group_id: null,
            use_category_group: true,
            version: 0,
          },
        },
        [`GET ${RULES}`]: {
          body: {
            truncated: false,
            gap: false,
            versions: [
              { ...version, version: 2, kind: 'updated', changed: ['conditions'] },
              version,
            ],
          },
        },
        [`GET ${RULES}/1`]: {
          body: {
            version,
            content: {},
            current_version: 2,
            differences: [
              { field: 'conditions', version_value: tree('p1'), current_value: tree('p2') },
            ],
          },
        },
      },
    });
    window.history.pushState({}, '', '/admin/automation/business-rules');
    render(<App />);
    fireEvent.click(await screen.findByText('Network first'));
    fireEvent.click(await screen.findByTestId('rule-editor-history'));
    const drawer = await screen.findByTestId('config-history');
    fireEvent.click(await within(drawer).findByTestId('config-show-1'));
    const differences = await within(drawer).findByTestId('config-differences');
    expect((await within(differences).findAllByText('Network team')).length).toBe(2);
    const shown = differences.textContent;
    expect(shown).not.toMatch(/[0-9a-f]{8}-[0-9a-f]{4}-/);
    expect(shown).not.toMatch(/\bp[12]\b/);
    expect(shown).not.toContain('group_id');
  });
});
