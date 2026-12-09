import { createContext } from 'react';

/**
 * The app's guard against leaving the page with unsaved input (the console provides
 * `useUnsavedGuard`, built on its router; elsewhere it does nothing). A hook: called once per open
 * drawer or dialog, with whether it has unsaved input.
 */
export const NavigationGuardContext = createContext<(dirty: boolean) => void>(() => undefined);
