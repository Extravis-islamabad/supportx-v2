import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef } from 'react';

import { api, call, rememberEtag } from './client';
import { ApiError } from './errors';
import { queryKeys } from './keys';
import type { components } from './schema';
import type { FilterExpression } from './users';

// Incidents on the work item engine (WP-020, ADR-026). Every write sends If-Match for the version
// the screen was showing; create sends one Idempotency-Key per form so a retry never makes two.
export type Incident = components['schemas']['WorkItemOut'];
export type IncidentListItem = components['schemas']['WorkItemListItem'];
export type IncidentPage = components['schemas']['WorkItemPage'];
export type IncidentInput = components['schemas']['WorkItemIn'];
export type IncidentPatch = Partial<components['schemas']['WorkItemPatch']>;
export type IncidentAction = components['schemas']['WorkItemAction'];
export type IncidentActionState = components['schemas']['WorkItemActionStateOut'];
export type IncidentCatalogue = components['schemas']['WorkItemCatalogueOut'];
export type IncidentCategory = components['schemas']['WorkItemCategoryOut'];
export type IncidentViewCount = components['schemas']['WorkItemViewCountOut'];
export type IncidentAssignee = components['schemas']['WorkItemAssigneeOut'];
export type IncidentHistoryEntry = components['schemas']['WorkItemHistoryEntryOut'];
export type IncidentPerson = components['schemas']['PersonOut'];
export type IncidentSearchResult = components['schemas']['WorkItemSearchOut'];
export type Priority = components['schemas']['Priority'];
export type Impact = components['schemas']['Impact'];
export type Urgency = components['schemas']['Urgency'];
export type StatusCategory = components['schemas']['StatusCategory'];
export type ReasonList = components['schemas']['ReasonList'];
export type WorkItemChannel = components['schemas']['Channel'];
export type IncidentSla = components['schemas']['WorkItemSlaOut'];
export type IncidentSlaTarget = components['schemas']['SlaTargetOut'];
export type IncidentSlaLevelRun = components['schemas']['SlaLevelRunOut'];
/** The targets a due date can be set on by hand (an update window cannot: REQ-SLA-006). */
export type SlaTargetKind = 'first_response' | 'resolution';

/** List parameters the UI controls. */
export interface IncidentsQuery {
  view?: string;
  filter?: FilterExpression;
  sort?: string;
  tag?: string;
  limit?: number;
  trash?: boolean;
}

/** Search parameters (GET /incidents/search, WP-027). */
export interface IncidentSearchQuery {
  /** Display ID, words, or the requester's name or email. Empty: most recently updated. */
  q?: string;
  /** Only these records (recently viewed), in the user's scope. */
  ids?: string[];
  requesterId?: string;
  statusCategories?: StatusCategory[];
  limit?: number;
}

const path = (id: string) => `/api/v1/incidents/${id}`;
const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** One page at a time (cursor-paged); the first page also asks for the (capped) total. */
export function useIncidents(query: IncidentsQuery, enabled = true) {
  return useInfiniteQuery({
    queryKey: queryKeys.incidents.list(query),
    queryFn: ({ pageParam }) => {
      if (query.trash === true) {
        const params = {
          query: {
            tag: query.tag,
            filter: query.filter === undefined ? undefined : JSON.stringify(query.filter),
            sort: query.sort,
            limit: query.limit ?? 50,
            cursor: pageParam ?? undefined,
            include_total: pageParam === null,
          },
        };
        return call(api.GET('/api/v1/incidents/trash', { params }));
      }
      // The list asks by POST (lane C): a filter may hold a protected value, which must never
      // be in a URL. The same options, the same answer, the same query key.
      return call(
        api.POST('/api/v1/incidents/list', {
          body: {
            filter: query.filter,
            sort: query.sort,
            limit: query.limit ?? 50,
            cursor: pageParam ?? undefined,
            include_total: pageParam === null,
            params: {
              ...(query.view === undefined ? {} : { view: [query.view] }),
              ...(query.tag === undefined ? {} : { tag: [query.tag] }),
            },
          },
        }),
      );
    },
    initialPageParam: null as string | null,
    getNextPageParam: (page) => (page.has_more ? page.next_cursor : null),
    enabled,
  });
}

