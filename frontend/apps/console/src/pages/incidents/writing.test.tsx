import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { AiSettings } from '@supportx/api-client';
import { AppearanceProvider } from '@supportx/ui';

import { consoleApi, fakeSession } from '../../test/api';
import { WritingHelp } from './WritingHelp';
import { asParagraphs, plainText } from './writingText';

// WP-038 writing help (REQ-INC-136): a draft or the typed text improved, reviewed in a panel
// with Insert, Replace and Discard; nothing is sent from there.

const RECORD = '01900000-0000-7000-8000-00000000a001';
const CALL = '01900000-0000-7000-8000-00000000c001';
const settings = (off: string[] = []): AiSettings => ({
  enabled: true,
  disabled_features: off,
  mask_local: false,
  store_text: true,
  log_retention_days: 30,
  summary_sources: ['description', 'replies', 'public_notes'],
  version: 1,
  features: ['reply_draft', 'text_improve'].map((code) => ({
    code,
    area: 'writing' as const,
    enabled: !off.includes(code),
    input_limit: 24000,
  })),
  provider: { name: 'fake', model: 'qwen3-4b', external: false },
});

let restore: () => void = () => undefined;
afterEach(() => {
  restore();
});

function wrap(node: ReactNode) {
  return (
    <AppearanceProvider>
      <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>
    </AppearanceProvider>
  );
}

const DRAFTED = [
  { t: 'We are testing the fix.\n\n' },
  { t: 'Please try <again> tomorrow.' },
  {
    done: true,
    model: 'qwen3-4b',
    external: false,
    call_id: CALL,
    checked: true,
    truncated: false,
  },
];

function api(
  off: string[] = [],
  { aiAccess = true, lines = DRAFTED }: { aiAccess?: boolean; lines?: object[] } = {},
) {
  const me = fakeSession({ roles: ['technician'] });
  const fake = consoleApi({
    me: aiAccess
      ? me
      : { ...me, permissions: (me.permissions ?? []).filter((p) => p.key !== 'ai.use_writing') },
    routes: {
      'GET /api/v1/ai/settings': { body: settings(off) },
      // Streamed (AI-quality PR 2): the words as the model writes them, the call last.
      [`POST /api/v1/ai/writing/incident/${RECORD}/stream`]: {
        ndjson: lines,
      },
      [`POST /api/v1/ai/calls/${CALL}/outcome`]: { status: 204 },
    },
  });
  restore = fake.restore;
  return fake;
}

