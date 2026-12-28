// Software licences and licence types (WP-065 L2; REQ-SAM-009..011) under /api/v1/software.
// Writes send the version the screen showed (If-Match); creates carry the form's
// Idempotency-Key. Keys are write-only: only the audited reveal returns them, never cached.
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';
import { softwareKeys } from './software';

export type SoftwareLicence = components['schemas']['SoftwareLicenceOut'];
export type SoftwareLicenceRow = components['schemas']['SoftwareLicenceListItem'];
export type SoftwareLicenceInput = components['schemas']['SoftwareLicenceIn'];
export type SoftwareLicencePatch = components['schemas']['SoftwareLicencePatch'];
export type SoftwareLicenceType = components['schemas']['SoftwareLicenceTypeOut'];
export type SoftwareLicenceTypePatch = components['schemas']['SoftwareLicenceTypePatch'];
export type SoftwareLicenceTypeInput = components['schemas']['SoftwareLicenceTypeIn'];
export type SoftwareLicenceReminder = components['schemas']['SoftwareLicenceReminderOut'];

export interface SoftwareLicencesQuery {
  titleId?: string;
  purchaseOrderId?: string;
  /** Ending within this many days (the renewals card). */
  expiringWithin?: number;
  /** BID-046: the trashed licences instead (software.manage). */
  trash?: boolean;
}

/** Under the software root, so every software event refetches licences too. */
export const licenceKeys = {
  all: [...softwareKeys.all, 'licences'] as const,
  list: (q: SoftwareLicencesQuery) => [...softwareKeys.all, 'licences', 'list', q] as const,
  detail: (id: string) => [...softwareKeys.all, 'licences', 'detail', id] as const,
  reminders: (id: string) => [...softwareKeys.all, 'licences', 'reminders', id] as const,
  types: [...softwareKeys.all, 'licence-types'] as const,
};

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** The licences, named for the list (title, vendor, order), 50 a page. */
export function useSoftwareLicences(query: SoftwareLicencesQuery, enabled = true) {
  return useInfiniteQuery({
    queryKey: licenceKeys.list(query),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/software/licences', {
          params: {
            query: {
              title_id: query.titleId,
              purchase_order_id: query.purchaseOrderId,
              expiring_within: query.expiringWithin,
              trash: query.trash === true ? true : undefined,
              limit: 50,
              cursor: pageParam ?? undefined,
              include_total: pageParam === null,
            },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => (page.has_more ? page.next_cursor : null),
    enabled,
  });
}

/** One licence (its version is what an edit sends back). */
export function useSoftwareLicence(id: string | undefined) {
  return useQuery({
    queryKey: licenceKeys.detail(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/software/licences/{licence_id}', {
          params: { path: { licence_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined && id !== '',
  });
}

/** The expiry reminders recorded for the licence's current date (WP-065 L6; REQ-SAM-019). */
export function useSoftwareLicenceReminders(id: string | undefined) {
  return useQuery({
    queryKey: licenceKeys.reminders(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/software/licences/{licence_id}/reminders', {
          params: { path: { licence_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined && id !== '',
  });
}

/** The 11 built-in licence types and the admins' own. */
export function useSoftwareLicenceTypes(enabled = true) {
  return useQuery({
    queryKey: licenceKeys.types,
    queryFn: () => call(api.GET('/api/v1/software/licence-types')),
    enabled,
  });
}

export type SoftwareLicenceChange =
  | { kind: 'create'; key: string; body: SoftwareLicenceInput }
  | { kind: 'update'; id: string; version: number; body: SoftwareLicencePatch }
  | { kind: 'delete'; id: string; version: number }
  // BID-046: back from the trash as it was.
  | { kind: 'restore'; id: string }
  // L6 (REQ-SAM-019 AC2): no date moves it one renewal period on.
  | { kind: 'renew'; id: string; version: number; expiresOn: string | null }
  | { kind: 'create_type'; key: string; body: SoftwareLicenceTypeInput }
  // BID-046: an own licence type changed (built-ins are refused by the server).
  | { kind: 'update_type'; id: string; version: number; body: SoftwareLicenceTypePatch }
  | { kind: 'delete_type'; id: string; version: number };

async function send(change: SoftwareLicenceChange): Promise<unknown> {
  switch (change.kind) {
    case 'create':
      return call(
        api.POST('/api/v1/software/licences', {
          params: { header: { 'Idempotency-Key': change.key } },
          body: change.body,
        }),
      );
    case 'update':
      return call(
        api.PATCH('/api/v1/software/licences/{licence_id}', {
          params: { header: ifMatch(change.version), path: { licence_id: change.id } },
          body: change.body,
        }),
      );
    case 'delete':
      return call(
        api.DELETE('/api/v1/software/licences/{licence_id}', {
          params: { header: ifMatch(change.version), path: { licence_id: change.id } },
        }),
      );
    case 'restore':
      return call(
        api.POST('/api/v1/software/licences/{licence_id}/restore', {
          params: { path: { licence_id: change.id } },
        }),
      );
    case 'renew':
      return call(
        api.POST('/api/v1/software/licences/{licence_id}/renew', {
          params: { header: ifMatch(change.version), path: { licence_id: change.id } },
          body: { expires_on: change.expiresOn },
        }),
      );
    case 'create_type':
      return call(
        api.POST('/api/v1/software/licence-types', {
          params: { header: { 'Idempotency-Key': change.key } },
          body: change.body,
        }),
      );
    case 'update_type':
      return call(
        api.PATCH('/api/v1/software/licence-types/{type_id}', {
          params: { header: ifMatch(change.version), path: { type_id: change.id } },
          body: change.body,
        }),
      );
    case 'delete_type':
      return call(
        api.DELETE('/api/v1/software/licence-types/{type_id}', {
          params: { header: ifMatch(change.version), path: { type_id: change.id } },
        }),
      );
  }
}

/** Any licence or licence type write; everything software shows refetches after (and live). */
export function useSoftwareLicenceChange() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: send,
    onSettled: () => void queryClient.invalidateQueries({ queryKey: softwareKeys.all }),
  });
}

/**
 * A licence's keys in clear (REQ-SAM-011 AC2): audited on the server, and never put in the
 * query cache, so they leave memory with the dialog that showed them.
 */
export function useRevealLicenceKeys() {
  return useMutation({
    meta: { silent: true },
    mutationFn: (id: string) =>
      call(
        api.POST('/api/v1/software/licences/{licence_id}/keys/reveal', {
          params: { path: { licence_id: id } },
        }),
      ),
  });
}
