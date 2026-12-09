import { expect, test, type Page } from '@playwright/test';

import { CONSOLE_URL, PORTAL_URL } from '../stack';

interface Seen {
  dir: string;
  lang: string;
  text: string;
  splash: boolean;
}

/**
 * Arabic and Urdu labels load on demand (REQ-PRT-023, lane C). An Arabic reader must never see an
 * English or left-to-right first screen while they load (the coordinator's condition 1): `<html
 * dir lang>` is set from the stored language before the body is parsed (theme-boot.js) and no
 * app text shows until the Arabic labels are in.
 *
 * The page reports to the test (a binding, so a redirect cannot lose it), from the app's own
 * origin only: the moment the loading splash appears, and the first visible text the app itself
 * renders. Visible text means text nodes outside `<style>`/`<script>` (the UI injects its CSS)
 * and outside the splash, whose "SupportX" is the brand in every language.
 */
async function firstScreens(page: Page, url: string): Promise<Seen[]> {
  const seen: Seen[] = [];
  await page.exposeBinding('__reportFirst', (_source, entry: Seen) => {
    seen.push(entry);
  });
  await page.addInitScript((origin: string) => {
    if (window.location.origin !== origin) return;
    window.localStorage.setItem('supportx.locale', 'ar');
    const report = (window as unknown as { __reportFirst: (entry: Seen) => void }).__reportFirst;
    let splash = false;
    let text = false;
    const visibleText = (root: Element): string => {
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
        acceptNode: (node) =>
          node.parentElement?.closest('style, script, #sx-splash') == null &&
          (node.textContent ?? '').trim() !== ''
            ? NodeFilter.FILTER_ACCEPT
            : NodeFilter.FILTER_REJECT,
      });
      const parts: string[] = [];
      for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
        parts.push((node.textContent ?? '').trim());
      }
      return parts.join(' ');
    };
    new MutationObserver(() => {
      const html = document.documentElement;
      if (!splash && document.getElementById('sx-splash') !== null) {
        splash = true;
        report({ dir: html.dir, lang: html.lang, text: '', splash: true });
      }
      const app = document.getElementById('root');
      const found = app === null ? '' : visibleText(app);
      if (!text && found !== '') {
        text = true;
        report({ dir: html.dir, lang: html.lang, text: found, splash: false });
      }
    }).observe(document, { childList: true, subtree: true, characterData: true });
  }, new URL(url).origin);
  await page.goto(url);
  await expect.poll(() => seen.filter((s) => !s.splash).length).toBeGreaterThan(0);
  return seen;
}

for (const [app, url] of [
  ['console', CONSOLE_URL],
  ['portal', PORTAL_URL],
] as const) {
  test(`${app}: an Arabic reader's first screen is Arabic and right to left, never English first @smoke`, async ({
    page,
  }) => {
    const seen = await firstScreens(page, `${url}/`);
    const splash = seen.find((s) => s.splash);
    const first = seen.find((s) => !s.splash);
    // Even the loading splash is right to left (theme-boot.js, before the body is parsed).
    if (splash !== undefined) expect([splash.dir, splash.lang]).toEqual(['rtl', 'ar']);
    expect([first?.dir, first?.lang]).toEqual(['rtl', 'ar']);
    expect(first?.text).toMatch(/[؀-ۿ]/); // Arabic letters from the very first app text
  });
}