describe('writing help', () => {
  it('turns HTML into text and text into safe paragraphs', () => {
    expect(plainText('<p>Hello <b>there</b></p>')).toBe('Hello there');
    // QA-2026-11-11 V-16: paragraphs and list items never run together ("device.Still").
    expect(
      plainText('<p>New MFA device.</p><p>Still stuck?</p><ul><li>One</li><li>Two</li></ul>'),
    ).toBe('New MFA device. Still stuck? One Two');
    expect(asParagraphs('One <b>\nline\n\nTwo')).toBe('<p>One &lt;b&gt;<br>line</p><p>Two</p>');
  });

  it('REQ-INC-136: a draft from an instruction, inserted after review, and the outcome kept', async () => {
    const fake = api();
    const insert = vi.fn();
    const replace = vi.fn();
    const onUsed = vi.fn();
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={insert}
          replace={replace}
          onUsed={onUsed}
        />,
      ),
    );
    fireEvent.click(await screen.findByTestId('writing-help-open'));
    fireEvent.change(await screen.findByTestId('writing-help-instruction'), {
      target: { value: 'Say we are testing the fix' },
    });
    fireEvent.click(screen.getByTestId('writing-help-ask'));
    expect((await screen.findByTestId<HTMLTextAreaElement>('writing-help-text')).value).toContain(
      'We are testing the fix.',
    );
    // REQ-AI-047: the draft's review area carries the shared notice.
    expect(within(screen.getByTestId('writing-help-answer')).getByTestId('ai-notice')).toBeTruthy();
    // REQ-AI-013 AC1: which model suggested it, and where that model runs.
    expect(screen.getByTestId('writing-help-answer').textContent).toContain(
      'Suggested by AI (qwen3-4b, in your installation)',
    );
    const [call] = fake.find('POST', `/api/v1/ai/writing/incident/${RECORD}/stream`);
    expect(call?.body).toEqual({
      mode: 'draft',
      kind: 'reply',
      instruction: 'Say we are testing the fix',
    });
    fireEvent.click(screen.getByTestId('writing-help-insert'));
    expect(insert).toHaveBeenCalledWith(
      '<p>We are testing the fix.</p><p>Please try &lt;again&gt; tomorrow.</p>',
    );
    expect(replace).not.toHaveBeenCalled();
    // REQ-AI-034 AC2: settled when the reply is sent (accepted or edited), not on Insert.
    expect(onUsed).toHaveBeenCalledWith(
      CALL,
      'We are testing the fix.\n\nPlease try <again> tomorrow.',
    );
    expect(fake.find('POST', `/api/v1/ai/calls/${CALL}/outcome`)).toHaveLength(0);
  });

  it('REQ-AI-044 AC2: the suggestion is edited in the review area and inserted as edited', async () => {
    const insert = vi.fn();
    api();
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={insert}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    fireEvent.click(await screen.findByTestId('writing-help-open'));
    fireEvent.change(await screen.findByTestId('writing-help-instruction'), {
      target: { value: 'Say we are testing the fix' },
    });
    fireEvent.click(screen.getByTestId('writing-help-ask'));
    const text = await screen.findByTestId('writing-help-text');
    expect(insert).not.toHaveBeenCalled(); // nothing changes until the person inserts it
    fireEvent.change(text, { target: { value: 'We fixed it.' } });
    fireEvent.click(screen.getByTestId('writing-help-insert'));
    expect(insert).toHaveBeenCalledWith('<p>We fixed it.</p>');
  });

  it('REQ-AI-034 AC3: closing the panel with a suggestion waiting records "ignored"', async () => {
    const fake = api();
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={vi.fn()}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    fireEvent.click(await screen.findByTestId('writing-help-open'));
    fireEvent.change(await screen.findByTestId('writing-help-instruction'), {
      target: { value: 'Say we are testing the fix' },
    });
    fireEvent.click(screen.getByTestId('writing-help-ask'));
    await screen.findByTestId('writing-help-text');
    fireEvent.click(
      within(screen.getByTestId('writing-help')).getByRole('button', { name: /close/i }),
    );
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/ai/calls/${CALL}/outcome`)[0]?.body).toEqual({
        outcome: 'ignored',
      });
    });
  });

  it('REQ-AI-022: a streamed draft that fails the harmful-output check leaves nothing on screen', async () => {
    api([], {
      lines: [{ t: 'Something the check refuses' }, { error: 'ai_output_unsafe' }],
    });
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={vi.fn()}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    fireEvent.click(await screen.findByTestId('writing-help-open'));
    fireEvent.change(await screen.findByTestId('writing-help-instruction'), {
      target: { value: 'Say something' },
    });
    fireEvent.click(screen.getByTestId('writing-help-ask'));
    await waitFor(() => {
      expect(document.body.textContent).not.toContain('Something the check refuses');
    });
    expect(screen.queryByTestId('writing-help-insert')).toBeNull(); // nothing to insert
  });

  it('REQ-AI-013: a draft from a model outside the installation says so', async () => {
    api([], {
      lines: [
        { t: 'Hello.' },
        { done: true, model: 'gpt-x', external: true, call_id: CALL, checked: true },
      ],
    });
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={vi.fn()}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    fireEvent.click(await screen.findByTestId('writing-help-open'));
    fireEvent.change(await screen.findByTestId('writing-help-instruction'), {
      target: { value: 'Greet them' },
    });
    fireEvent.click(screen.getByTestId('writing-help-ask'));
    expect((await screen.findByTestId('writing-help-answer')).textContent).toContain(
      'Suggested by AI (gpt-x, outside your installation)',
    );
  });

  it('REQ-AI-013: an answer that does not say where its model runs names no place', async () => {
    api([], {
      lines: [{ t: 'Hello.' }, { done: true, model: 'qwen3-4b', call_id: CALL, checked: true }],
    });
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={vi.fn()}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    fireEvent.click(await screen.findByTestId('writing-help-open'));
    fireEvent.change(await screen.findByTestId('writing-help-instruction'), {
      target: { value: 'Greet them' },
    });
    fireEvent.click(screen.getByTestId('writing-help-ask'));
    const answer = await screen.findByTestId('writing-help-answer');
    expect(answer.textContent).toContain('Suggested by AI (qwen3-4b).');
    expect(answer.textContent).not.toContain('installation');
  });

  it('REQ-AI-017: a draft over the input limit says it read the most recent part', async () => {
    api([], {
      lines: [
        { t: 'A draft.' },
        { done: true, model: 'qwen3-4b', call_id: CALL, checked: false, truncated: true },
      ],
    });
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={vi.fn()}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    fireEvent.click(await screen.findByTestId('writing-help-open'));
    fireEvent.change(await screen.findByTestId('writing-help-instruction'), {
      target: { value: 'Draft it' },
    });
    fireEvent.click(screen.getByTestId('writing-help-ask'));
    expect(await screen.findByTestId('writing-help-truncated')).toBeTruthy();
    expect(screen.getByTestId('writing-help-not-checked')).toBeTruthy(); // REQ-AI-022 Q6
  });

  it('improving the typed text: translate needs a language; Discard is recorded', async () => {
    const fake = api(['reply_draft']); // only improving is on: no mode switch shown
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="note"
          html="<p>we fix it soon</p>"
          insert={vi.fn()}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    fireEvent.click(await screen.findByTestId('writing-help-open'));
    expect(screen.queryByTestId('writing-help-mode')).toBeNull();
    fireEvent.click(screen.getByTestId('writing-help-ask'));
    await screen.findByTestId('writing-help-text');
    expect(fake.find('POST', `/api/v1/ai/writing/incident/${RECORD}/stream`)[0]?.body).toEqual({
      mode: 'improve',
      kind: 'note',
      text: 'we fix it soon',
      style: 'correct',
    });
    fireEvent.click(screen.getByTestId('writing-help-discard'));
    await waitFor(() => {
      expect(fake.find('POST', `/api/v1/ai/calls/${CALL}/outcome`)[0]?.body).toEqual({
        outcome: 'discarded',
      });
    });
    expect(screen.queryByTestId('writing-help-answer')).toBeNull();
  });

  it('REQ-AI-028: is absent for a role without "use writing help", the features being on', async () => {
    api([], { aiAccess: false });
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={vi.fn()}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByTestId('writing-help-open')).toBeNull();
  });

  it('is absent while both writing features are off', async () => {
    api(['reply_draft', 'text_improve']);
    render(
      wrap(
        <WritingHelp
          recordId={RECORD}
          kind="reply"
          html=""
          insert={vi.fn()}
          replace={vi.fn()}
          onUsed={vi.fn()}
        />,
      ),
    );
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByTestId('writing-help-open')).toBeNull();
  });
});
