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
    new MutationObserver(() => {
      const text = document.body.innerText.trim();
      if (seen.length === 0 && text !== '') {
        seen.push({ dir: document.documentElement.dir, lang: document.documentElement.lang, text });
      }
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
  return first;
}

for (const [app, url] of [
  ['console', CONSOLE_URL],
  ['portal', PORTAL_URL],
] as const) {
  test(`${app}: an Arabic reader's first screen is Arabic and right to left, never English first`, async ({
    page,
  }) => {
    const first = await firstText(page, `${url}/`);
    expect(first?.dir).toBe('rtl');
    expect(first?.lang).toBe('ar');
    expect(first?.text).toMatch(/[؀-ۿ]/); // Arabic letters from the very first text
  });
}
