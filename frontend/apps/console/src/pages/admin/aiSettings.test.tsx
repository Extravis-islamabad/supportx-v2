import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import type { AiSettings } from '@supportx/api-client';
import {
  fakeEntitlements,
  fakeSession,
  type FakeRoute,
  problem,
} from '@supportx/api-client/testing';
import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { scriptedRealtime } from '@supportx/realtime/testing';

import { App } from '../../App';
import { consoleApi } from '../../test/api';

// WP-037: Admin › AI (REQ-AI-027, 018, 031).

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
  setDefaultClientFactory(inertClientFactory);
});

const ADMIN = fakeSession({ roles: ['tenant_admin', 'technician'] });
const SETTINGS: AiSettings = {
  enabled: true,
  disabled_features: [],
  mask_local: false,
  store_text: true,
  log_retention_days: 30,
  summary_sources: ['description', 'replies', 'public_notes'],
  version: 4,
  features: [
    { code: 'reply_draft', area: 'writing', enabled: true, input_limit: 24000 },
    { code: 'text_improve', area: 'writing', enabled: true, input_limit: 24000 },
    { code: 'conversation_summary', area: 'summaries', enabled: true, input_limit: 24000 },
    { code: 'possible_duplicates', area: 'predictions', enabled: true, input_limit: 24000 },
  ],
  provider: { name: 'openai_compatible', model: 'qwen3-4b', external: false },
};

function api(routes: Record<string, FakeRoute> = {}, me = ADMIN) {
  const fake = consoleApi({
    me,
    routes: { 'GET /api/v1/ai/settings': { body: SETTINGS }, ...routes },
  });
  restore = fake.restore;
  return fake;
}

