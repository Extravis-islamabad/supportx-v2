import i18next, { type i18n as I18n } from 'i18next';

import { humanize } from './humanize';
import rtlRanges from './rtl-ranges.json';
import type { LabelKey } from './resources/en';
import { NAMESPACE_LOADERS, type Namespace } from './namespaces';

export const LOCALES = ['en', 'ar', 'ur'] as const;
export type Locale = (typeof LOCALES)[number];

/** Values interpolated into a label, e.g. `{{days}}` (i18next syntax; `count` picks plurals). */
export type LabelParams = Record<string, string | number | boolean | null | undefined>;

/** A label key, or any system code that should have one (falls back to humanize()). */
export type LabelInput = LabelKey | (string & {});

const RTL_LOCALES: ReadonlySet<Locale> = new Set(['ar', 'ur']);
const reportedMissing = new Set<string>();

export function isRtlLocale(locale: Locale): boolean {
  return RTL_LOCALES.has(locale);
}

export function isLocale(value: string): value is Locale {
  return (LOCALES as readonly string[]).includes(value);
}

/** Last resort for a key no locale has: readable text plus a one-time warning (§9.5). */
function missing(key: string): string {
  if (!reportedMissing.has(key)) {
    reportedMissing.add(key);
    console.warn(`[labels] missing label for "${key}"`);
  }
  return humanize(key);
}

/**
 * A fresh i18next instance with every locale loaded (resources are bundled, so it initialises
 * synchronously). Keys are flat ('errors.not_found'): dots are part of the key, not a path.
 * Lookup order: requested locale, English, then humanize() with a missing-label warning.
 * Plurals follow CLDR rules per locale (Arabic has six forms: `_zero`, `_one`, `_two`, `_few`,
 * `_many`, `_other`).
 */
/** Unicode first-strong isolate and pop directional isolate. */
export const FSI = '\u2068';
export const PDI = '\u2069';

export function createI18n(locale: Locale = 'en'): I18n {
  const instance = i18next.createInstance();
  void instance.init({
    // English is bundled (the reference, and the fallback while another language loads); Arabic
    // and Urdu arrive on demand (`loadLocale`) so the first load carries one language only
    // (REQ-PRT-023). A language already loaded is added at once, so a new instance is ready.
    resources: {
      en: { translation: english },
      ...Object.fromEntries(
        [...ready].map(([code, dictionary]) => [code, { translation: dictionary }]),
      ),
    },
    lng: locale,
    fallbackLng: 'en',
    supportedLngs: [...LOCALES],
    keySeparator: false,
    nsSeparator: false,
    // React escapes output itself; double escaping would show "&amp;" to users.
    interpolation: { escapeValue: false },
    initAsync: false,
    returnNull: false,
    parseMissingKeyHandler: missing,
  });
  // Namespaces loaded before this instance was made (WP-066): it gets them at once.
  for (const [code, loaded] of namespaceDictionaries) {
    for (const dictionary of loaded.values()) {
      instance.addResourceBundle(code, 'translation', dictionary, true, true);
    }
  }
  instances.add(new WeakRef(instance));
  return instance;
}

type Dictionary = object; // a flat key → text map (its exact type is the per-language module's)

// WP-066: English is no longer built in. An app registers what its first load carries: the
// console and every test runner all of it (`@supportx/labels/full`), the portal its shell's
// namespaces (`@supportx/labels/first/portal`); the rest arrive with the screens that use them.
let english: Dictionary = {};
// True once an app started from a first-load set: a language switch then loads the namespaces in
// use in that language, never a whole language file (REQ-PRT-023).
let namespaced = false;

/** Add English labels to every instance, made before or after (merged, never replaced). */
export function registerEnglish(dictionary: Dictionary): void {
  english = { ...english, ...dictionary };
  for (const ref of instances) {
    const instance = ref.deref();
    if (instance === undefined) instances.delete(ref);
    else instance.addResourceBundle('en', 'translation', dictionary, true, true);
  }
}

// Each language's dictionary, once loaded; every instance made since gets it at once.
const ready = new Map<Locale, Dictionary>();
// Weakly held: an app's instance goes with its provider (unmount, hot reload), never kept here.
const instances = new Set<WeakRef<I18n>>();
const pending = new Map<Locale, Promise<boolean>>();

const LOADERS: Record<Exclude<Locale, 'en'>, () => Promise<Dictionary>> = {
  ar: () => import('./resources/ar').then((m) => m.ar),
  ur: () => import('./resources/ur').then((m) => m.ur),
};

/**
 * Register a language's labels now, without loading anything (the mobile app bundles every
 * language: `@supportx/labels/locales`). Every instance, made before or after, gets them.
 */
export function registerLocale(locale: Exclude<Locale, 'en'>, dictionary: Dictionary): void {
  ready.set(locale, dictionary);
  for (const ref of instances) {
    const instance = ref.deref();
    if (instance === undefined) instances.delete(ref);
    else instance.addResourceBundle(locale, 'translation', dictionary, true, true);
  }
}

