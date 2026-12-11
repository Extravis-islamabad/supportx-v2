import { render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import {
  fakeIncident,
  fakeIncidentCatalogue,
  fakeIncidentTemplate,
} from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { rememberTab } from './tabs';

// QA P4-08: a trigger's private note read as by "Someone", and History neither named the
// trigger nor said a note was added ("set Conversation to Private note").

const SESSION_USER = '01900000-0000-7000-8000-000000000101';
const ITEM = fakeIncident();
const PATH = `/api/v1/incidents/${ITEM.id}`;

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

const COMMON = {
  'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
  'GET /api/v1/incidents/templates': { body: [fakeIncidentTemplate()] },
  'GET /api/v1/incidents/categories': { body: [] },
  'GET /api/v1/organization/groups': { body: [] },
  'GET /api/v1/organization/sites': { body: [] },
  [`GET ${PATH}`]: { body: ITEM, headers: { ETag: '"1"' } },
};

describe("a trigger's note", () => {
  it('History names the trigger and says a note was added', async () => {
    const fake = consoleApi({
      routes: {
        ...COMMON,
        [`GET ${PATH}/history`]: {
          body: {
            items: [
              {
                change_id: 'c-1',
                version: 2,
                kind: 'child_added',
                occurred_at: new Date().toISOString(),
                actor_id: null,
                actor_name: null,
                actor_type: 'system',
                source: 'rule',
                reason: null,
                automation: { kind: 'trigger', trigger_id: 't-1', trigger: 'Tell the desk' },
                changes: [{ field: 'conversation_entry', old: null, new: 'private_note' }],
              },
            ],
            next_cursor: null,
            people: {},
          },
        },
      },
    });
    restore = fake.restore;
    rememberTab(SESSION_USER, 'history');
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    render(<App />);
    expect(await screen.findByText(/By the trigger “Tell the desk”/)).toBeTruthy();
    expect(screen.getByText(/added to the conversation: Private note/)).toBeTruthy();
    expect(screen.queryByText(/set Conversation/)).toBeNull();
  });

  it('with no author reads as by Automation, not Someone', async () => {
    const fake = consoleApi({
      routes: {
        ...COMMON,
        [`GET ${PATH}/conversation`]: {
          body: {
            items: [
              {
                id: 'e-1',
                kind: 'note',
                visibility: 'private',
                reply_mode: null,
                body: '<p>Check the VPN first</p>',
                created_at: new Date().toISOString(),
                created_by: null,
                automatic: false,
                delivery_reason: null,
                delivery_state: null,
                delivery_updated_at: null,
                first_response: false,
                mentioned_ids: [],
                recipients: null,
                version: 1,
              },
            ],
            next_cursor: null,
            people: {},
          },
        },
      },
    });
    restore = fake.restore;
    rememberTab(SESSION_USER, 'conversation');
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    render(<App />);
    await screen.findByText('Check the VPN first');
    expect(screen.getAllByText('Automation').length).toBeGreaterThan(0);
    expect(screen.queryByText('Someone')).toBeNull();
  });
});
