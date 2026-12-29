import { createContext, useCallback, useContext, useEffect, useId, useRef, useState } from 'react';

import type { LabelKey } from '@supportx/labels';

/**
 * Where open surfaces report unsaved input (QA P1-03, lane C's #868 review): the app registers
 * ONE guard against leaving the page (the console's router blocker and the browser's warning),
 * and every open drawer or dialog only reports in and out. Without a provider, nothing guards.
 */
export interface UnsavedRegistry {
  /**
   * Surface `id` has (or no longer has) unsaved input. A page that guards itself passes its
   * `rule` (its own question, its own moves let through): the provider still holds the ONE
   * router blocker (QA-BID-010).
   */
  report: (id: string, dirty: boolean, rule?: LeaveRule) => void;
  /**
   * Surface `id` is (or no longer is) submitting its input: a move made meanwhile is the save's
   * own (a create that opens what it made) and is never asked about (lane C, #876/#852's e2e).
   */
  submitting: (id: string, on: boolean) => void;
}

/** The question a blocked move asks: label keys. */
export interface LeaveWording {
  title: LabelKey;
  body: LabelKey;
  ok: LabelKey;
  cancel: LabelKey;
}

/**
 * How a page with unsaved changes is left (QA-BID-010). React Router asks only the LAST
 * registered blocker ("A router only supports one blocker at a time"), so a page's own blocker
 * and the console's could not both work: which one was asked depended on mount order, and a
 * changed report or settings page could be left without a word. A page reports in with its rule.
 */
export interface LeaveRule {
  /** Read as a move starts: true lets it through (the page's own move after a save). */
  allow?: () => boolean;
  /** The page's own question; "Discard your changes?" when absent. */
  wording?: LeaveWording;
}

export const NavigationGuardContext = createContext<UnsavedRegistry | null>(null);

/** How long a submit that never starts saving (a refused form) holds the guard open. */
const NO_SAVE_MS = 1_500;

/**
 * Report this surface's unsaved input while it is mounted; cleared when it goes. `submitted` is
 * what the surface's primary calls as it submits, `edited` what new input calls: until the save ends (`saving` back to false with the
 * surface still open, i.e. it failed), more input, or a refused form, moving on is not asked.
 */
export function useReportUnsaved(
  dirty: boolean,
  saving = false,
  rule?: LeaveRule,
): { submitted: () => void; edited: () => void } {
  const registry = useContext(NavigationGuardContext);
  const id = useId();
  const pending = useRef(false);
  const started = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const release = useCallback(() => {
    if (timer.current !== undefined) clearTimeout(timer.current);
    timer.current = undefined;
    if (!pending.current) return;
    pending.current = false;
    started.current = false;
    registry?.submitting(id, false);
  }, [registry, id]);
  // The rule as of the latest render, read through one stable object: `allow` is asked as a move
  // starts, never one render late.
  const latest = useRef(rule);
  useEffect(() => {
    latest.current = rule;
  });
  const [stable] = useState<LeaveRule>(() => ({
    allow: () => latest.current?.allow?.() ?? false,
    get wording() {
      return latest.current?.wording;
    },
  }));
  useEffect(() => {
    registry?.report(id, dirty, stable);
    return () => {
      registry?.report(id, false);
    };
  }, [registry, id, dirty, stable]);
  useEffect(() => {
    if (!pending.current) return;
    if (saving) {
      started.current = true;
      if (timer.current !== undefined) clearTimeout(timer.current);
      timer.current = undefined;
    } else if (started.current) {
      release(); // the save ended and the surface is still here: it did not go through
    }
  }, [saving, release]);
  useEffect(
    () => () => {
      release();
    },
    [release],
  );
  const submitted = useCallback(() => {
    pending.current = true;
    started.current = false;
    registry?.submitting(id, true);
    if (timer.current !== undefined) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      if (!started.current) release();
    }, NO_SAVE_MS);
  }, [registry, id, release]);
  return { submitted, edited: release };
}
