import { afterEach, describe, expect, it, vi } from 'vitest';

import { streamAi } from './aiStream';
import { ApiError } from './errors';

const encoder = new TextEncoder();
const original = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = original;
});

/** A fetch whose body sends `lines` (split oddly, as a network does), then waits for `more`. */
function streamingFetch(chunks: string[], more: Promise<void> = Promise.resolve()) {
  return vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
    const body = new ReadableStream<Uint8Array>({
      async start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        init?.signal?.addEventListener('abort', () => {
          controller.error(new DOMException('aborted', 'AbortError'));
        });
        await more;
        controller.close();
      },
    });
    return Promise.resolve(
      new Response(body, { status: 200, headers: { 'Content-Type': 'application/x-ndjson' } }),
    );
  });
}

describe('streamAi (AI-quality PR 2)', () => {
  it('hands each piece over as it comes, lines split anywhere, and returns the last line', async () => {
    globalThis.fetch = streamingFetch([
      '{"t":"Hel',
      'lo "}\n{"t":"there"}\n{"do',
      'ne":true,"call_id":"c1"}\n',
    ]);
    const pieces: string[] = [];
    const end = await streamAi(
      '/ai/x',
      {},
      {
        signal: new AbortController().signal,
        onPiece: (piece) => pieces.push(piece),
      },
    );
    expect(pieces).toEqual(['Hello ', 'there']);
    expect(end).toEqual({ done: true, call_id: 'c1' });
  });

  it('Stop ends it as stopped, keeping what came', async () => {
    let release: () => void = () => undefined;
    const waiting = new Promise<void>((resolve) => {
      release = resolve;
    });
    globalThis.fetch = streamingFetch(['{"t":"First "}\n'], waiting);
    const controller = new AbortController();
    const pieces: string[] = [];
    const ended = streamAi(
      '/ai/x',
      {},
      {
        signal: controller.signal,
        onPiece: (piece) => {
          pieces.push(piece);
          controller.abort(); // the person presses Stop after the first words
        },
      },
    );
    expect(await ended).toEqual({ error: 'ai_stopped' });
    expect(pieces).toEqual(['First ']);
    release();
  });

  it('a refusal before the first word is an ApiError with its problem', async () => {
    globalThis.fetch = vi.fn(() =>
      Promise.resolve(
        new Response(JSON.stringify({ code: 'permission_denied', message_key: 'errors.x' }), {
          status: 403,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    );
    const failed = streamAi(
      '/ai/x',
      {},
      { signal: new AbortController().signal, onPiece: () => undefined },
    );
    await expect(failed).rejects.toBeInstanceOf(ApiError);
    await expect(failed).rejects.toMatchObject({ status: 403 });
  });
});