export type IncidentBoardColumn = components['schemas']['WorkItemBoardColumnOut'];

/**
 * A board's column counts (REQ-INC-111): the list's own query counted per column, by POST like
 * the list, in a stable order. Each column's cards are `useIncidents` with its condition added.
 */
export function useIncidentBoard(query: IncidentsQuery, groupBy: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.incidents.board(query, groupBy),
    queryFn: () =>
      call(
        api.POST('/api/v1/incidents/board', {
          body: {
            filter: query.filter,
            include_total: false,
            params: {
              group_by: [groupBy],
              ...(query.view === undefined ? {} : { view: [query.view] }),
              ...(query.tag === undefined ? {} : { tag: [query.tag] }),
            },
          },
        }),
      ),
    enabled,
  });
}

/** Every built-in view with how many records the user sees in it (capped). */
export function useIncidentViews(enabled = true) {
  return useQuery({
    queryKey: queryKeys.incidents.views,
    queryFn: () => call(api.GET('/api/v1/incidents/views')),
    enabled,
    // Overdue, due today and created today change with the clock, not only with events
    // (WP-020d QA BUG-01).
    refetchInterval: 60_000,
  });
}

/** One incident with its action states; its ETag is remembered for the next write. */
export function useIncident(id: string | undefined) {
  return useQuery({
    queryKey: queryKeys.incidents.detail(id ?? ''),
    queryFn: () =>
      call(api.GET('/api/v1/incidents/{record_id}', { params: { path: { record_id: id ?? '' } } })),
    enabled: id !== undefined,
    retry: false, // a 404 (deleted, or out of your reach) is an answer, not a reason to retry
    // The page shows its own "not found" (deleted, handed over); never a second error toast
    // on top of "Moved to the trash" (QA BUG-08).
    meta: { silent: true },
  });
}

