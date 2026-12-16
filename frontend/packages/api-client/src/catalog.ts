import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';
import { serviceRequestKeys, type CatalogItem } from './serviceRequests';

// The service catalog's administration (WP-031): categories in a tree, items with a life (draft,
// published, retired, planned), copy and delete, search, the tenant's catalog settings and the
// starter catalog (D-138). Every write sends If-Match (or an Idempotency-Key for a create); the
// answer replaces the cached record at once, and every other screen follows the tenant's
// `service_catalog.changed` broadcast (ConsoleLayout, PortalLayout).

export type CatalogItemInput = components['schemas']['CatalogItemIn'];
export type CatalogCategoryInput = components['schemas']['CategoryIn'];
export type CatalogCategoryPatch = components['schemas']['CategoryPatchIn'];
export type CatalogItemStatus = components['schemas']['ItemStatus'];
export type CatalogItemKind = components['schemas']['ItemKind'];
export type CatalogQuestionKind = components['schemas']['QuestionKind'];
export type CatalogQuestionAudience = components['schemas']['QuestionAudience'];
export type CatalogSettings = components['schemas']['CatalogSettingsOut'];
export type CatalogStarter = components['schemas']['CatalogStarterOut'];
export type CatalogStarterPublished = components['schemas']['CatalogStarterPublishOut'];
export type CatalogAudience = components['schemas']['AudienceOut'];
export type CatalogAudienceRule = components['schemas']['AudienceRuleIn'];

export const catalogKeys = {
  all: serviceRequestKeys.catalog,
  items: serviceRequestKeys.items,
  list: (query: CatalogItemsQuery) => [...serviceRequestKeys.items, 'list', query] as const,
  search: (q: string) => [...serviceRequestKeys.items, 'search', q] as const,
  item: serviceRequestKeys.item,
  categories: serviceRequestKeys.categories,
  settings: ['catalog', 'settings'] as const,
  starter: ['catalog', 'starter'] as const,
  audience: (kind: 'item' | 'category', id: string) => ['catalog', 'audience', kind, id] as const,
  // WP-047b S3 (REQ-CAT-029): under items, so an item change refreshes the technical view too.
  technical: [...serviceRequestKeys.items, 'technical'] as const,
  serviceCisAll: ['catalog', 'business-service'] as const,
  serviceCis: (serviceId: string) => ['catalog', 'business-service', serviceId, 'cis'] as const,
  // WP-047b S4a: the managers' working copy (live item + unpublished edits) and its versions;
  // under items, so a catalogue change refreshes them too. Never the requesters' item.
  working: (id: string) => [...serviceRequestKeys.items, 'working', id] as const,
  versions: (id: string) => [...serviceRequestKeys.items, 'versions', id] as const,
  compare: (id: string, from: number, to: number) =>
    [...serviceRequestKeys.items, 'versions', id, 'compare', from, to] as const,
};

export interface CatalogItemsQuery {
  category_id?: string;
  status?: CatalogItemStatus[];
  featured?: boolean;
}

/** Items the viewer may see, narrowed (staff: any status; others: published, open to them). */
export function useCatalogItemList(query: CatalogItemsQuery, enabled = true) {
  return useQuery({
    queryKey: catalogKeys.list(query),
    queryFn: () => call(api.GET('/api/v1/catalog/items', { params: { query } })),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** Search the items the viewer may see (names, keywords, texts, typos; best first). */
export function useCatalogSearch(q: string) {
  const text = q.trim();
  return useQuery({
    queryKey: catalogKeys.search(text),
    queryFn: () =>
      call(api.GET('/api/v1/catalog/items/search', { params: { query: { q: text } } })),
    enabled: text.length > 0,
    placeholderData: keepPreviousData,
  });
}

/** Add an item (a draft unless `status` is published). One Idempotency-Key per form. */
export function useCreateCatalogItem() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ body, key }: { body: CatalogItemInput; key: string }) =>
      call(
        api.POST('/api/v1/catalog/items', {
          params: { header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSuccess: (made) => {
      queryClient.setQueryData(catalogKeys.item(made.id), made);
      void queryClient.invalidateQueries({ queryKey: catalogKeys.items });
    },
  });
}

/** Change, publish or retire an item, with If-Match on the version shown. */
export function useUpdateCatalogItem() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body, version }: { id: string; body: CatalogItemInput; version: number }) =>
      call(
        api.PATCH('/api/v1/catalog/items/{item_id}', {
          params: { path: { item_id: id }, header: { 'If-Match': `"${String(version)}"` } },
          body,
        }),
      ),
    onSuccess: (item) => {
      // The result is the working copy (a published item's edits wait unpublished, S4a): it
      // goes to the editor's own query; the live item is read again from the server.
      queryClient.setQueryData(catalogKeys.working(item.id), item);
      void queryClient.invalidateQueries({ queryKey: catalogKeys.item(item.id) });
      void queryClient.invalidateQueries({ queryKey: [...catalogKeys.items, 'list'] });
      void queryClient.invalidateQueries({ queryKey: catalogKeys.starter });
    },
  });
}

