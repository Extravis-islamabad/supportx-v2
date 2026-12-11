import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import {
  fakeConversationEntry,
  fakeIncident,
  fakeIncidentCatalogue,
  fakeIncidentTemplate,
} from '@supportx/api-client/testing';

import { App } from '../../App';
import { consoleApi, listCalls, problem } from '../../test/api';
import { rememberTab } from './tabs';

// The fake session's user (api-client testing fixtures).
const SESSION_USER = '01900000-0000-7000-8000-000000000101';

// WP-020b screens: conversation, notes, followers, counters. Names cite parity file 01.

let restore: () => void = () => undefined;
function api(...args: Parameters<typeof consoleApi>) {
  const fake = consoleApi(...args);
  restore = fake.restore;
  return fake;
}
const ITEM = fakeIncident({ conversation_count: 3 });
const PATH = `/api/v1/incidents/${ITEM.id}`;
const TECH = '01900000-0000-7000-8000-0000000000a1';
const NOTE = fakeConversationEntry();
const PUBLIC_NOTE = fakeConversationEntry({
  id: '01900000-0000-7000-8000-0000000c0e02',
  visibility: 'public',
  body: '<p>We restarted it.</p>',
});
const REPLY = fakeConversationEntry({
  id: '01900000-0000-7000-8000-0000000c0e03',
  kind: 'reply',
  visibility: 'public',
  reply_mode: 'reply',
  recipients: { to: ['rana@demo.test'], cc: [] },
  delivery_state: 'not_sent',
  delivery_reason: 'email_channel_not_configured',
  first_response: true,
});
const COMMON = {
  'GET /api/v1/incidents/settings': { body: fakeIncidentCatalogue() },
  'GET /api/v1/incidents/templates': { body: [fakeIncidentTemplate()] },
  'GET /api/v1/incidents/categories': { body: [] },
  'GET /api/v1/organization/groups': { body: [] },
  'GET /api/v1/organization/sites': { body: [] },
  'GET /api/v1/realtime/lists/incidents': { body: { channels: [] } },
  'GET /api/v1/incidents/reply-templates': { body: [] },
  [`GET ${PATH}`]: { body: ITEM },
  [`GET ${PATH}/followers`]: { body: { items: [], may_manage: true, people: {} } },
  [`GET ${PATH}/conversation`]: {
    body: {
      items: [NOTE, PUBLIC_NOTE, REPLY],
      truncated: false,
      people: { [TECH]: { display_name: 'Tariq Tech', email: 'tariq@demo.test' } },
    },
  },
};

async function openConversation() {
  render(<App />);
  // The description and the three entries (Haider, 2026-11-10: what the tab lists).
  fireEvent.click(await screen.findByRole('tab', { name: 'Conversation (4)' }));
  return screen.findByTestId('conv-timeline');
}

