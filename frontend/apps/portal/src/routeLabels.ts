import { isLocale, loadNamespaces, type Locale, type Namespace } from '@supportx/labels';

/** A label chunk that could not be fetched: the route shows its error screen with Reload. */
export class LabelsUnavailable extends Error {
  constructor(names: readonly Namespace[]) {
    super(`labels could not be loaded: ${JSON.stringify(names)}`); // for the console only
    this.name = 'LabelsUnavailable';
  }
}

/** The language the page is shown in (set before the first render by presetDocumentLocale). */
function pageLocale(): Locale {
  const lang = document.documentElement.lang;
  return isLocale(lang) ? lang : 'en';
}

/**
 * A route's lazy load with the labels its screen uses beyond the first-load set (WP-066 S2a): the
 * namespaces come in parallel with the code, in English (the fallback) and in the page's language,
 * so the screen never renders a key turned into words. A chunk that fails throws, and the route
 * shows its error screen (RouteError) with Reload; the failure is never cached, so Reload tries
 * again.
 */
export function withLabels<T>(
  names: readonly Namespace[],
  load: () => Promise<T>,
): () => Promise<T> {
  return async () => {
    const locale = pageLocale();
    const locales: Locale[] = locale === 'en' ? ['en'] : ['en', locale];
    const [route, loaded] = await Promise.all([
      load(),
      Promise.all(locales.map((one) => loadNamespaces(names, one))),
    ]);
    if (!loaded.every(Boolean)) throw new LabelsUnavailable(names);
    return route;
  };
}
