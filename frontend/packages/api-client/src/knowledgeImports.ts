import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// Knowledge article imports (WP-060 S7; REQ-KB-088): upload a CSV or Excel file for a dry run,
// read each row's result, then run it. An import's progress arrives on the person's own channel
// (`knowledge.import_progress`); the articles it makes reach the lists through their own events.

type S = components['schemas'];
export type KbImport = S['KbImportOut'];
export type KbImportMode = S['KbImportMode'];
export type KbImportStatus = S['KbImportStatus'];
export type KbImportProblem = S['KbImportProblemOut'];
export type KbImportResult = S['KbImportResultOut'];

export const KB_IMPORT_PROGRESS = 'knowledge.import_progress';

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });
const idempotent = (key: string) => ({ 'Idempotency-Key': key });

export const kbImportKeys = {
  all: [...queryKeys.knowledge.all, 'imports'] as const,
  one: (id: string) => [...queryKeys.knowledge.all, 'imports', id] as const,
};

/** The import history (every importer's jobs, newest first). */
export function useKbImports(enabled = true) {
  return useQuery({
    queryKey: kbImportKeys.all,
    queryFn: () => call(api.GET('/api/v1/knowledge/imports')),
    enabled,
  });
}

/** One import with its per-row results and problems. */
export function useKbImport(id: string | undefined) {
  return useQuery({
    queryKey: kbImportKeys.one(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/knowledge/imports/{import_id}', {
          params: { path: { import_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined,
  });
}

/** Upload a file for a dry run (nothing is saved until it is run). */
export function useStartKbImport() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (input: { key: string; file: File; mode: KbImportMode; publish: boolean }) =>
      call(
        api.POST('/api/v1/knowledge/imports', {
          params: {
            header: idempotent(input.key),
            query: {
              name: input.file.name,
              mode: input.mode,
              publish: input.publish,
              dry_run: true,
            },
          },
          // The raw file is the body (no multipart), like the people and asset imports.
          body: input.file as unknown as never,
          bodySerializer: (body: unknown) => body as BodyInit,
          headers: { 'Content-Type': 'application/octet-stream' },
        }),
      ),
    onSuccess: (job) => {
      queryClient.setQueryData(kbImportKeys.one(job.id), job);
      void queryClient.invalidateQueries({ queryKey: kbImportKeys.all });
    },
  });
}

/** Run one's own checked dry run for real (If-Match on the import). */
export function useRunKbImport() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.POST('/api/v1/knowledge/imports/{import_id}/run', {
          params: { header: ifMatch(version), path: { import_id: id } },
        }),
      ),
    onSuccess: (job) => {
      queryClient.setQueryData(kbImportKeys.one(job.id), job);
      void queryClient.invalidateQueries({ queryKey: kbImportKeys.all });
    },
  });
}
