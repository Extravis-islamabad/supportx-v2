// What the person did with an AI draft, measured when the reply is sent (REQ-AI-034 AC2).
//
// Insert and Replace put the draft in the editor; nothing is recorded then. When that reply is
// sent, the draft's words still in it say how much was changed: none changed is "accepted",
// some changed is "edited" with the share, and none of it kept (cleared, then something else
// written) is "discarded". Words the person added around the draft do not count: the share is
// of the draft. A draft never sent (the page left, the reply abandoned) records nothing, never
// "accepted" (lane A). Discard and closing the panel are recorded by WritingHelp itself.

import { useCallback, useRef } from 'react';

import { useAiOutcome } from '@supportx/api-client';

import { plainText } from './writingText';

// Long texts are compared on their first words only: the share stays meaningful and the
// comparison bounded (a draft is a reply, not a book).
const MAX_WORDS = 2000;

const words = (text: string) => text.split(/\s+/).filter(Boolean).slice(0, MAX_WORDS);

/** How much of `draft` (in %, 0 to 100) is not kept, in order, in `sent`. */
export function editShare(draft: string, sent: string): number {
  const before = words(draft);
  const after = words(sent);
  if (before.length === 0) return 0;
  // Longest common subsequence of words, one row at a time.
  let previous = new Array<number>(after.length + 1).fill(0);
  for (const word of before) {
    const row = new Array<number>(after.length + 1).fill(0);
    for (let j = 1; j <= after.length; j += 1) {
      row[j] =
        word === after[j - 1]
          ? (previous[j - 1] ?? 0) + 1
          : Math.max(previous[j] ?? 0, row[j - 1] ?? 0);
    }
    previous = row;
  }
  const kept = previous[after.length] ?? 0;
  return Math.round(100 * (1 - kept / before.length));
}

/** The draft used in the editor (its call and the model's own text), settled on send. */
export function useDraftOutcome() {
  const outcome = useAiOutcome();
  const pending = useRef<{ callId: string; text: string } | null>(null);
  const used = useCallback((callId: string, text: string) => {
    pending.current = { callId, text };
  }, []);
  const sent = useCallback(
    (html: string) => {
      const draft = pending.current;
      pending.current = null;
      if (draft === null) return;
      const share = editShare(draft.text, plainText(html));
      outcome.mutate(
        share === 0
          ? { callId: draft.callId, outcome: 'accepted' }
          : share === 100
            ? { callId: draft.callId, outcome: 'discarded' }
            : { callId: draft.callId, outcome: 'edited', editRatio: share },
      );
    },
    [outcome],
  );
  return { used, sent };
}
