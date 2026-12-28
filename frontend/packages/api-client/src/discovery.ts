import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

// WP-065 I1 (ADR-059): discovery's import sources. Reading needs `discovery.view`, changing
// `discovery.manage`. The page follows `discovery.sources_changed` on the tenant channel (a
// source changed, or one of its runs moved on; no IDs) and refetches `discoveryKeys.all`.

export type ImportSource = components['schemas']['ImportSourceOut'];
export type ImportSourceInput = components['schemas']['ImportSourceIn'];
export type ImportSourceRun = components['schemas']['ImportSourceRunOut'];
export type ImportSourceCredential = components['schemas']['ImportSourceCredentialOut'];
export type ImportSourceCredentialInput = components['schemas']['ImportSourceCredentialIn'];
export type ImportTarget = components['schemas']['ImportTargetOut'];
export type ImportPickupFile = components['schemas']['PickupFileOut'];
/** BID-047: one import run, and a row it kept (in review: its values and candidates). */
export type ImportRun = components['schemas']['ImportRunOut'];
export type ImportRow = components['schemas']['ImportRowOut'];
export type ImportDecision = components['schemas']['ImportDecision'];

/** One field of an import target, as the core describes it (ADR-061 §5). */
export interface ImportTargetField {
  key: string;
  label_key: string;
  required: boolean;
  match_key: boolean;
}

export const discoveryKeys = {
  all: ['discovery'] as const,
  sources: ['discovery', 'sources'] as const,
  credential: (id: string) => ['discovery', 'credential', id] as const,
  runAs: (id: string) => ['discovery', 'run-as', id] as const,
  runs: (id: string) => ['discovery', 'runs', id] as const,
  targets: ['discovery', 'targets'] as const,
  pickupFolders: ['discovery', 'pickup-folders'] as const,
  pickupFiles: (id: string) => ['discovery', 'pickup-files', id] as const,
  // Under `discovery`: a decision moves the run on, and `discovery.sources_changed` refetches.
  importRun: (runId: string) => ['discovery', 'import-run', runId] as const,
  reviewRows: (runId: string) => ['discovery', 'review-rows', runId] as const,
};

/** The tenant's live sources, by name. */
export function useImportSources(enabled = true) {
  return useQuery({
    queryKey: discoveryKeys.sources,
    queryFn: () => call(api.GET('/api/v1/discovery/sources')),
    enabled,
  });
}

/** The kinds of record the caller may import into, with their fields (the core's list). */
export function useImportTargets(enabled = true) {
  return useQuery({
    queryKey: discoveryKeys.targets,
    queryFn: () => call(api.GET('/api/v1/imports/targets')),
    enabled,
  });
}

/** A target's fields, typed (the core sends them as plain objects). */
export function targetFields(target: ImportTarget | undefined): ImportTargetField[] {
  return (target?.fields ?? []) as unknown as ImportTargetField[];
}

export type ImportSourceChange =
  | { kind: 'create'; key: string; body: ImportSourceInput }
  | { kind: 'update'; id: string; version: number; body: ImportSourceInput }
  | { kind: 'remove'; id: string; version: number }
  | { kind: 'restore'; id: string };

/** Add (Idempotency-Key), change and remove (If-Match), or restore a source. */
export function useImportSourceChange() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: async (change: ImportSourceChange) => {
      switch (change.kind) {
        case 'create':
          return call(
            api.POST('/api/v1/discovery/sources', {
              params: { header: { 'Idempotency-Key': change.key } },
              body: change.body,
            }),
          );
        case 'update':
          return call(
            api.PUT('/api/v1/discovery/sources/{source_id}', {
              params: {
                path: { source_id: change.id },
                header: { 'If-Match': `"${String(change.version)}"` },
              },
              body: change.body,
            }),
          );
        case 'remove':
          await call(
            api.DELETE('/api/v1/discovery/sources/{source_id}', {
              params: {
                path: { source_id: change.id },
                header: { 'If-Match': `"${String(change.version)}"` },
              },
            }),
          );
          return null;
        case 'restore':
          return call(
            api.POST('/api/v1/discovery/sources/{source_id}/restore', {
              params: { path: { source_id: change.id } },
            }),
          );
      }
    },
    onSettled: () => void queryClient.invalidateQueries({ queryKey: discoveryKeys.all }),
  });
}

/** What is set as the source's credential: its type and when (404 when none). */
export function useImportSourceCredential(id: string, enabled = true) {
  return useQuery({
    queryKey: discoveryKeys.credential(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/discovery/sources/{source_id}/credential', {
          params: { path: { source_id: id } },
        }),
      ),
    enabled,
    retry: false,
    // None set is a normal state on this screen, never a toast.
    meta: { silent: true },
  });
}