/** Whether `locale`'s labels are here (English always is). */
export function isLocaleLoaded(locale: Locale): boolean {
  if (locale === 'en' || ready.has(locale)) return true;
  return namespaced && [...wanted].every((name) => isNamespaceLoaded(name, locale));
}

/**
 * Load `locale`'s labels into every instance (the shared one and each app's). True once they are
 * here; false when the chunk could not be fetched (offline, a deploy mid-session): the caller
 * keeps English and may try again later, as a failure is never cached.
 */
export function loadLocale(locale: Locale): Promise<boolean> {
  if (locale === 'en' || ready.has(locale)) return Promise.resolve(true);
  // Started from a first-load set: only the namespaces in use, in that language (WP-066).
  if (namespaced) return loadWantedIn(locale);
  const running = pending.get(locale);
  if (running !== undefined) return running;
  const attempt = LOADERS[locale]()
    .then((dictionary) => {
      registerLocale(locale, dictionary);
      return true;
    })
    .catch(() => false)
    .finally(() => pending.delete(locale));
  pending.set(locale, attempt);
  return attempt;
}

// --- WP-066: label namespaces, loaded with the screens that use them ----------------------------

// Each language's loaded namespaces; every instance, made before or after, gets each one.
const namespaceDictionaries = new Map<Locale, Map<Namespace, Dictionary>>();
const pendingNamespaces = new Map<string, Promise<boolean>>();
// Namespaces asked for in any language: a language switch loads these in the new language.
const wanted = new Set<Namespace>();
let namespaceLoaders = NAMESPACE_LOADERS;

function loadNamespace(namespace: Namespace, locale: Locale): Promise<boolean> {
  if (namespaceDictionaries.get(locale)?.has(namespace) === true) return Promise.resolve(true);
  const key = `${locale}:${namespace}`;
  const running = pendingNamespaces.get(key);
  if (running !== undefined) return running;
  const attempt = namespaceLoaders[namespace][locale]()
    .then((dictionary) => {
      const loaded = namespaceDictionaries.get(locale) ?? new Map<Namespace, Dictionary>();
      loaded.set(namespace, dictionary);
      namespaceDictionaries.set(locale, loaded);
      for (const ref of instances) {
        const instance = ref.deref();
        if (instance === undefined) instances.delete(ref);
        else instance.addResourceBundle(locale, 'translation', dictionary, true, true);
      }
      return true;
    })
    .catch(() => false) // never cached: the next call tries again (offline, a deploy mid-session)
    .finally(() => pendingNamespaces.delete(key));
  pendingNamespaces.set(key, attempt);
  return attempt;
}

/**
 * Load these namespaces' labels in `locale` into every instance. True once all are here; false
 * when a chunk could not be fetched (the caller shows its error screen with a retry; a failure
 * is never cached). Each namespace is remembered, so `loadWantedIn` brings it in a new language.
 */
export function loadNamespaces(names: readonly Namespace[], locale: Locale): Promise<boolean> {
  for (const name of names) wanted.add(name);
  return Promise.all(names.map((name) => loadNamespace(name, locale))).then((done) =>
    done.every(Boolean),
  );
}

/**
 * Start from a first-load set (WP-066): these namespaces' English is here at once (bundled by the
 * app's entry), they count as loaded and wanted, and from now on a language switch loads only the
 * namespaces in use. Other namespaces arrive with their screens (`loadNamespaces`).
 */
export function startFromFirstLoad(first: Partial<Record<Namespace, Dictionary>>): void {
  namespaced = true;
  const loaded = namespaceDictionaries.get('en') ?? new Map<Namespace, Dictionary>();
  for (const [name, dictionary] of Object.entries(first) as [Namespace, Dictionary][]) {
    loaded.set(name, dictionary);
    wanted.add(name);
    registerEnglish(dictionary);
  }
  namespaceDictionaries.set('en', loaded);
}

/** Whether a namespace's labels are here in `locale`. */
export function isNamespaceLoaded(namespace: Namespace, locale: Locale): boolean {
  return namespaceDictionaries.get(locale)?.has(namespace) === true;
}

/** A language switch: every namespace asked for so far, in `locale` (English stays meanwhile). */
export function loadWantedIn(locale: Locale): Promise<boolean> {
  return loadNamespaces([...wanted], locale);
}

/** Tests only: replace the chunk loaders (a failing fetch), or put the real ones back. */
export function setNamespaceLoadersForTests(loaders?: typeof NAMESPACE_LOADERS): void {
  namespaceLoaders = loaders ?? NAMESPACE_LOADERS;
}

/**
 * Tests only: forget every English label, so a test can start from an app's first-load set alone
 * (WP-066: proving a screen renders no raw key with only what its app loads).
 */
