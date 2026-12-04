import { setPreviewId } from '@supportx/api-client';

/**
 * This tab's portal preview (PRT-032, D-143): kept per tab in sessionStorage (never
 * localStorage), so another tab of the same admin is never a preview.
 *
 * The console's one-time handoff arrives in the address's fragment. `takeHandoff` runs first in
 * main.tsx, before the app (and anything that could report the address) starts: it keeps the
 * handoff in memory and removes it from the address at once (lane C).
 */
export interface PreviewState {
  id: string;
  endsAt: string;
  /** Server time minus browser time when claimed, so the countdown ignores a skewed clock. */
  offsetMs: number;
  person: { id: string; display_name: string };
}

const KEY = 'supportx.preview';
const ENDED_KEY = 'supportx.preview.ended';
let handoff: string | null = null;

export function isPreviewPath(pathname: string): boolean {
  return pathname.replace(/\/$/, '').endsWith('/preview');
}

export function isPreviewEndedPath(pathname: string): boolean {
  return pathname.replace(/\/$/, '').endsWith('/preview/ended');
}

/** Keep the fragment's handoff in memory and drop it from the address (before anything else). */
export function takeHandoff(): void {
  if (!isPreviewPath(window.location.pathname) || window.location.hash.length < 2) return;
  try {
    handoff = decodeURIComponent(window.location.hash.slice(1));
  } catch {
    handoff = null; // a malformed fragment (lane C): no handoff, never a blank page
  }
  window.history.replaceState(null, '', window.location.pathname + window.location.search);
}

/** Whether a handoff was taken from the address (without using it up). */
export function hasHandoff(): boolean {
  return handoff !== null;
}

/** The handoff taken from the address, once (a second read gets null). */
export function consumeHandoff(): string | null {
  const taken = handoff;
  handoff = null;
  return taken;
}

function read(key: string): string | null {
  try {
    return window.sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string | null): void {
  try {
    if (value === null) window.sessionStorage.removeItem(key);
    else window.sessionStorage.setItem(key, value);
  } catch {
    // Storage blocked: the preview simply does not survive a reload of this tab.
  }
}

export function currentPreview(): PreviewState | null {
  const raw = read(KEY);
  if (raw === null) return null;
  try {
    return JSON.parse(raw) as PreviewState;
  } catch {
    return null;
  }
}

/** Start sending the header for this tab's preview (and keep it for a reload). */
export function beginPreview(state: PreviewState): void {
  write(KEY, JSON.stringify(state));
  write(ENDED_KEY, null);
  setPreviewId(state.id);
}

/** Restore this tab's preview on load (main.tsx), so every call from the first carries it. */
export function restorePreview(): void {
  setPreviewId(currentPreview()?.id ?? null);
}

/** The preview is over: forget it, and remember to say so on the ended page. */
export function forgetPreview(): void {
  write(KEY, null);
  write(ENDED_KEY, '1');
  setPreviewId(null);
}

export function previewEndedShown(): boolean {
  return read(ENDED_KEY) === '1';
}

export function previewMsLeft(state: PreviewState, now = Date.now()): number {
  return Math.max(0, Date.parse(state.endsAt) - (now + state.offsetMs));
}

/** The portal's home (deployed builds live under /portal/). */
export function portalHome(): string {
  return import.meta.env.BASE_URL;
}

/** A full page load (nothing of the previous page stays); replaceable in tests. */
export const navigation = {
  go(url: string): void {
    window.location.replace(url);
  },
};
