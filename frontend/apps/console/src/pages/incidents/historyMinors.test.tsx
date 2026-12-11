import { act, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import {
  fakeIncident,
  fakeIncidentCatalogue,
  fakeIncidentTemplate,
} from '@supportx/api-client/testing';

import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';
import { rememberTab } from './tabs';

// QA 12-09 part 2: P2-10 (a value history keeps out read "(empty)") and P2-02 (a field saved
// as it was read "from X to X").

const SESSION_USER = '01900000-0000-7000-8000-000000000101';
const ITEM = fakeIncident();
const PATH = `/api/v1/incidents/${ITEM.id}`;

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const entry = (id: string, changes: unknown[]) => ({
  change_id: id,
  version: 2,
  kind: 'updated',
  occurred_at: new Date().toISOString(),
  actor_id: null,
  actor_name: 'Sana Malik',
  actor_type: 'user',
  source: 'ui',
  reason: null,
  automation: null,
  changes,
});

describe('History lines', () => {
  it('P2-10 and P2-02: a kept-out value says only that it changed; a non-change is not listed', async () => {
    const fake = consoleApi({
      routes: {
        'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
        'GET /api/v1/incidents/templates': { body: [fakeIncidentTemplate()] },
        'GET /api/v1/incidents/categories': { body: [] },
        'GET /api/v1/organization/groups': { body: [] },
        'GET /api/v1/organization/sites': { body: [] },
        [`GET ${PATH}`]: { body: ITEM, headers: { ETag: '"1"' } },
        [`GET ${PATH}/history`]: {
          body: {
            items: [
              entry('c-1', [{ field: 'major_reason', old: null, new: null }]),
              entry('c-2', [
                { field: 'subject', old: 'VPN drops', new: 'VPN drops' },
                { field: 'urgency', old: 'low', new: 'high' },
              ]),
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
    const reason = await screen.findByText('Sana Malik changed Why it is major');
    expect(reason).toBeTruthy();
    const page = document.body.textContent;
    expect(page).not.toContain('(empty)');
    expect(page).not.toContain('VPN drops');
    expect(within(document.body).getAllByText(/Urgency/).length).toBeGreaterThan(0);
  });

  it('P2-02: a task added elsewhere refreshes the history and its count, no reload', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    const fake = consoleApi({
      routes: {
        'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
        'GET /api/v1/incidents/templates': { body: [fakeIncidentTemplate()] },
        'GET /api/v1/incidents/categories': { body: [] },
        'GET /api/v1/organization/groups': { body: [] },
        'GET /api/v1/organization/sites': { body: [] },
        [`GET ${PATH}`]: { body: ITEM, headers: { ETag: '"1"' } },
        [`GET ${PATH}/history`]: { body: { items: [], next_cursor: null, people: {} } },
      },
    });
    restore = fake.restore;
    rememberTab(SESSION_USER, 'history');
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    render(<App />);
    await screen.findByRole('tab', { name: /History/ });
    await waitFor(() => {
      expect(realtime.channels().some((name) => name.endsWith(`:wi:${ITEM.id}`))).toBe(true);
    });
    const record = fake.find('GET', PATH).length;
    const history = fake.find('GET', `${PATH}/history`).length;
    act(() => {
      realtime.publish(`:wi:${ITEM.id}`, {
        type: 'work_items.part_changed',
        ids: [ITEM.id],
        fields: ['task'],
      });
    });
    await waitFor(() => {
      expect(fake.find('GET', PATH).length).toBeGreaterThan(record);
    });
    await waitFor(() => {
      expect(fake.find('GET', `${PATH}/history`).length).toBeGreaterThan(history);
    });
  });
});