/** Set or replace the credential (asks for a recent sign-in; If-Match). It never comes back. */
export function useSetImportSourceCredential() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      id,
      version,
      body,
    }: {
      id: string;
      version: number;
      body: ImportSourceCredentialInput;
    }) =>
      call(
        api.PUT('/api/v1/discovery/sources/{source_id}/credential', {
          params: {
            path: { source_id: id },
            header: { 'If-Match': `"${String(version)}"` },
          },
          body,
        }),
      ),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: discoveryKeys.all }),
  });
}

/** The identity the source's runs act as, its roles, and the roles it may be given. */
export function useImportSourceRunAs(id: string, enabled = true) {
  return useQuery({
    queryKey: discoveryKeys.runAs(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/discovery/sources/{source_id}/run-as', {
          params: { path: { source_id: id } },
        }),
      ),
    enabled,
  });
}

/** Give or take one role (only roles a run-as identity may hold; never beyond your own). */
export function useSetImportSourceRunAsRole() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, roleId, held }: { id: string; roleId: string; held: boolean }) => {
      const params = { path: { source_id: id, role_id: roleId } };
      return held
        ? call(api.PUT('/api/v1/discovery/sources/{source_id}/run-as/roles/{role_id}', { params }))
        : call(
            api.DELETE('/api/v1/discovery/sources/{source_id}/run-as/roles/{role_id}', { params }),
          );
    },
    onSettled: (_data, _error, { id }) =>
      void queryClient.invalidateQueries({ queryKey: discoveryKeys.runAs(id) }),
  });
}

/** A source's latest runs, newest first. */
export function useImportSourceRuns(id: string, enabled = true) {
  return useQuery({
    queryKey: discoveryKeys.runs(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/discovery/sources/{source_id}/runs', {
          params: { path: { source_id: id }, query: { limit: 20 } },
        }),
      ),
    enabled,
  });
}

/** Run the source now, as its identity (409 busy or paused, labelled). */
export function useRunImportSourceNow() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, dryRun }: { id: string; dryRun: boolean }) =>
      call(
        api.POST('/api/v1/discovery/sources/{source_id}/runs', {
          params: { path: { source_id: id }, query: { dry_run: dryRun } },
        }),
      ),
    onSettled: (_data, _error, { id }) =>
      void queryClient.invalidateQueries({ queryKey: discoveryKeys.runs(id) }),
  });
}

/** The folders a folder source may read (D-248): the names the operator listed for this tenant. */
export function useImportPickupFolders(enabled = true) {
  return useQuery({
    queryKey: discoveryKeys.pickupFolders,
    queryFn: () => call(api.GET('/api/v1/discovery/sources/pickup-folders')),
    enabled,
    // The operator's configuration: a retry gains nothing, and the form shows why at once.
    retry: false,
    meta: { silent: true },
  });
}

/** The files a folder source read, newest first, with what became of each (D-248). */
export function useImportSourcePickupFiles(id: string, enabled = true) {
  return useQuery({
    queryKey: discoveryKeys.pickupFiles(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/discovery/sources/{source_id}/pickup-files', {
          params: { path: { source_id: id }, query: { limit: 20 } },
        }),
      ),
    enabled,
  });
}

/** BID-047: one import run (the review page's heading and how many rows remain). */
export function useImportRun(runId: string, enabled = true) {
  return useQuery({
    queryKey: discoveryKeys.importRun(runId),
    queryFn: () =>
      call(api.GET('/api/v1/imports/runs/{run_id}', { params: { path: { run_id: runId } } })),
    enabled,
  });
}

/** BID-047: a run's rows in review, a page at a time (their values as the reader may see them). */
export function useImportReviewRows(runId: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: discoveryKeys.reviewRows(runId),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/imports/runs/{run_id}/rows', {
          params: {
            path: { run_id: runId },
            query: { outcome: 'needs_review', limit: 50, cursor: pageParam ?? undefined },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => (page.has_more ? page.next_cursor : null),
    enabled,
  });
}

/** BID-047: accept, merge into a named asset, or reject a row in review (If-Match on the row). */
export function useDecideImportRow() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (input: {
      runId: string;
      rowId: string;
      version: number;
      decision: ImportDecision;
      mergeInto?: string | null;
    }) =>
      call(
        api.POST('/api/v1/imports/runs/{run_id}/rows/{row_id}/decision', {
          params: {
            path: { run_id: input.runId, row_id: input.rowId },
            header: { 'If-Match': `"${String(input.version)}"` },
          },
          body: { decision: input.decision, merge_into: input.mergeInto ?? null },
        }),
      ),
    onSettled: (_data, _error, { runId }) => {
      void queryClient.invalidateQueries({ queryKey: discoveryKeys.reviewRows(runId) });
      void queryClient.invalidateQueries({ queryKey: discoveryKeys.importRun(runId) });
    },
  });
}
