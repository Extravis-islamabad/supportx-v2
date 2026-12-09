import { describe, expect, it } from 'vitest';

import { createI18n, forgetLocalesForTests, isLocaleLoaded } from './label';

describe('@supportx/labels/locales (the mobile app, #839)', () => {
  it('registers Arabic and Urdu at import, with no loading at all', async () => {
    forgetLocalesForTests(); // the setup preloaded them: start from English only
    expect(isLocaleLoaded('ar')).toBe(false);
    await import('./locales'); // what `import '@supportx/labels/locales'` runs
    expect(isLocaleLoaded('ar')).toBe(true);
    expect(isLocaleLoaded('ur')).toBe(true);
    // An instance made now has them at once: no loadLocale, no dynamic import, offline.
    expect(createI18n('ar').t('actions.save')).toBe('حفظ');
    expect(createI18n('ur').t('actions.save')).not.toBe('Save');
  });
});
