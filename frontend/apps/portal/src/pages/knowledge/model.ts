import { useQueryClient } from '@tanstack/react-query';

import { ApiError, queryKeys, type KbLanguage } from '@supportx/api-client';
import { refreshQueries, useTenantChannel } from '@supportx/realtime';

// WP-060 S2 (REQ-KB-081, 082): what the portal's three knowledge pages share, apart from the
// components (shared.tsx).

/**
 * The language a requester reads in. Knowledge keeps English and Arabic versions (D-108); an
 * Arabic screen asks for Arabic, every other screen for English, as the portal's search does.
 * The API falls back to the version the article has.
 */
export function readingLanguage(locale: string): KbLanguage {
  return locale === 'ar' ? 'ar' : 'en';
}

/** A topic's name in the reading language, else English, else any it has. */
export function topicName(names: Record<string, string>, language: KbLanguage): string {
  return names[language] ?? names.en ?? Object.values(names).find(Boolean) ?? '';
}

/** The tenant keeps knowledge from requesters (AC2): every portal knowledge call answers this. */
export function isKnowledgeOff(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404 && error.code === 'kb_requesters_off';
}

/** The portal search's article query (`usePortalArticleSearch`), by its key prefix. */
export const ARTICLE_SEARCH_KEY = ['portal', 'search', 'articles'] as const;

/**
 * Live (rule 5c): "knowledge changed" on the tenant channel carries no IDs (REQ-KB-048 AC3), so
 * every knowledge list on screen refetches and the API applies who may read what. A withdrawn
 * article drops out; a newly published one appears (AC3).
 */
export function useKnowledgeLists() {
  const queryClient = useQueryClient();
  const covers = [
    queryKeys.knowledge.portal,
    [...queryKeys.knowledge.all, 'list'],
    ARTICLE_SEARCH_KEY,
  ];
  useTenantChannel(
    (message) => {
      if (message.covered === true) return; // the hook refetched every key in `covers`
      if (message.type !== 'knowledge.changed') return;
      for (const key of covers) refreshQueries(queryClient, key);
    },
    { covers },
  );
}