describe('Conversation', () => {
  beforeEach(() => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
  });
  afterEach(() => {
    restore();
  });

  it('UI pass 2: automation and status events read as quiet lines, under System', async () => {
    api({
      routes: {
        ...COMMON,
        [`GET ${PATH}/history`]: {
          body: {
            items: [
              {
                change_id: 'c-route',
                version: 2,
                kind: 'updated',
                occurred_at: new Date().toISOString(),
                actor_id: null,
                actor_name: null,
                actor_type: 'system',
                source: 'rule',
                reason: null,
                automation: { kind: 'rule', name: 'VPN and remote access' },
                changes: [{ field: 'priority', old: null, new: 'p2' }],
              },
            ],
            next_cursor: null,
            people: {},
          },
        },
      },
    });
    const timeline = await openConversation();
    // By default the tab shows what its count says: the description and the three entries,
    // no system lines (QA fix round 2026-11-10, C4: "Conversation (0)" over system lines).
    await within(timeline).findAllByTestId('conv-entry');
    expect(within(timeline).getAllByTestId('conv-entry')).toHaveLength(3);
    expect(within(timeline).getByTestId('conv-description')).toBeDefined();
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    expect(within(timeline).queryByTestId('conv-event')).toBeNull();
    fireEvent.click(within(screen.getByTestId('conv-filter')).getByText('System'));
    const event = await within(timeline).findByTestId('conv-event');
    expect(event.textContent).toContain('Priority');
    expect(event.textContent).not.toMatch(/p2\b|priority\b/); // labels, never codes
    // Only events under "System"; none under "Notes".
    fireEvent.click(screen.getByText('Notes'));
    await waitFor(() => {
      expect(within(timeline).queryByTestId('conv-event')).toBeNull();
    });
  });

  it('REQ-INC-057/061: one timeline; private and public entries look different', async () => {
    api({ routes: COMMON });
    const timeline = await openConversation();
    expect(within(timeline).getByTestId('conv-description').textContent).toContain('9:00');
    const entries = await within(timeline).findAllByTestId('conv-entry');
    expect(entries.map((e) => e.getAttribute('data-visibility'))).toEqual([
      'private',
      'public',
      'public',
    ]);
    expect(entries[0]?.textContent).toContain('Private note');
    expect(entries[0]?.textContent).toContain('Staff only');
    expect(entries[1]?.textContent).toContain('Public note');
    expect(entries[1]?.textContent).toContain('The requester can see this');
    expect(entries[0]?.textContent).toContain('Tariq Tech');
    expect(timeline.textContent).not.toMatch(/\bprivate\b|\bnot_sent\b|email_channel/);
  });

  it('WP-024 pending: a saved reply says plainly it was not sent', async () => {
    api({ routes: COMMON });
    const timeline = await openConversation();
    const notice = await within(timeline).findByTestId('conv-not-sent');
    expect(notice.textContent).toContain('Not sent: email channel not configured');
    expect(within(timeline).getByTestId('conv-first-response')).toBeDefined();
  });

  it('REQ-INC-057 AC2: each filter shows only its kind', async () => {
    api({ routes: COMMON });
    const timeline = await openConversation();
    await within(timeline).findAllByTestId('conv-entry');
    fireEvent.click(screen.getByTitle('Notes'));
    expect(
      within(timeline)
        .getAllByTestId('conv-entry')
        .map((e) => e.getAttribute('data-kind')),
    ).toEqual(['note', 'note']);
    expect(within(timeline).queryByTestId('conv-description')).toBeNull();
    fireEvent.click(screen.getByTitle('Messages'));
    expect(
      within(timeline)
        .getAllByTestId('conv-entry')
        .map((e) => e.getAttribute('data-kind')),
    ).toEqual(['reply']);
    fireEvent.click(screen.getByTitle('System'));
    expect(within(timeline).queryAllByTestId('conv-entry')).toHaveLength(0);
    expect(timeline.textContent).toContain('No system messages yet');
  });

  it('QA P2-05: marking a gone or closed record read never shows an error', async () => {
    const fake = api({
      routes: {
        ...COMMON,
        // As after a trash, merge or convert: the page marks the record read once more.
        [`POST ${PATH}/read`]: { status: 409, body: problem(409, 'record_closed') },
      },
    });
    await openConversation();
    await waitFor(() => {
      expect(fake.find('POST', `${PATH}/read`).length).toBeGreaterThan(0);
    });
    // The app reports errors as a notification, a tick after the call fails.
    await new Promise((resolve) => setTimeout(resolve, 300));
    expect(document.body.textContent).not.toContain(
      'Closed and cancelled records cannot be changed.',
    );
  });

  it('REQ-INC-061: a note is private unless chosen public, sent once with an Idempotency-Key', async () => {
    const fake = api({
      routes: {
        ...COMMON,
        [`POST ${PATH}/conversation`]: {
          status: 201,
          body: { entry: NOTE, not_notified: [], people: {} },
        },
      },
    });
    await openConversation();
    fireEvent.click(screen.getByTestId('conv-add-note'));
    const composer = await screen.findByTestId('conv-composer');
    expect(within(composer).getByTestId<HTMLInputElement>('conv-visibility-private').checked).toBe(
      true,
    );
    const editor = await within(composer).findByTestId('conv-editor');
    // Typing into ProseMirror in jsdom is unreliable; Tiptap hangs its editor on the DOM node.
    const tiptap = (
      editor as HTMLElement & { editor: { commands: { insertContent: (h: string) => void } } }
    ).editor;
    act(() => {
      tiptap.commands.insertContent('Checked the logs');
    });
    await waitFor(() => {
      expect(screen.getByTestId<HTMLButtonElement>('conv-send').disabled).toBe(false);
    });
    fireEvent.click(screen.getByTestId('conv-send'));
    await waitFor(() => {
      expect(fake.find('POST', `${PATH}/conversation`)).toHaveLength(1);
    });
    const [call] = fake.find('POST', `${PATH}/conversation`);
    expect(call?.body).toMatchObject({ kind: 'note', visibility: 'private' });
    expect(call?.headers.get('Idempotency-Key')).toBeTruthy();
  });

  it('REQ-INC-061 AC3: making a note public asks first', async () => {
    const fake = api({
      routes: {
        ...COMMON,
        [`PATCH ${PATH}/conversation/${NOTE.id}`]: { body: { ...NOTE, visibility: 'public' } },
      },
    });
    const timeline = await openConversation();
    const note = (await within(timeline).findAllByTestId('conv-entry'))[0];
    if (note === undefined) throw new Error('no note');
    fireEvent.click(within(note).getByTestId('conv-switch-visibility'));
    expect(await screen.findByText('Make this note public?')).toBeDefined();
    expect(fake.find('PATCH', `${PATH}/conversation/${NOTE.id}`)).toHaveLength(0);
    const popup = screen.getByText('Make this note public?').closest<HTMLElement>('.ant-popover');
    if (popup === null) throw new Error('no confirmation');
    fireEvent.click(within(popup).getByRole('button', { name: 'Make public' }));
    await waitFor(() => {
      expect(fake.find('PATCH', `${PATH}/conversation/${NOTE.id}`)).toHaveLength(1);
    });
    const [call] = fake.find('PATCH', `${PATH}/conversation/${NOTE.id}`);
    expect(call?.headers.get('If-Match')).toBe('"1"');
  });

  it('QA6-INC-01: no mail warning in the reply composer while outgoing mail is set up', async () => {
    api({ routes: COMMON });
    await openConversation();
    fireEvent.click(screen.getByTestId('inc-op-reply').querySelector('button') as HTMLElement);
    const composer = await screen.findByTestId('conv-composer');
    expect(within(composer).queryByTestId('conv-mail-not-set-up')).toBeNull();
  });

  it('template A: with a composer open, its Send is the one primary and the header goes quiet', async () => {
    api({ routes: COMMON });
    await openConversation();
    const header = screen.getByTestId('inc-operations');
    expect(header.querySelectorAll('.ant-btn-primary').length).toBeGreaterThan(0);
    fireEvent.click(screen.getByTestId('inc-op-reply').querySelector('button') as HTMLElement);
    await screen.findByTestId('conv-composer');
    await waitFor(() => {
      expect(header.querySelectorAll('.ant-btn-primary')).toHaveLength(0);
    });
    expect(screen.getByTestId('inc-op-reply')).toBeTruthy(); // Reply stays where it was
    expect(screen.getByTestId('conv-send').className).toContain('ant-btn-primary');
  });

  it('QA6-INC-01: the composer says when outgoing mail is not set up, and who can fix it', async () => {
    api({
      routes: {
        ...COMMON,
        'GET /api/v1/notifications/mail-status': {
          body: {
            mail_configured: false,
            waiting: 2,
            who_can_fix: [{ id: TECH, display_name: 'Aisha Admin' }],
          },
        },
      },
    });
    await openConversation();
    fireEvent.click(screen.getByTestId('inc-op-reply').querySelector('button') as HTMLElement);
    const warned = await screen.findByTestId('conv-mail-not-set-up');
    expect(warned.textContent).toContain("Outgoing e-mail isn't set up yet");
    expect(warned.textContent).toContain('Aisha Admin can set it up.');
  });

  it('reply buttons say why they are disabled', async () => {
    api({
      routes: {
        ...COMMON,
        [`GET ${PATH}`]: {
          body: {
            ...ITEM,
            conversation_actions: ITEM.conversation_actions.map((a) =>
              a.action === 'reply' ? { ...a, allowed: false, reason: 'out_of_scope' } : a,
            ),
          },
        },
      },
    });
    await openConversation();
    // D-155: Reply is the header's; not possible now, it waits in "More" with its reason
    // (REQ-WI-010), and the conversation offers no Reply of its own.
    expect(screen.queryByTestId('inc-op-reply')).toBeNull();
    expect(screen.queryByTestId('conv-reply')).toBeNull();
    fireEvent.click(screen.getByTestId('inc-operations-more'));
    const item = await screen.findByTestId('inc-op-reply-menu');
    expect(item.closest('li')?.getAttribute('aria-disabled')).toBe('true');
    expect(screen.getByTestId<HTMLButtonElement>('conv-add-note').disabled).toBe(false);
  });
});

