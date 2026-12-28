/**
 * Every English label, registered at import (WP-066): for an app whose first load carries them
 * all (the console until its own first-load set, WP-066 S2b) and for every test runner.
 *
 *     import '@supportx/labels/full';
 */
import { registerEnglish } from './label';
import { en } from './resources/en';

registerEnglish(en);
