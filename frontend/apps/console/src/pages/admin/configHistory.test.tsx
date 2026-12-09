import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeNotificationRule, fakeSession } from '@supportx/api-client/testing';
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
    expect(listed.textContent).toBe(
      'Recipients: Assigned technician → Assigned technician, Followers',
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
});