/** Every save, newest first; `actors` narrows to people or automation. */
export function useIncidentHistory(
  id: string,
  actors: 'all' | 'people' | 'automation',
  enabled = true,
  base: 'incidents' | 'problems' | 'service-requests' | 'changes' = 'incidents',
) {
  return useInfiniteQuery({
    queryKey: queryKeys.incidents.history(id, actors),
    queryFn: ({ pageParam }) =>
      call(
        // The same engine route under each type's prefix (WP-044c: a problem's history).
        api.GET(`/api/v1/${base}/{record_id}/history` as '/api/v1/incidents/{record_id}/history', {
          params: { path: { record_id: id }, query: { cursor: pageParam ?? undefined, actors } },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    enabled,
  });
}

/** The record's SLA panel: policy, targets, calendars, due dates set by hand (WP-025). */
export function useIncidentSla(
  id: string,
  enabled = true,
  base: 'incidents' | 'service-requests' = 'incidents',
) {
  return useQuery({
    // A request's SLA sits under its detail key (`serviceRequestKeys.sla`, spelled out here as
    // that file imports this one), so every refresh of the request refreshes it too (lane B,
    // #346: rule 5c). Each route by its own typed path.
    queryKey:
      base === 'incidents'
        ? queryKeys.incidents.sla(id)
        : (['service-requests', 'detail', id, 'sla'] as const),
    queryFn: () =>
      base === 'incidents'
        ? call(
            api.GET('/api/v1/incidents/{record_id}/sla', {
              params: { path: { record_id: id } },
            }),
          )
        : call(
            api.GET('/api/v1/service-requests/{record_id}/sla', {
              params: { path: { record_id: id } },
            }),
          ),
    enabled,
    retry: false,
    // A side panel: the record page already reports a record it cannot load.
    meta: { silent: true },
  });
}

/** Statuses, actions, scales, matrix, reasons and the prefix of the tenant. */
export function useIncidentCatalogue(enabled = true) {
  return useQuery({
    queryKey: queryKeys.incidents.catalogue,
    queryFn: () => call(api.GET('/api/v1/incidents/settings')),
    enabled,
    staleTime: 60_000,
  });
}

export function useIncidentCategories(enabled = true) {
  return useQuery({
    queryKey: queryKeys.incidents.categories,
    queryFn: () => call(api.GET('/api/v1/incidents/categories')),
    enabled,
    staleTime: 60_000,
  });
}

/**
 * Incidents the user may see, best match first: exactly the records the lists show (D-052).
 * Kept under the list key, so every list refresh (realtime, saves) refreshes searches too.
 */
export function useIncidentSearch(query: IncidentSearchQuery, enabled = true) {
  return useQuery({
    queryKey: queryKeys.incidents.search(query),
    queryFn: () =>
      call(
        api.GET('/api/v1/incidents/search', {
          params: {
            query: {
              q: query.q === undefined || query.q.trim() === '' ? undefined : query.q.trim(),
              ids: query.ids,
              requester_id: query.requesterId,
              status_category: query.statusCategories,
              limit: query.limit ?? 20,
            },
          },
        }),
      ),
    enabled: enabled && (query.ids === undefined || query.ids.length > 0),
    staleTime: 0,
    placeholderData: (previous) => previous,
  });
}

/** Technicians of a group (or everyone who can work on incidents), with their open load. */
/**
 * People who may be given a record of the type at `base` (WP-044c: problems' owners hold the
 * problems' edit right, not the incidents'). The route is generated once per type with the same
 * shape, so the incident path's types describe them all.
 */
export function useIncidentAssignees(
  groupId: string | null,
  search: string,
  enabled = true,
  base: 'incidents' | 'problems' | 'service-requests' | 'changes' | 'releases' = 'incidents',
) {
  return useQuery({
    queryKey: [...queryKeys.incidents.assignees(groupId, search), base],
    queryFn: () =>
      call(
        api.GET(`/api/v1/${base}/assignees` as '/api/v1/incidents/assignees', {
          params: {
            query: {
              group_id: groupId ?? undefined,
              search: search === '' ? undefined : search,
              limit: 50,
            },
          },
        }),
      ),
    enabled,
    staleTime: 0,
    placeholderData: (previous) => previous,
  });
}

/**
 * One request at a time per hook (QA BUG-02): a double-click, or Enter plus a click, while a
 * write is on its way joins that write instead of sending a second one with the old version
 * (which the server would refuse as a conflict). Buttons are disabled while pending too; this
 * covers the clicks that arrive before the screen re-renders.
 */
export function useSingleFlight<A, R>(run: (args: A) => Promise<R>): (args: A) => Promise<R> {
  const flight = useRef<Promise<R> | null>(null);
  return (args: A) => {
    if (flight.current !== null) return flight.current;
    const started = run(args).finally(() => {
      flight.current = null;
    });
    flight.current = started;
    return started;
  };
}

/** After a write: the record in the cache, lists, views and history refetched, the ETag kept. */
function useSaved() {
  const queryClient = useQueryClient();
  return (saved: Incident) => {
    rememberEtag(path(saved.id), `"${String(saved.version)}"`);
    if (saved.visible) queryClient.setQueryData(queryKeys.incidents.detail(saved.id), saved);
    else queryClient.removeQueries({ queryKey: queryKeys.incidents.detail(saved.id) });
    void queryClient.invalidateQueries({ queryKey: [...queryKeys.incidents.all, 'list'] });
    void queryClient.invalidateQueries({ queryKey: queryKeys.incidents.views });
    void queryClient.invalidateQueries({
      queryKey: [...queryKeys.incidents.all, 'history', saved.id],
    });
  };
}

/**
 * A stale change (409): fetch the saved incident, so the conflict dialog compares the version
 * shown with the one saved now (QA WP-029 BUG-05).
 */
function useRefreshOnConflict(id: string) {
  const queryClient = useQueryClient();
  return (error: unknown) => {
    if (error instanceof ApiError && error.isConflict) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.incidents.detail(id) });
    }
  };
}

