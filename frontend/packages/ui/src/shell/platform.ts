/**
 * Whether the browser runs on an Apple device, where the shortcut key is Command, not Ctrl
 * (QA 12-12: the search box said "Ctrl K" on a Mac). Only for the words shown: the palette's own
 * handler takes Ctrl or Command everywhere.
 */
export function isApplePlatform(): boolean {
  if (typeof navigator === 'undefined') return false;
  const data = (navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData;
  // User-Agent Client Hints where offered (Chromium), else the user agent string.
  const platform = data?.platform ?? navigator.userAgent;
  return /mac|iphone|ipad|ipod/i.test(platform);
}
