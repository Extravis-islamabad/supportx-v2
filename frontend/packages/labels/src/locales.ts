/**
 * Every language, registered at import: for an app that bundles them all (the mobile app, which
 * must work offline and has no first-load budget) and for test runners without dynamic import.
 * The web apps never import this: their Arabic and Urdu load on demand (REQ-PRT-023, #839).
 *
 *     import '@supportx/labels/locales';
 */
import { registerEnglish, registerLocale } from './label';
import { ar } from './resources/ar';
import { en } from './resources/en';
import { ur } from './resources/ur';

registerEnglish(en);
registerLocale('ar', ar);
registerLocale('ur', ur);