export function useCreateIncident() {
  const saved = useSaved();
  return useMutation({
    meta: { silent: true }, // the form shows field errors inline
    mutationFn: ({ body, key }: { body: IncidentInput; key: string }) =>
      call(api.POST('/api/v1/incidents', { params: { header: { 'Idempotency-Key': key } }, body })),
    onSuccess: saved,
  });
}

export type RecordCopyPart = components['schemas']['RecordCopyPart'];

/** Copy an incident one or more times (REQ-INC-033); one Idempotency-Key per request. */
export function useCopyIncident(id: string) {
  const saved = useSaved();
  return useMutation({
    meta: { silent: true }, // the dialog shows the limit at its field
    mutationFn: ({ count, parts, key }: { count: number; parts: RecordCopyPart[]; key: string }) =>
      call(
        api.POST('/api/v1/incidents/{record_id}/copies', {
          params: { path: { record_id: id }, header: { 'Idempotency-Key': key } },
          body: { count, parts },
        }),
      ),
    onSuccess: (made) => {
      for (const copy of made.items) saved(copy);
    },
  });
}

export function useUpdateIncident(id: string) {
  const saved = useSaved();
  const once = useSingleFlight(
    ({ changes, version }: { changes: IncidentPatch; version: number }) =>
      call(
        api.PATCH('/api/v1/incidents/{record_id}', {
          params: { path: { record_id: id }, header: ifMatch(version) },
          body: { confirm_lose_access: false, ...changes },
        }),
      ),
  );
  return useMutation({ meta: { silent: true }, mutationFn: once, onSuccess: saved });
}

export interface ActionRun {
  action: IncidentAction;
  version: number;
  reasonCode?: string;
  reasonText?: string;
  /** Start work on an unassigned incident: which of your groups (QA BUG-05). */
  groupId?: string;
  /** Resolve: the fix, rich text (REQ-INC-090). */
  resolution?: string;
  /** Close: a closure code (REQ-INC-093). */
  closureCode?: string;
  /** Resolve or close although work is still open: the warning was shown (REQ-INC-095). */
  confirmOpenWork?: boolean;
}

export function useIncidentAction(id: string) {
  const saved = useSaved();
  const refresh = useRefreshOnConflict(id);
  const once = useSingleFlight(
    ({
      action,
      version,
      reasonCode,
      reasonText,
      groupId,
      resolution,
      closureCode,
      confirmOpenWork,
    }: ActionRun) => {
      const text = reasonText?.trim() ?? '';
      const plain =
        reasonCode === undefined &&
        text === '' &&
        groupId === undefined &&
        resolution === undefined &&
        closureCode === undefined &&
        confirmOpenWork !== true;
      const body = plain
        ? undefined
        : {
            reason_code: reasonCode ?? null,
            reason_text: text === '' ? null : text,
            confirm_open_work: confirmOpenWork === true,
            ...(groupId === undefined ? {} : { group_id: groupId }),
            ...(resolution === undefined ? {} : { resolution }),
            ...(closureCode === undefined ? {} : { closure_code: closureCode }),
          };
      return call(
        api.POST('/api/v1/incidents/{record_id}/actions/{action}', {
          params: { path: { record_id: id, action }, header: ifMatch(version) },
          body,
        }),
      );
    },
  );
  return useMutation({
    meta: { silent: true },
    mutationFn: once,
    onSuccess: saved,
    onError: refresh,
  });
}

export interface AssignChange {
  version: number;
  groupId: string | null;
  technicianId: string | null;
  reasonCode?: string;
  reasonText?: string;
  confirmLoseAccess?: boolean;
  /** With confirmLoseAccess: keep following it (D-068); undefined: the tenant default. */
  keepFollowing?: boolean;
}

