import { createContext, useContext, useEffect, useId } from 'react';

/**
 * Where open surfaces report unsaved input (QA P1-03, lane C's #868 review): the app registers
 * ONE guard against leaving the page (the console's router blocker and the browser's warning),
 * and every open drawer or dialog only reports in and out. Without a provider, nothing guards.
 */
export interface UnsavedRegistry {
  /** Surface `id` has (or no longer has) unsaved input. */
  report: (id: string, dirty: boolean) => void;
}

export const NavigationGuardContext = createContext<UnsavedRegistry | null>(null);

/** Report this surface's unsaved input while it is mounted; cleared when it goes. */
export function useReportUnsaved(dirty: boolean): void {
  const registry = useContext(NavigationGuardContext);
  const id = useId();
  useEffect(() => {
    registry?.report(id, dirty);
    return () => {
      registry?.report(id, false);
    };
  }, [registry, id, dirty]);
}
