import { expect, test, type Page } from '@playwright/test';

import { CONSOLE_URL, PORTAL_URL } from '../stack';

/**
 * Arabic and Urdu labels load on demand (REQ-PRT-023, lane C). An Arabic reader must never see an
 * English or left-to-right first screen while they load (the coordinator's condition 1): `<html
 * dir lang>` is set from the stored language before anything renders, and no text shows until
 * the Arabic labels are in. Recorded from the very first text the page ever shows.
 */
async function firstText(page: Page, url: string) {
  await page.addInitScript(() => {
    window.localStorage.setItem('supportx.locale', 'ar');
    const seen: { dir: string; lang: string; text: string }[] = [];
    (window as unknown as { __firstText: typeof seen }).__firstText = seen;
    // The loading splash's brand word ("SupportX", Latin in every language) is not UI text: the
    // first text recorded is the app's own. <html dir lang> is checked from the splash on too.
    const splashDirs: { dir: string; lang: string }[] = [];
    (window as unknown as { __splash: typeof splashDirs }).__splash = splashDirs;
    new MutationObserver(() => {
      const root = document.documentElement;
      if (document.getElementById('sx-splash') !== null && splashDirs.length === 0) {
        splashDirs.push({ dir: root.dir, lang: root.lang });
      }
      const app = document.getElementById('root');
      const clone = app?.cloneNode(true) as HTMLElement | undefined;
      clone?.querySelector('#sx-splash')?.remove();
      const text = clone?.textContent.trim() ?? '';
      if (seen.length === 0 && text !== '') seen.push({ dir: root.dir, lang: root.lang, text });
    }).observe(document, { childList: true, subtree: true, characterData: true });
  });
  await page.goto(url);
  await expect
    .poll(() =>
      page.evaluate(() => (window as unknown as { __firstText: unknown[] }).__firstText.length),
    )
    .toBeGreaterThan(0);
  const [first] = await page.evaluate(
    () =>
      (window as unknown as { __firstText: { dir: string; lang: string; text: string }[] })
        .__firstText,
  );
  const [splash] = await page.evaluate(
    () => (window as unknown as { __splash: { dir: string; lang: string }[] }).__splash,
  );
  return { first, splash };
}

for (const [app, url] of [
  ['console', CONSOLE_URL],
  ['portal', PORTAL_URL],
] as const) {
  test(`${app}: an Arabic reader's first screen is Arabic and right to left, never English first @smoke`, async ({
    page,
  }) => {
    const { first, splash } = await firstText(page, `${url}/`);
    // Even the loading splash is right to left (theme-boot.js, before the body is parsed).
    expect(splash).toEqual({ dir: 'rtl', lang: 'ar' });
    expect(first?.dir).toBe('rtl');
    expect(first?.lang).toBe('ar');
    expect(first?.text).toMatch(/[؀-ۿ]/); // Arabic letters from the very first text
  });
}
