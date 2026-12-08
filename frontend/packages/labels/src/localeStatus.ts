import { createContext, useContext } from 'react';

import type { Locale } from './label';

/** Whether the person's language could not be loaded (English is shown), and a way to retry. */
export interface LocaleStatus {
  /** The language asked for but not loaded: the UI shows English until a retry succeeds. */
  unavailable: Locale | null;
  retry: () => void;
}

// Outside a LabelsProvider (a bare test render) nothing is loading, so there is nothing to retry.
export const LocaleStatusContext = createContext<LocaleStatus>({
  unavailable: null,
  retry: () => undefined,
});

/** The labels' loading state, for the notice that says a language is showing in English. */
export function useLocaleStatus(): LocaleStatus {
  return useContext(LocaleStatusContext);
}