describe('Admin › AI', () => {
  it('lists the features by area in labels, with the model and where it runs', async () => {
    window.history.pushState({}, '', '/admin/ai');
    api();
    render(<App />);
    const page = await screen.findByTestId('ai-settings');
    expect(within(page).getByRole('heading', { name: 'Writing' })).toBeDefined();
    expect(within(page).getByText('Conversation summary')).toBeDefined();
    expect(within(page).getByTestId('ai-model').textContent).toContain(
      'qwen3-4b (in your installation)',
    );
    expect(page.textContent).not.toMatch(/reply_draft|conversation_summary|summaries/);
  });

  it('QA6S-AI-01: the built-in stand-in model is never named to admins', async () => {
    window.history.pushState({}, '', '/admin/ai');
    api({
      'GET /api/v1/ai/settings': {
        body: { ...SETTINGS, provider: { name: 'fake', model: 'fake', external: false } },
      },
    });
    render(<App />);
    const model = await screen.findByTestId('ai-model');
    expect(model.textContent).toContain('No AI model is connected to this server.');
    expect(model.textContent).not.toMatch(/fake/);
  });

  it('switching a feature off asks first, says what happens, then saves with If-Match', async () => {
    window.history.pushState({}, '', '/admin/ai');
    const fake = api({
      'PATCH /api/v1/ai/settings': {
        body: { ...SETTINGS, disabled_features: ['conversation_summary'], version: 5 },
      },
    });
    render(<App />);
    // Template E (D-147): a switch changes the draft; the one save bar saves (and asks first).
    fireEvent.click(await screen.findByTestId('ai-feature-conversation_summary'));
    expect(fake.find('PATCH', '/api/v1/ai/settings')).toHaveLength(0);
    fireEvent.click(await screen.findByTestId('settings-save'));
    const dialog = await screen.findByRole('dialog', {
      name: /Switch off “Conversation summary”\?/,
    });
    expect(dialog.textContent).toContain('Results already made stay in the history');
    expect(fake.find('PATCH', '/api/v1/ai/settings')).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Switch off' }));
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/ai/settings')).toHaveLength(1);
    });
    const [call] = fake.find('PATCH', '/api/v1/ai/settings');
    expect(call?.body).toEqual({ disabled_features: ['conversation_summary'] });
    expect(call?.headers.get('If-Match')).toBe('"4"');
  });

  it('follows another admin’s change live', async () => {
    const realtime = scriptedRealtime();
    setDefaultClientFactory(realtime.factory);
    window.history.pushState({}, '', '/admin/ai');
    const fake = api();
    render(<App />);
    await screen.findByTestId('ai-settings');
    await waitFor(() => {
      expect(realtime.channels().some((name) => name.endsWith(':broadcast'))).toBe(true);
    });
    const before = fake.find('GET', '/api/v1/ai/settings').length;
    act(() => {
      realtime.publish(':broadcast', { type: 'ai.settings_changed', ids: [] });
    });
    await waitFor(() => {
      expect(fake.find('GET', '/api/v1/ai/settings').length).toBeGreaterThan(before);
    });
  });

  it('is not offered to a technician', async () => {
    window.history.pushState({}, '', '/admin/ai');
    api({}, fakeSession());
    render(<App />);
    expect(await screen.findByText(/You do not have permission to do this\./)).toBeDefined();
  });

  it('coverage §17 item 3: a read-only licence shows the switches but changes nothing', async () => {
    window.history.pushState({}, '', '/admin/ai');
    api({
      'GET /api/v1/entitlements': {
        body: fakeEntitlements({ state: 'read_only', state_reason: 'expired', writable: false }),
      },
    });
    render(<App />);
    const master = await screen.findByTestId<HTMLButtonElement>('ai-master');
    expect(master.disabled).toBe(true);
    expect(screen.getByTestId<HTMLButtonElement>('ai-mask-local').disabled).toBe(true);
  });

  it('template E: every change waits for the one save bar and goes in one save', async () => {
    window.history.pushState({}, '', '/admin/ai');
    const fake = api({
      'PATCH /api/v1/ai/settings': { body: { ...SETTINGS, log_retention_days: 60, version: 5 } },
    });
    render(<App />);
    fireEvent.click(await screen.findByTestId('ai-mask-local'));
    fireEvent.change(screen.getByTestId('ai-retention'), { target: { value: '60' } });
    // Nothing applied on its own, and no Save inside a card.
    expect(fake.find('PATCH', '/api/v1/ai/settings')).toHaveLength(0);
    expect(screen.queryByTestId('ai-retention-save')).toBeNull();
    expect(screen.getByTestId('settings-save-bar').textContent).toMatch(/2/);
    fireEvent.click(screen.getByTestId('settings-save'));
    await waitFor(() => {
      expect(fake.find('PATCH', '/api/v1/ai/settings')).toHaveLength(1);
    });
    const [call] = fake.find('PATCH', '/api/v1/ai/settings');
    expect(call?.body).toEqual({ mask_local: !SETTINGS.mask_local, log_retention_days: 60 });
    expect(call?.headers.get('If-Match')).toBe('"4"');
  });

  it('WP-059a S2b: a masking pattern is tried, refused with its reason, added, and reported', async () => {
    window.history.pushState({}, '', '/admin/ai');
    const fake = api({
      'GET /api/v1/ai/masking-report': {
        body: [{ day: '2026-11-30', feature: 'conversation_summary', kind: 'SENSITIVE', count: 3 }],
      },
      'POST /api/v1/ai/mask-patterns/try': {
        body: { masked: 'Moved ⟦SENSITIVE_1⟧ today.', caught: 1 },
      },
      'POST /api/v1/ai/mask-patterns': {
        status: 422,
        body: problem(422, 'validation_failed', {
          errors: [
            {
              field: 'body.pattern',
              code: 'ai_mask_pattern_nested_quantifier',
              message_key: 'errors.field.ai_mask_pattern_nested_quantifier',
              params: {},
            },
          ],
        }),
      },
    });
    render(<App />);
    const card = await screen.findByTestId('ai-card-mask-patterns');
    expect(within(card).getByText('No patterns yet.')).toBeDefined();
    await waitFor(() => {
      expect(within(card).getByTestId('ai-mask-report').textContent).toContain('Your patterns');
    });
    // Counts by kind and feature in labels, never a code.
    expect(card.textContent).not.toMatch(/SENSITIVE|conversation_summary/);
    fireEvent.change(within(card).getByTestId('ai-mask-name'), {
      target: { value: 'Account' },
    });
    fireEvent.change(within(card).getByTestId('ai-mask-pattern'), {
      target: { value: '\\bACC-\\d{8}\\b' },
    });
    fireEvent.change(within(card).getByTestId('ai-mask-sample'), {
      target: { value: 'Moved ACC-00112233 today.' },
    });
    fireEvent.click(within(card).getByTestId('ai-mask-try'));
    expect((await within(card).findByTestId('ai-mask-tried')).textContent).toContain(
      '1 value would be hidden:',
    );
    expect(fake.find('POST', '/api/v1/ai/mask-patterns')).toHaveLength(0); // trying saves nothing
    fireEvent.click(within(card).getByTestId('ai-mask-add'));
    expect((await within(card).findByRole('alert')).textContent).toContain(
      'A repeated part cannot hold another repeat',
    );
    const [call] = fake.find('POST', '/api/v1/ai/mask-patterns');
    expect(call?.headers.get('Idempotency-Key')).toBeTruthy();
  });
});
