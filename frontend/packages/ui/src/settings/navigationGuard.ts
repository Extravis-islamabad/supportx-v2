import { createContext, useCallback, useContext, useEffect, useId, useRef } from 'react';

/**
 * Where open surfaces report unsaved input (QA P1-03, lane C's #868 review): the app registers
 * ONE guard against leaving the page (the console's router blocker and the browser's warning),
 * and every open drawer or dialog only reports in and out. Without a provider, nothing guards.
 */
export interface UnsavedRegistry {
  /** Surface `id` has (or no longer has) unsaved input. */
  report: (id: string, dirty: boolean) => void;
  /**
   * Surface `id` is (or no longer is) submitting its input: a move made meanwhile is the save's
   * own (a create that opens what it made) and is never asked about (lane C, #876/#852's e2e).
   */
  submitting: (id: string, on: boolean) => void;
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
  useEffect(() => {
    registry?.report(id, dirty);
    return () => {
      registry?.report(id, false);
    };
  }, [registry, id, dirty]);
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