export function useAssignIncident(id: string) {
  const saved = useSaved();
  const refresh = useRefreshOnConflict(id);
  const once = useSingleFlight((change: AssignChange) =>
    call(
      api.POST('/api/v1/incidents/{record_id}/assign', {
        params: { path: { record_id: id }, header: ifMatch(change.version) },
        body: {
          group_id: change.groupId,
          technician_id: change.technicianId,
          reason_code: change.reasonCode ?? null,
          reason_text: change.reasonText?.trim() === '' ? null : (change.reasonText ?? null),
          confirm_lose_access: change.confirmLoseAccess ?? false,
          keep_following: change.keepFollowing ?? null,
        },
      }),
    ),
  );
  return useMutation({
    meta: { silent: true },
    mutationFn: once,
    onSuccess: saved,
    onError: refresh,
  });
}

export function useTakeIncident(id: string) {
  const saved = useSaved();
  const refresh = useRefreshOnConflict(id);
  const once = useSingleFlight(({ version, groupId }: { version: number; groupId?: string }) =>
    call(
      api.POST('/api/v1/incidents/{record_id}/take', {
        params: { path: { record_id: id }, header: ifMatch(version) },
        body: groupId === undefined ? undefined : { group_id: groupId },
      }),
    ),
  );
  return useMutation({
    meta: { silent: true },
    mutationFn: once,
    onSuccess: saved,
    onError: refresh,
  });
}

/** Set a due date by hand (`dueAt` null clears it); always with a reason (REQ-SLA-028). */
export function useSetIncidentDueDate(id: string) {
  const saved = useSaved();
  const refresh = useRefreshOnConflict(id);
  const once = useSingleFlight(
    ({
      version,
      kind,
      dueAt,
      reason,
    }: {
      version: number;
      kind: SlaTargetKind;
      dueAt: string | null;
      reason: string;
    }) =>
      call(
        api.PUT('/api/v1/incidents/{record_id}/due-dates/{kind}', {
          params: { path: { record_id: id, kind }, header: ifMatch(version) },
          body: { due_at: dueAt, reason },
        }),
      ),
  );
  return useMutation({
    meta: { silent: true },
    mutationFn: once,
    onSuccess: saved,
    onError: refresh,
  });
}

export function useDeleteIncident(id: string) {
  const queryClient = useQueryClient();
  const once = useSingleFlight((version: number) =>
    call(
      api.DELETE('/api/v1/incidents/{record_id}', {
        params: { path: { record_id: id }, header: ifMatch(version) },
      }),
    ),
  );
  return useMutation({
    meta: { silent: true },
    mutationFn: once,
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: queryKeys.incidents.detail(id) });
      void queryClient.invalidateQueries({ queryKey: [...queryKeys.incidents.all, 'list'] });
      void queryClient.invalidateQueries({ queryKey: queryKeys.incidents.views });
    },
  });
}

export function useRestoreIncident() {
  const saved = useSaved();
  const once = useSingleFlight(({ id, version }: { id: string; version: number }) =>
    call(
      api.POST('/api/v1/incidents/{record_id}/restore', {
        params: { path: { record_id: id }, header: ifMatch(version) },
      }),
    ),
  );
  return useMutation({ meta: { silent: true }, mutationFn: once, onSuccess: saved });
}

// WP-038: possible duplicates while writing an incident (REQ-INC-022, D-134). With AI on they are
// found by meaning, with AI off by subject; only open incidents you may see.

export type PossibleDuplicates = components['schemas']['DuplicatesOut'];

export interface PossibleDuplicatesQuery {
  title: string;
  description?: string;
  requesterId?: string;
}

const emptyToUndefined = (value: string | undefined) => (value === '' ? undefined : value);

