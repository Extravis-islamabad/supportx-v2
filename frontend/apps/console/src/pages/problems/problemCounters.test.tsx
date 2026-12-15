import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { fakeIncidentCatalogue } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, listCalls } from '../../test/api';

// REQ-PRB-074: personal problem counters on the problems list, live on its list channel.

const CHANNEL = 't:demo:queue:problems';
const counter = (code: string, count: number) => ({ counter: code, count, capped: false });

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

describe('REQ-PRB-074: problem counters', () => {
  it('AC1: picking up an unassigned problem lowers "Unassigned in my groups" live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    let unassigned = 1;
    const fake = consoleApi({
      routes: {
        'GET /api/v1/realtime/lists/problems': { body: { channels: [CHANNEL] } },
        'GET /api/v1/problems': {
          body: { items: [], next_cursor: null, has_more: false, people: {} },
        },
        'GET /api/v1/problems/settings': { body: fakeIncidentCatalogue() },
        'GET /api/v1/problem-repeats/hits': { body: [] },
        'GET /api/v1/problems/views': { body: [{ view: 'all_open', count: 1, capped: false }] },
        'GET /api/v1/problems/counters': () => ({
          body: [
            counter('my_overdue', 2),
            counter('my_due_today', 0),
            counter('waiting_on_me', 3),
            counter('updated_by_others', 0),
            counter('unassigned_in_my_groups', unassigned),
          ],
        }),
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/problems');
    render(<App />);
    const count = await screen.findByTestId('prb-counter-unassigned_in_my_groups-count');
    await waitFor(() => {
      expect(count.textContent).toBe('1');
    });
    // A missed target date is "Overdue" (a problem's target is its resolution due time).
    expect(screen.getByTestId('prb-counter-my_overdue-count').textContent).toBe('2');
    await waitFor(() => {
      expect(realtime.channels()).toContain(CHANNEL);
    });
    unassigned = 0; // a group member picked it up
    act(() => {
      realtime.publish(':queue:problems', { type: 'work_items.changed', ids: ['p-1'] });
    });
    await waitFor(() => {
      expect(screen.getByTestId('prb-counter-unassigned_in_my_groups-count').textContent).toBe('0');
    });
  });

  it('a counter opens the view of the same code, named in the view selector', async () => {
    const fake = consoleApi({
      routes: {
        'GET /api/v1/problems': {
          body: { items: [], next_cursor: null, has_more: false, people: {} },
        },
        'GET /api/v1/problems/settings': { body: fakeIncidentCatalogue() },
        'GET /api/v1/problem-repeats/hits': { body: [] },
        'GET /api/v1/problems/views': { body: [{ view: 'all_open', count: 1, capped: false }] },
        'GET /api/v1/problems/counters': {
          body: [counter('my_overdue', 2), counter('unassigned_in_my_groups', 1)],
        },
      },
    });
    restore = fake.restore;
    window.history.pushState({}, '', '/problems');
    render(<App />);
    fireEvent.click(await screen.findByTestId('prb-counter-my_overdue'));
    await waitFor(() => {
      expect(
        listCalls(fake, '/api/v1/problems').some((c) =>
          c.url.toString().includes('view=my_overdue'),
        ),
      ).toBe(true);
    });
    expect(screen.getByTestId('prb-counter-my_overdue').getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('prb-view').textContent).toContain('Assigned to me, overdue (2)');
  });
});