/** The item as its managers edit it: live plus unpublished edits (WP-047b S4a). */
export function useWorkingCatalogItem(id: string | undefined) {
  return useQuery({
    queryKey: catalogKeys.working(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/catalog/items/{item_id}/working', {
          params: { path: { item_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined && id !== '',
  });
}

/** An item's published versions, newest first (REQ-CAT-025). */
export function useCatalogItemVersions(id: string, enabled = true) {
  return useQuery({
    queryKey: catalogKeys.versions(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/catalog/items/{item_id}/versions', { params: { path: { item_id: id } } }),
      ),
    enabled,
  });
}

/** What changed from one version to another (REQ-CAT-025 AC2). */
export function useCompareCatalogItemVersions(id: string, from: number | null, to: number | null) {
  return useQuery({
    queryKey: catalogKeys.compare(id, from ?? 0, to ?? 0),
    queryFn: () =>
      call(
        api.GET('/api/v1/catalog/items/{item_id}/versions/compare', {
          params: { path: { item_id: id }, query: { from: from ?? 1, to: to ?? 1 } },
        }),
      ),
    enabled: from !== null && to !== null && from !== to,
  });
}

/** Publish, discard or restore: each takes the item's version read (If-Match). */
function useVersionAction(
  run: (id: string, version: number, number?: number) => Promise<CatalogItem>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version, number }: { id: string; version: number; number?: number }) =>
      run(id, version, number),
    onSuccess: (item) => {
      queryClient.setQueryData(catalogKeys.working(item.id), item);
      void queryClient.invalidateQueries({ queryKey: catalogKeys.item(item.id) });
      void queryClient.invalidateQueries({ queryKey: catalogKeys.versions(item.id) });
      void queryClient.invalidateQueries({ queryKey: [...catalogKeys.items, 'list'] });
    },
  });
}

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** Make the unpublished edits live, as a new version. */
export function usePublishCatalogItem() {
  return useVersionAction((id, version) =>
    call(
      api.POST('/api/v1/catalog/items/{item_id}/publish', {
        params: { path: { item_id: id }, header: ifMatch(version) },
      }),
    ),
  );
}

/** Drop the unpublished edits. */
export function useDiscardCatalogItemChanges() {
  return useVersionAction((id, version) =>
    call(
      api.POST('/api/v1/catalog/items/{item_id}/discard', {
        params: { path: { item_id: id }, header: ifMatch(version) },
      }),
    ),
  );
}

/** An earlier version as the unpublished edits (nothing is live until published). */
export function useRestoreCatalogItemVersion() {
  return useVersionAction((id, version, number) =>
    call(
      api.POST('/api/v1/catalog/items/{item_id}/versions/{number}/restore', {
        params: { path: { item_id: id, number: number ?? 1 }, header: ifMatch(version) },
      }),
    ),
  );
}

/** An independent draft copy ("Copy of …"). */
export function useCopyCatalogItem() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, key }: { id: string; key: string }) =>
      call(
        api.POST('/api/v1/catalog/items/{item_id}/copy', {
          params: { path: { item_id: id }, header: { 'Idempotency-Key': key } },
        }),
      ),
    onSuccess: (made) => {
      queryClient.setQueryData(catalogKeys.item(made.id), made);
      void queryClient.invalidateQueries({ queryKey: catalogKeys.items });
    },
  });
}

/** Delete an item no request names (409 `catalog_item_in_use` otherwise: retire it). */
export function useDeleteCatalogItem() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/catalog/items/{item_id}', {
          params: { path: { item_id: id }, header: { 'If-Match': `"${String(version)}"` } },
        }),
      ),
    onSuccess: (_, { id }) => {
      queryClient.removeQueries({ queryKey: catalogKeys.item(id) });
      void queryClient.invalidateQueries({ queryKey: catalogKeys.items });
    },
  });
}

