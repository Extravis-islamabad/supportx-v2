import { useEffect } from 'react';

/**
 * What this visit to the portal's knowledge remembers for "Still need help?" (WP-060 S3,
 * REQ-KB-083): the last search text and the articles opened (at most 10, the latest kept). Kept in
 * session storage, so it ends with the tab. Storage may be off or full (private windows, blocked
 * site data): every read and write is in a try/catch and the journey works without it.
 */

const SEARCH_KEY = 'supportx.portal.kb.last_search';
const READ_KEY = 'supportx.portal.kb.read';
export const READ_MAX = 10; // the server takes at most 10 (READ_ARTICLES_MAX)
const SEARCH_MAX = 500;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isArticleId(value: string | null | undefined): value is string {
  return typeof value === 'string' && UUID.test(value);
}

export function rememberSearch(text: string): void {
  const value = text.trim().slice(0, SEARCH_MAX);
  if (value === '') return;
  try {
    window.sessionStorage.setItem(SEARCH_KEY, value);
  } catch {
    // No storage: the description simply starts empty.
  }
}

export function lastSearch(): string {
  try {
    return window.sessionStorage.getItem(SEARCH_KEY) ?? '';
  } catch {
    return '';
  }
}

export function readArticles(): string[] {
  try {
    const raw: unknown = JSON.parse(window.sessionStorage.getItem(READ_KEY) ?? '[]');
    return Array.isArray(raw) ? raw.filter(isArticleId).slice(-READ_MAX) : [];
  } catch {
    return [];
  }
}

/** The articles read, ending with `last`, each once, at most READ_MAX (the latest). */
export function withRead(read: readonly string[], last: string): string[] {
  return [...read.filter((id) => id !== last), last].slice(-READ_MAX);
}

export function rememberRead(id: string): void {
  if (!isArticleId(id)) return;
  try {
    window.sessionStorage.setItem(READ_KEY, JSON.stringify(withRead(readArticles(), id)));
  } catch {
    // No storage: the new record is linked to the article it was raised from only.
  }
}

/** The search text as the description's first paragraph (escaped: it is the person's own text). */
export function searchAsHtml(text: string): string {
  const value = text.trim();
  if (value === '') return '';
  const escaped = value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
  return `<p>${escaped}</p>`;
}

/** Remember a knowledge search once it settles (the debounced text). */
export function useRememberSearch(q: string): void {
  useEffect(() => {
    rememberSearch(q);
  }, [q]);
}