describe('Followers', () => {
  beforeEach(() => {
    window.history.pushState({}, '', `/incidents/${ITEM.id}`);
    // These tests are about the Details tab: start there (the default is Conversation, D-081).
    rememberTab(SESSION_USER, 'details');
  });
  afterEach(() => {
    restore();
  });

  it('REQ-INC-151: someone following after a hand-over is shown with why and their access', async () => {
    const fake = api({
      routes: {
        ...COMMON,
        [`GET ${PATH}/followers`]: {
          body: {
            items: [
              {
                user_id: TECH,
                reason: 'handed_over',
                grants_access: true,
                since: '2026-10-24T09:00:00Z',
                removable: true,
              },
            ],
            may_manage: true,
            people: { [TECH]: { display_name: 'Tariq Tech', email: 'tariq@demo.test' } },
          },
        },
        [`DELETE ${PATH}/followers/${TECH}`]: {
          body: { items: [], may_manage: true, people: {} },
        },
      },
    });
    render(<App />);
    const card = await screen.findByTestId('inc-followers');
    const row = await within(card).findByTestId('inc-follower');
    expect(row.textContent).toContain('Tariq Tech');
    expect(row.textContent).toContain('Kept after handing it over');
    expect(row.textContent).toContain('Sees it by following');
    expect(row.textContent).not.toContain('handed_over');
    fireEvent.click(within(row).getByTestId('inc-follower-remove'));
    // They see it only by following: removing them asks first (QA BUG-09).
    fireEvent.click(await screen.findByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(fake.find('DELETE', `${PATH}/followers/${TECH}`)).toHaveLength(1);
    });
  });
});