export function useCreateCatalogCategory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ body, key }: { body: CatalogCategoryInput; key: string }) =>
      call(
        api.POST('/api/v1/catalog/categories', {
          params: { header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: catalogKeys.categories });
    },
  });
}

export function useUpdateCatalogCategory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      body,
      version,
    }: {
      id: string;
      body: CatalogCategoryPatch;
      version: number;
    }) =>
      call(
        api.PATCH('/api/v1/catalog/categories/{category_id}', {
          params: {
            path: { category_id: id },
            header: { 'If-Match': `"${String(version)}"` },
          },
          body,
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: catalogKeys.categories });
      void queryClient.invalidateQueries({ queryKey: catalogKeys.items });
    },
  });
}

/** Delete an empty category (409 `service_category_in_use` with the counts otherwise). */
export function useDeleteCatalogCategory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/catalog/categories/{category_id}', {
          params: {
            path: { category_id: id },
            header: { 'If-Match': `"${String(version)}"` },
          },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: catalogKeys.categories });
    },
  });
}

/** The tenant's catalog settings (reading never writes; the defaults before the first change). */
export function useCatalogSettings() {
  return useQuery({
    queryKey: catalogKeys.settings,
    queryFn: () => call(api.GET('/api/v1/catalog/settings')),
    staleTime: 60_000,
  });
}

export function useCatalogSettingsChange() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      body,
      version,
    }: {
      body: components['schemas']['CatalogSettingsIn'];
      version: number;
    }) =>
      call(
        api.PATCH('/api/v1/catalog/settings', {
          params: { header: { 'If-Match': `"${String(version)}"` } },
          body,
        }),
      ),
    onSuccess: (settings) => {
      queryClient.setQueryData(catalogKeys.settings, settings);
    },
  });
}

/** How many starter items (D-138) are still drafts waiting for a group. */
export function useCatalogStarter(enabled = true) {
  return useQuery({
    queryKey: catalogKeys.starter,
    queryFn: () => call(api.GET('/api/v1/catalog/starter')),
    enabled,
  });
}

/** Give the starter drafts a fulfilment group and publish those whose checks pass. */
export function usePublishCatalogStarter() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (groupId: string) =>
      call(api.POST('/api/v1/catalog/starter/publish', { body: { group_id: groupId } })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: catalogKeys.all });
    },
  });
}

/**
 * Who may see and request an item or a category's items (REQ-CAT-015), with its version for
 * the next save. Rules whose site, group, role or person is gone come back as not available.
 */
export function useCatalogAudience(kind: 'item' | 'category', id: string | undefined) {
  return useQuery({
    queryKey: catalogKeys.audience(kind, id ?? ''),
    queryFn: () =>
      kind === 'item'
        ? call(
            api.GET('/api/v1/catalog/items/{target_id}/audience', {
              params: { path: { target_id: id ?? '' } },
            }),
          )
        : call(
            api.GET('/api/v1/catalog/categories/{target_id}/audience', {
              params: { path: { target_id: id ?? '' } },
            }),
          ),
    enabled: id !== undefined,
  });
}

/** Replace the rules (If-Match on the item or category, whose version moves). */
export function useSetCatalogAudience(kind: 'item' | 'category', id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ rules, version }: { rules: CatalogAudienceRule[]; version: number }) => {
      const options = {
        params: { path: { target_id: id }, header: { 'If-Match': `"${String(version)}"` } },
        body: { rules },
      };
      return kind === 'item'
        ? call(api.PUT('/api/v1/catalog/items/{target_id}/audience', options))
        : call(api.PUT('/api/v1/catalog/categories/{target_id}/audience', options));
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(catalogKeys.audience(kind, id), saved);
      void queryClient.invalidateQueries({ queryKey: catalogKeys.all });
    },
  });
}

export type TechnicalItem = components['schemas']['TechnicalItemOut'];
export type CatalogCi = components['schemas']['CatalogCiOut'];

/** The technical catalogue view (staff; REQ-CAT-029): items with their business service. */
export function useTechnicalCatalog() {
  return useQuery({
    queryKey: catalogKeys.technical,
    queryFn: () => call(api.GET('/api/v1/catalog/technical-view')),
  });
}

/** A business service's CIs, one level, as the reader may see them (on expand). */
export function useBusinessServiceCis(serviceId: string | undefined) {
  return useQuery({
    queryKey: catalogKeys.serviceCis(serviceId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/catalog/business-services/{service_id}/cis', {
          params: { path: { service_id: serviceId ?? '' } },
        }),
      ),
    enabled: serviceId !== undefined,
  });
}
