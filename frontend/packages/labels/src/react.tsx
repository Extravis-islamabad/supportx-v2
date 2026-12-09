import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { I18nextProvider } from 'react-i18next';

import { createI18n, isLocaleLoaded, loadLocale, type Locale } from './label';
import { LocaleStatusContext } from './localeStatus';

export interface LabelsProviderProps {
  locale: Locale;
  children: ReactNode;
}

/**
 * react-i18next provider with its own instance per mounted app (tests and HMR start clean).
 *
 * Arabic and Urdu load on demand (REQ-PRT-023: the first load carries one language). Until the
 * person's language is here the first time, nothing is rendered, so an Arabic or Urdu reader
 * never sees English flash (the shell has set `<html dir lang>` already). A later switch keeps the
 * current text until the new language is in. A language that cannot load (offline, a deploy
 * mid-session) shows English, never raw keys, and `retry` tries again (on the next navigation).
 */
export function LabelsProvider({ locale, children }: LabelsProviderProps) {
  const instance = useMemo(() => createI18n(locale), []); // eslint-disable-line react-hooks/exhaustive-deps -- one instance per app; the locale effect below switches it
  // Something has been shown: a later switch keeps it on screen until the new language is in.
  const [started, setStarted] = useState(() => isLocaleLoaded(locale));
  // The language that could not be loaded (English shows instead), until a retry succeeds.
  const [failed, setFailed] = useState<Locale | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [, setLoaded] = useState(0);

  const loaded = isLocaleLoaded(locale);
  const unavailable = !loaded && failed === locale ? locale : null;
  // The language to show now: the person's when it is here, English when it failed to load.
  const target: Locale | null = loaded ? locale : unavailable === null ? null : 'en';

  useEffect(() => {
    if (target !== null && instance.language !== target) void instance.changeLanguage(target);
  }, [instance, target]);

  useEffect(() => {
    if (isLocaleLoaded(locale)) return undefined;
    let current = true;
    void loadLocale(locale).then((ok) => {
      if (!current) return;
      setStarted(true);
      setFailed(ok ? null : locale);
      setLoaded((n) => n + 1); // re-render: `isLocaleLoaded` now answers yes
    });
    return () => {
      current = false;
    };
  }, [locale, attempt]);

  const retry = useCallback(() => {
    setAttempt((n) => n + 1);
  }, []);
  const status = useMemo(() => ({ unavailable, retry }), [unavailable, retry]);

  // The very first render waits for the person's language: no text at all, never English.
  if (!started && target === null) return null;
  return (
    <LocaleStatusContext.Provider value={status}>
      <I18nextProvider i18n={instance}>{children}</I18nextProvider>
    </LocaleStatusContext.Provider>
  );
}
