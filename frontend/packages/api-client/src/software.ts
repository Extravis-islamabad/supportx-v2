// The software catalogue (WP-065 L1; REQ-SAM-001..004): titles, manufacturers, categories and
// types under /api/v1/software. Writes send the version the screen showed (If-Match); creates
// carry the form's Idempotency-Key. Lists follow `assets.software_*` events live (rule 5c).
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

export type SoftwareTitle = components['schemas']['SoftwareTitleOut'];
export type SoftwareTitleInput = components['schemas']['SoftwareTitleIn'];
export type SoftwareTitlePatch = components['schemas']['SoftwareTitlePatch'];
export type SoftwareManufacturer = components['schemas']['SoftwareManufacturerOut'];
export type SoftwareCategory = components['schemas']['SoftwareCategoryOut'];
export type SoftwareType = components['schemas']['SoftwareTypeOut'];
export type SoftwareTitleView = 'all' | 'suites' | 'unidentified' | 'prohibited';

/** One root, so a catalogue event refetches everything software shows. */
export const softwareKeys = {
  all: ['software'] as const,
  titles: (view: SoftwareTitleView, q: string) => ['software', 'titles', view, q] as const,
  title: (id: string) => ['software', 'title', id] as const,
  members: (id: string) => ['software', 'members', id] as const,
  manufacturers: ['software', 'manufacturers'] as const,
  categories: ['software', 'categories'] as const,
  types: ['software', 'types'] as const,
};

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** The titles of one view, narrowed by a name search; 50 a page, more on demand. */
export function useSoftwareTitles(view: SoftwareTitleView, q: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: softwareKeys.titles(view, q),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/software/titles', {
          params: {
            query: {
              view,
              q: q === '' ? undefined : q,
              limit: 50,
              cursor: pageParam ?? undefined,
            },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => (page.has_more ? page.next_cursor : null),
    enabled,
  });
}

/** BID-045: a suite's member titles, by name (under `software`, so a catalogue event refetches). */
export function useSuiteMembers(id: string | undefined) {
  return useQuery({
    queryKey: softwareKeys.members(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/software/titles/{title_id}/members', {
          params: { path: { title_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined && id !== '',
  });
}

/** One title (its version is what an edit sends back). */
export function useSoftwareTitle(id: string | undefined) {
  return useQuery({
    queryKey: softwareKeys.title(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/software/titles/{title_id}', {
          params: { path: { title_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined && id !== '',
  });
}

export function useSoftwareManufacturers(enabled = true) {
  return useQuery({
    queryKey: softwareKeys.manufacturers,
    queryFn: () => call(api.GET('/api/v1/software/manufacturers')),
    enabled,
  });
}

export function useSoftwareCategories(enabled = true) {
  return useQuery({
    queryKey: softwareKeys.categories,
    queryFn: () => call(api.GET('/api/v1/software/categories')),
    enabled,
  });
}

/** The six built-in types (one per fixed meaning) and the admins' own. */
export function useSoftwareTypes(enabled = true) {
  return useQuery({
    queryKey: softwareKeys.types,
    queryFn: () => call(api.GET('/api/v1/software/types')),
    enabled,
  });
}

/** One catalogue write. Creates carry the form's Idempotency-Key; the rest the version read. */
export type SoftwareChange =
  | { kind: 'create_title'; key: string; body: SoftwareTitleInput }
  | { kind: 'title'; id: string; version: number; body: SoftwareTitlePatch }
  | { kind: 'delete_title'; id: string; version: number }
  | { kind: 'members'; id: string; version: number; memberIds: string[] }
  | { kind: 'create_manufacturer'; key: string; name: string; displayName?: string | null }
  | { kind: 'merge'; survivorId: string; mergedId: string; mergedVersion: number }
  | { kind: 'create_category'; key: string; name: string }
  | { kind: 'delete_category'; id: string; version: number }
  | { kind: 'create_type'; key: string; name: string; meaning: string }
  | { kind: 'delete_type'; id: string; version: number };

async function send(change: SoftwareChange): Promise<unknown> {
  switch (change.kind) {
    case 'create_title':
      return call(
        api.POST('/api/v1/software/titles', {
          params: { header: { 'Idempotency-Key': change.key } },
          body: change.body,
        }),
      );
    case 'title':
      return call(
        api.PATCH('/api/v1/software/titles/{title_id}', {
          params: { header: ifMatch(change.version), path: { title_id: change.id } },
          body: change.body,
        }),
      );
    case 'delete_title':
      return call(
        api.DELETE('/api/v1/software/titles/{title_id}', {
          params: { header: ifMatch(change.version), path: { title_id: change.id } },
        }),
      );
    case 'members':
      return call(
        api.PUT('/api/v1/software/titles/{title_id}/members', {
          params: { header: ifMatch(change.version), path: { title_id: change.id } },
          body: { member_ids: change.memberIds },
        }),
      );
    case 'create_manufacturer':
      return call(
        api.POST('/api/v1/software/manufacturers', {
          params: { header: { 'Idempotency-Key': change.key } },
          body: { name: change.name, display_name: change.displayName ?? null },
        }),
      );
    case 'merge':
      return call(
        api.POST('/api/v1/software/manufacturers/{manufacturer_id}/merge', {
          params: { path: { manufacturer_id: change.survivorId } },
          body: { merged_id: change.mergedId, merged_version: change.mergedVersion },
        }),
      );
    case 'create_category':
      return call(
        api.POST('/api/v1/software/categories', {
          params: { header: { 'Idempotency-Key': change.key } },
          body: { name: change.name },
        }),
      );
    case 'delete_category':
      return call(
        api.DELETE('/api/v1/software/categories/{category_id}', {
          params: { header: ifMatch(change.version), path: { category_id: change.id } },
        }),
      );
    case 'create_type':
      return call(
        api.POST('/api/v1/software/types', {
          params: { header: { 'Idempotency-Key': change.key } },
          body: { name: change.name, meaning: change.meaning },
        }),
      );
    case 'delete_type':
      return call(
        api.DELETE('/api/v1/software/types/{type_id}', {
          params: { header: ifMatch(change.version), path: { type_id: change.id } },
        }),
      );
  }
}

/** Any software catalogue write; everything software shows refetches after (and live). */
export function useSoftwareChange() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: send,
    onSettled: () => void queryClient.invalidateQueries({ queryKey: softwareKeys.all }),
  });
}