export function forgetEnglishForTests(): void {
  english = {};
  for (const ref of instances) ref.deref()?.removeResourceBundle('en', 'translation');
  reportedMissing.clear();
}

/** Tests only: forget the loaded and wanted namespaces, and leave first-load mode. */
export function forgetNamespacesForTests(): void {
  namespaceDictionaries.clear();
  pendingNamespaces.clear();
  wanted.clear();
  namespaced = false;
}

/** Tests only: forget the loaded languages, so loading and its failure can be exercised. */
export function forgetLocalesForTests(): void {
  for (const locale of [...ready.keys()]) {
    for (const ref of instances) ref.deref()?.removeResourceBundle(locale, 'translation');
  }
  ready.clear();
  pending.clear();
}

/** Every language at once (tests, and screens that write a text in each language). */
export async function loadAllLocales(): Promise<boolean> {
  const results = await Promise.all(LOCALES.map((locale) => loadLocale(locale)));
  return results.every(Boolean);
}

/** Shared instance for code outside React (and the default for the React provider). */
export const i18n = createI18n();

/**
 * Display text for a label key or system code in `locale`, with optional interpolation params.
 * React components use `useLabel()` from @supportx/ui instead, which follows the user's locale.
 */
export function label(key: LabelInput, locale: Locale = 'en', params?: LabelParams): string {
  const t = i18n.getFixedT(locale);
  return t(key, isolatedFor(t(key, probeParams(params)), params, locale));
}

/**
 * What the template probe (the unfilled text `isolatedFor` reads) is asked with: the count alone,
 * so a plural-only key (`x_one`/`x_other`, no plain `x`) finds its form instead of reporting a
 * missing label. Nothing else: the probe must stay unfilled.
 */
export function probeParams(params: LabelParams | undefined): LabelParams | undefined {
  return params !== undefined && 'count' in params ? { count: params.count } : undefined;
}

const WHOLE_PLACEHOLDER = /^\s*\{\{\s*\w+\s*\}\}\s*$/;

/**
 * `params` isolated for the label whose unfilled text is `template`: a label that is only one
 * placeholder ("{{message}}") is the value itself, with nothing around it to keep apart from.
 */
export function isolatedFor(
  template: string,
  params: LabelParams | undefined,
  locale: Locale,
): LabelParams | undefined {
  return WHOLE_PLACEHOLDER.test(template) ? params : isolateParams(params, locale);
}

// Directional isolates U+2066..U+2069; a value starting with one is already isolated.
const ISOLATES = /[\u2066-\u2069]/g;
const OPENERS = /^[\u2066\u2067\u2068]/;
// Display IDs and thread tokens ("INC-12", "[INC-12]") stay as typed: they are matched and pasted.
const TOKEN = /^\[?[A-Z]{2,10}-\d{1,12}\]?$/;
// i18next's own options are not values to show.
const OPTIONS = new Set([
  'count',
  'context',
  'defaultValue',
  'ordinal',
  'ns',
  'lng',
  'returnObjects',
]);

/** Text without directional isolates: a pasted "INC-12" or name with marks still matches. */
export function stripIsolates(text: string): string {
  return text.replace(ISOLATES, '');
}

// Right-to-left letters: code points with bidi class R or AL (generated from Python's Unicode data
// by `make labels-json`; the server tests the same class directly).
const RTL_LETTERS = new RegExp(
  `[${(rtlRanges.ranges as [number, number][])
    .map(([first, last]) => `\\u{${first.toString(16)}}-\\u{${last.toString(16)}}`)
    .join('')}]`,
  'u',
);

/**
 * A filled value as shown: isolated (FSI…PDI) when its direction can differ from the sentence's,
 * i.e. the sentence is right-to-left (ar, ur) or the value has right-to-left letters. Numbers,
 * display IDs and values already isolated are left as they are. The server's rule
 * (app/shared/labels `isolate`); isolation-cases.json holds both to the same results.
 */
export function isolateValue<T>(value: T, locale: Locale): T | string {
  if (typeof value !== 'string' || value === '' || OPENERS.test(value) || TOKEN.test(value)) {
    return value;
  }
  return isRtlLocale(locale) || RTL_LETTERS.test(value) ? `${FSI}${value}${PDI}` : value;
}

/** The values of `params` isolated by the rule above (i18next's options left alone). */
export function isolateParams(
  params: LabelParams | undefined,
  locale: Locale,
): LabelParams | undefined {
  if (params === undefined) return params;
  const out: LabelParams = {};
  for (const [name, value] of Object.entries(params)) {
    out[name] = OPTIONS.has(name) ? value : isolateValue(value, locale);
  }
  return out;
}

/**
 * Whether `key` has a text (English counts: every language falls back to it). For optional
 * text such as a ready-made dashboard's description, so a screen shows nothing rather than a
 * key turned into words ("Description"; QA 2026-11-12 F-04).
 */
export function hasLabel(key: string): boolean {
  return i18n.exists(key, { lng: 'en' });
}
