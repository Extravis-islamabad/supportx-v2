import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import type { AiCall } from '@supportx/api-client';
import { fakePermissions } from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi, fakeSession } from '../../test/api';

// WP-059a S4b (REQ-AI-033): Admin › AI › Log, for `ai.view_logs` holders.

let restore: () => void = () => undefined;
beforeEach(() => {
  setDefaultClientFactory(inertClientFactory);
});
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const CALL: AiCall = {
  id: '01900000-0000-7000-8000-0000000000c1',
  created_at: '2026-12-01T09:30:00Z',
  feature: 'conversation_summary',
  user_id: '01900000-0000-7000-8000-0000000000aa',
  record_type: 'incident',
  record_id: '01900000-0000-7000-8000-0000000000b1',
  provider: 'fake',
  model: 'qwen3-4b-q4',
  status: 'ok',
  error_code: null,
  masked: true,
  masked_values: 2,
  masked_input: '[user]\n⟦NAME_1⟧ cannot open mail.',
  output: 'The requester cannot open mail.',
  input_tokens: 40,
  output_tokens: 12,
  latency_ms: 300,
  guardrail_events: [],
  outcome: 'edited',
  edit_ratio: 20,
  rating: null,
};
const SETTINGS = {
  enabled: true,
  disabled_features: [],
  mask_local: false,
  store_text: true,
  log_retention_days: 30,
  summary_sources: ['description', 'replies', 'public_notes'],
  version: 1,
  features: [{ code: 'conversation_summary', area: 'summaries', enabled: true }],
  provider: { name: 'fake', model: 'qwen3-4b-q4', external: false },
};

const LOG_CHANNEL = 't:demo:queue:ai_calls';

function api(withLogs: boolean) {
  const permissions = [
    ...fakePermissions('tenant_admin'),
    ...(withLogs
      ? [{ key: 'ai.view_logs', scope: 'all', scopes: ['all'], conditional: false }]
      : []),
  ];
  const fake = consoleApi({
    me: fakeSession({ roles: ['tenant_admin', 'technician'] }, { permissions } as never),
    routes: {
      'GET /api/v1/ai/settings': { body: SETTINGS },
      'GET /api/v1/ai/calls': { body: { items: [CALL], next_cursor: null, has_more: false } },
      [`GET /api/v1/ai/calls/${CALL.id}`]: { body: CALL },
      'GET /api/v1/realtime/lists/ai_calls': { body: { channels: [LOG_CHANNEL] } },
    },
  });
  restore = fake.restore;
  return fake;
}

describe('the AI log', () => {
  it('lists calls in words, filters by feature, and reads an entry only when opened', async () => {
    window.history.pushState({}, '', '/admin/ai/log');
    const fake = api(true);
    render(<App />);
    const page = await screen.findByTestId('ai-log');
    await within(page).findByText('Conversation summary');
    expect(within(page).getByText('Answered')).toBeTruthy();
    expect(within(page).getByText('Edited')).toBeTruthy();
    expect(page.textContent).not.toMatch(/conversation_summary|ai_outcome|ai_call_status/);
    expect(fake.find('GET', `/api/v1/ai/calls/${CALL.id}`)).toHaveLength(0); // not yet opened
    fireEvent.mouseDown(within(screen.getByTestId('ai-log-feature')).getByRole('combobox'));
    fireEvent.click(await screen.findByTitle('Conversation summary'));
    await waitFor(() => {
      const last = fake.find('GET', '/api/v1/ai/calls').at(-1);
      expect(JSON.parse(last?.url.searchParams.get('filter') ?? '{}')).toEqual({
        and: [{ field: 'feature', op: 'eq', value: 'conversation_summary' }],
      });
    });
    fireEvent.click(screen.getByTestId(`ai-log-open-${CALL.id}`));
    const entry = await screen.findByTestId('ai-log-sent');
    expect(entry.textContent).toContain('⟦NAME_1⟧'); // masked, as the log keeps it
    expect(fake.find('GET', `/api/v1/ai/calls/${CALL.id}`)).toHaveLength(1);
  });

  it('a new call or outcome refreshes the log live, once per burst (rule c, #667)', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/admin/ai/log');
    const fake = api(true);
    render(<App />);
    await screen.findByTestId('ai-log');
    await waitFor(() => {
      expect(realtime.channels()).toContain(LOG_CHANNEL);
    });
    const before = fake.find('GET', '/api/v1/ai/calls').length;
    act(() => {
      // A busy tenant: one trailing refresh, never one per call.
      for (let i = 0; i < 3; i += 1) {
        realtime.publish(LOG_CHANNEL, { type: 'ai_calls.changed', ids: [] });
      }
    });
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/ai/calls').length).toBe(before + 1);
    });
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(fake.find('GET', '/api/v1/ai/calls').length).toBe(before + 1);
  });

  it('without the right, the page says so and asks for nothing', async () => {
    window.history.pushState({}, '', '/admin/ai/log');
    const fake = api(false);
    render(<App />);
    await screen.findByText(/AI log/);
    expect(screen.queryByTestId('ai-log')).toBeNull();
    expect(fake.find('GET', '/api/v1/ai/calls')).toHaveLength(0);
    expect(fake.find('GET', '/api/v1/realtime/lists/ai_calls')).toHaveLength(0); // no channel
  });
});