/** Open incidents that look like the draft; waits until the subject has a few characters. */
export function usePossibleDuplicates(query: PossibleDuplicatesQuery, enabled = true) {
  const title = query.title.trim();
  return useQuery({
    meta: { silent: true }, // a hint beside the form: a failure shows nothing, never a toast
    queryKey: queryKeys.incidents.duplicates({ ...query, title }),
    // A POST: the draft's text goes in the body, never in a URL (logs, history).
    queryFn: () =>
      call(
        api.POST('/api/v1/incidents/possible-duplicates', {
          body: {
            title,
            description: emptyToUndefined(query.description?.slice(0, 4000)),
            requester_id: query.requesterId,
          },
        }),
      ),
    enabled: enabled && title.length >= 6,
    staleTime: 30_000,
    placeholderData: (previous) => previous,
  });
}

// --- approvals (WP-046b S1, REQ-INC-083) ---------------------------------------------------------

/** How an incident's approvers decide: any one, all, or a majority. */
export type IncidentApprovalRule = 'any' | 'all' | 'majority';

const approvalsKey = (id: string) => [...queryKeys.incidents.detail(id), 'approvals'] as const;

/** GET /incidents/{id}/approvals: its approvers and their decisions. */
export function useIncidentApprovals(id: string) {
  return useQuery({
    queryKey: approvalsKey(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/incidents/{record_id}/approvals', { params: { path: { record_id: id } } }),
      ),
    enabled: id !== '',
  });
}

/** Ask named people to approve, with the rule they decide by (If-Match on the incident). */
export function useRequestIncidentApproval(id: string) {
  const saved = useSaved();
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      approverIds,
      rule,
      version,
    }: {
      approverIds: string[];
      rule: IncidentApprovalRule;
      version: number;
    }) =>
      call(
        api.POST('/api/v1/incidents/{record_id}/approvals', {
          params: { path: { record_id: id }, header: ifMatch(version) },
          body: { approver_ids: approverIds, purpose: 'record', rule },
        }),
      ),
    onSuccess: (record) => {
      saved(record);
      void queryClient.invalidateQueries({ queryKey: approvalsKey(id) });
    },
  });
}

/** Approve or reject one of the incident's approvals (If-Match on the approval). */
export function useDecideIncidentApproval(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      approvalId,
      version,
      decision,
      comment,
      isPrivate,
    }: {
      approvalId: string;
      version: number;
      decision: 'approve' | 'reject';
      comment: string;
      isPrivate: boolean;
    }) =>
      call(
        api.POST('/api/v1/incidents/{record_id}/approvals/{approval_id}/decision', {
          params: { path: { record_id: id, approval_id: approvalId }, header: ifMatch(version) },
          body: { decision, comment: comment.trim() === '' ? null : comment, private: isPrivate },
        }),
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.incidents.detail(id) });
    },
  });
}

// WP-046b S5 (REQ-INC-148): a requester's waiting ask to cancel, as staff see and decide it.
export type IncidentCancellationRequest = components['schemas']['CancellationRequestOut'];

/** The waiting ask on this record, or null when none (a 404 is "nothing waits"). */
export function useIncidentCancellationRequest(id: string | undefined) {
  return useQuery({
    queryKey: [...queryKeys.incidents.detail(id ?? ''), 'cancellation-request'] as const,
    queryFn: async () => {
      try {
        return await call(
          api.GET('/api/v1/incidents/{record_id}/cancellation-request', {
            params: { path: { record_id: id ?? '' } },
          }),
        );
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: id !== undefined,
    retry: false,
    meta: { silent: true },
  });
}

/** Approve (cancelled by you, with the requester's reason) or decline (your note goes to them). */
export function useDecideCancellation(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (decision: { approve: boolean; note?: string; reason_code?: string }) =>
      call(
        api.POST('/api/v1/incidents/{record_id}/cancellation-request/decide', {
          params: { path: { record_id: id } },
          body: decision,
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.incidents.detail(id) });
    },
  });
}
