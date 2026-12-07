// AI-quality PR 2 (Haider, 2026-12-03): summaries and drafts appear as the model writes them,
// with a Stop. The server answers one JSON object a line (NDJSON); this reads them as they come.
// Same origin through the BFF, the session cookie and the same headers as the typed client (CSRF,
// client, request ID): never a token in JS. A refusal before the first word is the usual problem
// document (an ApiError, as from `call`); Stop aborts the fetch and the server stops the model.
import { useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef, useState } from 'react';

import type { AiSummary, SummaryRecordType, WritingAnswer, WritingRequest } from './ai';
import {
  API_BASE,
  CLIENT_HEADER,
  CSRF_HEADER,
  REQUEST_ID_HEADER,
  currentClientApp,
  currentCsrfToken,
} from './client';
import { ApiError, asProblem } from './errors';
import { queryKeys } from './keys';

/** The last line of a stream: done (with what it made), or an error code. */
export interface AiStreamEnd {
  done?: boolean;
  call_id?: string;
  model?: string;
  /** REQ-AI-013: the model runs outside the installation (true) or in it (false). */
  external?: boolean;
  summary?: AiSummary;
  error?: string;
  /** REQ-AI-022: false when the harmful-output check could not say ("not checked"). */
  checked?: boolean;
  /** REQ-AI-017: true when only the newest part of a long record was read. */
  truncated?: boolean;
}

/** The finished answer failed the harmful-output checks (REQ-AI-022): nothing of it stays. */
export const UNSAFE = 'ai_output_unsafe';

type Line = AiStreamEnd & { t?: string };

/** POST `path` and read its NDJSON stream: `onPiece` for each piece, the last line returned. */
export async function streamAi(
  path: string,
  body: unknown,
  { signal, onPiece }: { signal: AbortSignal; onPiece: (text: string) => void },
): Promise<AiStreamEnd> {
  const headers: Record<string, string> = {
    Accept: 'application/x-ndjson',
    [REQUEST_ID_HEADER]: crypto.randomUUID(),
  };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const app = currentClientApp();
  if (app !== null) headers[CLIENT_HEADER] = app;
  const csrf = currentCsrfToken();
  if (csrf !== null) headers[CSRF_HEADER] = csrf;
  let response: Response;
  try {
    response = await fetch(new URL(`${API_BASE}${path}`, window.location.origin), {
      method: 'POST',
      credentials: 'same-origin',
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch {
    if (signal.aborted) return { error: 'ai_stopped' };
    throw new ApiError(0, null, null, 'network');
  }
  if (!response.ok || response.body === null) {
    const problem: unknown = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      asProblem(problem),
      response.headers.get(REQUEST_ID_HEADER),
    );
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  let end: AiStreamEnd = {};
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let cut = buffer.indexOf('\n');
      while (cut !== -1) {
        const raw = buffer.slice(0, cut).trim();
        buffer = buffer.slice(cut + 1);
        cut = buffer.indexOf('\n');
        if (!raw) continue;
        const line = JSON.parse(raw) as Line;
        if (typeof line.t === 'string') onPiece(line.t);
        else end = line;
      }
    }
  } catch {
    if (signal.aborted) return { error: 'ai_stopped' };
    throw new ApiError(0, null, null, 'network');
  }
  return end;
}

/** What a streamed answer looks like on screen while it comes and once it is done. */
export interface StreamedAnswer {
  /** The text so far (complete once `running` is false and there is no error). */
  text: string;
  running: boolean;
  /** No word yet: show progress until the first one. */
  waiting: boolean;
  /** A refusal (ApiError) or a code the stream ended with (ai_unavailable, ai_stopped). */
  error: ApiError | string | null;
  stop: () => void;
}

function useStreamed() {
  const controller = useRef<AbortController | null>(null);
  const whole = useRef(''); // the text so far, for the caller once the stream is done
  const [text, setText] = useState('');
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<ApiError | string | null>(null);
  const stop = useCallback(() => {
    controller.current?.abort();
  }, []);
  useEffect(() => stop, [stop]); // leaving the page stops the model too
  const run = useCallback(
    async (path: string, body: unknown): Promise<AiStreamEnd | { failure: ApiError | string }> => {
      controller.current?.abort();
      const own = new AbortController();
      controller.current = own;
      whole.current = '';
      setText('');
      setError(null);
      setRunning(true);
      try {
        const end = await streamAi(path, body, {
          signal: own.signal,
          onPiece: (piece) => {
            whole.current += piece;
            setText(whole.current);
          },
        });
        if (end.error) {
          setError(end.error);
          if (end.error === UNSAFE) {
            whole.current = '';
            setText(''); // an answer refused as unsafe is never left on screen
          }
        }
        return end;
      } catch (cause) {
        const failure = cause instanceof ApiError ? cause : 'ai_unavailable';
        setError(failure);
        return { failure };
      } finally {
        if (controller.current === own) {
          controller.current = null;
          setRunning(false);
        }
      }
    },
    [],
  );
  const answer: StreamedAnswer = { text, running, waiting: running && text === '', error, stop };
  return { answer, run, whole };
}

/** Summarise now, word by word; the stored summary replaces the card's once complete. */
export function useStreamedSummary(recordType: SummaryRecordType, id: string) {
  const queryClient = useQueryClient();
  const { answer, run } = useStreamed();
  /** Resolves with what went wrong (a refusal, or a code such as ai_stopped), else null. */
  const start = useCallback(async (): Promise<ApiError | string | null> => {
    const end = await run(`/ai/summaries/${recordType}/${id}/refresh/stream`, undefined);
    if ('failure' in end) return end.failure;
    if (end.summary) queryClient.setQueryData(queryKeys.ai.summary(recordType, id), end.summary);
    return end.error ?? null;
  }, [run, queryClient, recordType, id]);
  return { ...answer, start };
}

/** Writing help, word by word; resolves with the whole answer once complete (null otherwise). */
export function useStreamedWriting(recordType: SummaryRecordType, id: string) {
  const { answer, run, whole } = useStreamed();
  const start = useCallback(
    async (body: WritingRequest): Promise<WritingAnswer | null> => {
      const end = await run(`/ai/writing/${recordType}/${id}/stream`, body);
      if ('failure' in end || !end.done || !end.call_id) return null;
      return {
        text: whole.current,
        model: end.model ?? '',
        external: end.external ?? null, // never guessed (REQ-AI-013, lane B on #814)
        call_id: end.call_id,
        checked: end.checked ?? true,
        truncated: end.truncated ?? false,
      };
    },
    [run, whole, recordType, id],
  );
  return { ...answer, start };
}