describe('Personal counters', () => {
  beforeEach(() => {
    window.history.pushState({}, '', '/incidents');
  });
  afterEach(() => {
    restore();
  });

  it('REQ-INC-128: counters show live counts and open the matching view', async () => {
    const fake = api({
      routes: {
        ...COMMON,
        'GET /api/v1/incidents/views': { body: [{ view: 'open', count: 1, capped: false }] },
        'GET /api/v1/incidents': {
          body: { items: [], has_more: false, next_cursor: null, estimated_total: 0, people: {} },
        },
        'GET /api/v1/incidents/counters': {
          body: [
            { counter: 'my_overdue', count: 2, capped: false },
            { counter: 'my_due_today', count: 0, capped: false },
            { counter: 'waiting_on_me', count: 4, capped: false },
            { counter: 'updated_by_others', count: 1, capped: false },
            { counter: 'unassigned_in_my_groups', count: 3, capped: false },
          ],
        },
      },
    });
    render(<App />);
    const waiting = await screen.findByTestId('inc-counter-waiting_on_me');
    await waitFor(() => {
      expect(waiting.textContent).toBe('4Waiting on me');
    });
    fireEvent.click(waiting);
    await waitFor(() => {
      const last = listCalls(fake, '/api/v1/incidents').at(-1);
      expect(last?.url.searchParams.get('view')).toBe('waiting_on_me');
    });
    expect(waiting.getAttribute('aria-pressed')).toBe('true');
  });
});
