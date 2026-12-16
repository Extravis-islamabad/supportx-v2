import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';

import { api, call } from './client';
import { useSingleFlight } from './incidents';
import type { KbPortalArticleRow } from './knowledge';
import type { components } from './schema';

// The portal's incidents for requesters (WP-028): their own records (and any wider reach they
// hold), the forms to report an issue, the public conversation, and the answer to a fix. Every
// response carries requester fields only; live updates come on `t:{tenant}:portal_wi:{id}` and
// the person's own channel, and refetch through these same endpoints.
export type PortalIncident = components['schemas']['PortalIncidentOut'];
export type PortalIncidentPage = components['schemas']['PortalIncidentPage'];
export type PortalIncidentInput = components['schemas']['PortalIncidentIn'];
export type PortalTemplate = components['schemas']['PortalTemplateOut'];
export type PortalEntry = components['schemas']['PortalEntryOut'];
export type PortalStatus = components['schemas']['PortalStatus'];
export type PortalReach = components['schemas']['PortalReach'];
export type PortalState = components['schemas']['PortalState'];

export interface PortalIncidentsQuery {
  reach?: PortalReach;
  state?: PortalState;
  q?: string;
  sort?: string;
  cursor?: string;
}

export const portalKeys = {
  all: ['portal', 'incidents'] as const,
  list: (query: PortalIncidentsQuery) => ['portal', 'incidents', 'list', query] as const,
  detail: (id: string) => ['portal', 'incidents', 'detail', id] as const,
  conversation: (id: string) => ['portal', 'incidents', 'conversation', id] as const,
  templates: ['portal', 'incidents', 'templates'] as const,
};

/** "My requests": pages follow each other (`fetchNextPage`), the shown ones kept meanwhile. */
export function usePortalIncidents(query: Omit<PortalIncidentsQuery, 'cursor'>) {
  return useInfiniteQuery({
    queryKey: portalKeys.list(query),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/portal/incidents', {
          params: { query: { ...query, cursor: pageParam } },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (last.has_more ? (last.next_cursor ?? undefined) : undefined),
    placeholderData: keepPreviousData,
  });
}

export function usePortalIncident(id: string) {
  return useQuery({
    queryKey: portalKeys.detail(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/incidents/{record_id}', { params: { path: { record_id: id } } }),
      ),
  });
}

/** Public replies and notes only, oldest first. */
export function usePortalConversation(id: string) {
  return useQuery({
    queryKey: portalKeys.conversation(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/incidents/{record_id}/conversation', {
          params: { path: { record_id: id } },
        }),
      ),
  });
}

/** The forms the portal offers, with the requester's fields only. */
export function usePortalTemplates() {
  return useQuery({
    queryKey: portalKeys.templates,
    queryFn: () => call(api.GET('/api/v1/portal/incidents/templates')),
    staleTime: 60_000,
  });
}

function useSavedRecord() {
  const queryClient = useQueryClient();
  return (saved: PortalIncident) => {
    queryClient.setQueryData(portalKeys.detail(saved.id), saved);
    void queryClient.invalidateQueries({ queryKey: [...portalKeys.all, 'list'] });
    void queryClient.invalidateQueries({ queryKey: portalKeys.conversation(saved.id) });
  };
}

/** Report an issue. One Idempotency-Key per form, so a retry never creates two. */
export function useReportIssue() {
  const saved = useSavedRecord();
  const once = useSingleFlight(({ body, key }: { body: PortalIncidentInput; key: string }) =>
    call(
      api.POST('/api/v1/portal/incidents', {
        params: { header: { 'Idempotency-Key': key } },
        body,
      }),
    ),
  );
  return useMutation({ mutationFn: once, onSuccess: saved });
}

/** The requester's reply on their own record (a late one may start a follow-up record). */
export function usePortalReply(id: string) {
  const saved = useSavedRecord();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: string) =>
      call(
        api.POST('/api/v1/portal/incidents/{record_id}/replies', {
          params: { path: { record_id: id } },
          body: { body },
        }),
      ),
    onSuccess: (record) => {
      saved(record);
      void queryClient.invalidateQueries({ queryKey: portalKeys.conversation(id) });
    },
  });
}

/** Confirm the fix (`comment` null) or say it is not fixed (with the requester's words). */
export function useAnswerFix(id: string) {
  const saved = useSavedRecord();
  return useMutation({
    mutationFn: (comment: string | null) =>
      comment === null
        ? call(
            api.POST('/api/v1/portal/incidents/{record_id}/resolution/confirm', {
              params: { path: { record_id: id } },
            }),
          )
        : call(
            api.POST('/api/v1/portal/incidents/{record_id}/resolution/reject', {
              params: { path: { record_id: id } },
              body: { comment },
            }),
          ),
    onSuccess: saved,
  });
}

export type PortalPerson = components['schemas']['PortalPersonOut'];

/** People the signed-in requester may report for (WP-030, REQ-SR-011): names only, in scope. */
export function usePortalOnBehalfPeople(search: string) {
  const text = search.trim();
  return useQuery({
    queryKey: ['portal', 'on-behalf-people', text] as const,
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/incidents/on-behalf-people', {
          params: { query: { search: text } },
        }),
      ),
    enabled: text.length >= 2,
    staleTime: 30_000,
  });
}

export type PortalName = components['schemas']['PortalNameOut'];

/**
 * People the signed-in requester may name on a request form (the D-237 person picker): names
 * only, at most 20, within the tenant's scope, which the server decides (never sent from here).
 */
export function usePortalPeople(search: string) {
  const text = search.trim();
  return useQuery({
    queryKey: ['portal', 'people', text] as const,
    queryFn: () => call(api.GET('/api/v1/portal/people', { params: { query: { search: text } } })),
    enabled: text.length >= 2,
    staleTime: 30_000,
  });
}

export type PortalRequest = components['schemas']['PortalRequestOut'];
export type PortalSteps = components['schemas']['PortalStepsOut'];

export const portalRequestKeys = {
  all: ['portal', 'service-requests'] as const,
  list: (state: PortalState | undefined, q?: string) =>
    ['portal', 'service-requests', 'list', state, q ?? ''] as const,
  detail: (id: string) => ['portal', 'service-requests', 'detail', id] as const,
  conversation: (id: string) => ['portal', 'service-requests', 'conversation', id] as const,
};

/**
 * A request's public conversation (WP-047a S3a; REQ-SR-037 AC1): an approver's question to the
 * requester shows here, and the requester answers with a reply.
 */
export function usePortalRequestConversation(id: string) {
  return useQuery({
    queryKey: portalRequestKeys.conversation(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/service-requests/{record_id}/conversation', {
          params: { path: { record_id: id } },
        }),
      ),
  });
}

/** The requester's public reply on their own request. */
export function usePortalRequestReply(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: string) =>
      call(
        api.POST('/api/v1/portal/service-requests/{record_id}/replies', {
          params: { path: { record_id: id } },
          body: { body },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: portalRequestKeys.detail(id) });
      void queryClient.invalidateQueries({ queryKey: portalRequestKeys.conversation(id) });
    },
  });
}

/** The requester's own service requests (WP-030 D9, REQ-SR-062). */
export function usePortalRequests(state: PortalState | undefined, q?: string) {
  return useQuery({
    queryKey: portalRequestKeys.list(state, q),
    queryFn: () =>
      call(api.GET('/api/v1/portal/service-requests', { params: { query: { state, q } } })),
    placeholderData: keepPreviousData, // the list stays while a search's words are typed
  });
}

/** The names of the records your request's lookup answers chose (null: one you can't see). */
export function usePortalRequestAnswerNames(id: string, enabled = true) {
  return useQuery({
    queryKey: [...portalRequestKeys.detail(id), 'answer-names'] as const,
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/service-requests/{record_id}/answer-names', {
          params: { path: { record_id: id } },
        }),
      ),
    enabled: enabled && id !== '',
    meta: { silent: true },
  });
}

export function usePortalRequest(id: string) {
  return useQuery({
    queryKey: portalRequestKeys.detail(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/service-requests/{record_id}', {
          params: { path: { record_id: id } },
        }),
      ),
    enabled: id !== '',
    retry: false,
  });
}

/**
 * A request made from mail that waits for answers (WP-047a S4; REQ-SR-017 AC2): the keys of the
 * item's required questions still unanswered. 404 when it is not yours or no longer waiting.
 */
export function usePortalMissingAnswers(id: string) {
  return useQuery({
    queryKey: [...portalRequestKeys.detail(id), 'missing-answers'] as const,
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/service-requests/{record_id}/missing-answers', {
          params: { path: { record_id: id } },
        }),
      ),
    enabled: id !== '',
    retry: false,
  });
}

/** Give the missing answers (If-Match): the request is then submitted as any other (AC3). */
export function useCompletePortalAnswers(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ answers, version }: { answers: Record<string, unknown>; version: number }) =>
      call(
        api.PUT('/api/v1/portal/service-requests/{record_id}/missing-answers', {
          params: {
            path: { record_id: id },
            header: { 'If-Match': `"${String(version)}"` },
          },
          body: { answers },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: portalRequestKeys.all });
    },
  });
}

export type PortalTask = components['schemas']['PortalTaskOut'];
export type PortalTaskChange = components['schemas']['PortalTaskPatch'];

/** The portal's own tasks (WP-047a S5): the key the personal channel refreshes. */
export const portalTaskKeys = {
  all: ['portal', 'tasks'] as const,
  detail: (id: string) => ['portal', 'tasks', 'detail', id] as const,
};

/** Your open tasks from a request's plan, each alone (REQ-SR-050; condition 1). */
export function usePortalTasks() {
  return useQuery({
    queryKey: portalTaskKeys.all,
    queryFn: () => call(api.GET('/api/v1/portal/tasks')),
  });
}

/** One of your tasks: not found once it is closed or given to someone else. */
export function usePortalTask(id: string) {
  return useQuery({
    queryKey: portalTaskKeys.detail(id),
    queryFn: () =>
      call(api.GET('/api/v1/portal/tasks/{task_id}', { params: { path: { task_id: id } } })),
    enabled: id !== '',
    retry: false,
  });
}

/** Start or complete one of your tasks, or fill in its fields (If-Match). */
export function useUpdatePortalTask(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ change, version }: { change: PortalTaskChange; version: number }) =>
      call(
        api.PATCH('/api/v1/portal/tasks/{task_id}', {
          params: { path: { task_id: id }, header: { 'If-Match': `"${String(version)}"` } },
          body: change,
        }),
      ),
    onSuccess: (task) => {
      queryClient.setQueryData(portalTaskKeys.detail(id), task);
      void queryClient.invalidateQueries({ queryKey: portalTaskKeys.all });
    },
  });
}

/** Fulfilment progress, internal step names hidden (REQ-SR-051 AC2). */
export function usePortalRequestSteps(id: string) {
  return useQuery({
    queryKey: [...portalRequestKeys.detail(id), 'steps'] as const,
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/service-requests/{record_id}/steps', {
          params: { path: { record_id: id } },
        }),
      ),
    enabled: id !== '',
  });
}

/**
 * "Request again" (WP-047a S1; REQ-SR-016): the item of one of your past requests, with its
 * earlier answers fitted to the form as it is now, and those it dropped. Read once per visit.
 */
export function usePortalRequestAgain(id: string | null) {
  return useQuery({
    queryKey: [...portalRequestKeys.detail(id ?? ''), 'again'] as const,
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/service-requests/{record_id}/request-again', {
          params: { path: { record_id: id ?? '' } },
        }),
      ),
    enabled: id !== null && id !== '',
    retry: false,
    staleTime: Infinity,
  });
}

/** Confirm receipt of a fulfilled request, or say it is not done (REQ-SR-059). */
export function useAnswerRequest(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ confirmed, comment }: { confirmed: boolean; comment?: string }) =>
      confirmed
        ? call(
            api.POST('/api/v1/portal/service-requests/{record_id}/resolution/confirm', {
              params: { path: { record_id: id } },
            }),
          )
        : call(
            api.POST('/api/v1/portal/service-requests/{record_id}/resolution/reject', {
              params: { path: { record_id: id } },
              body: { comment: comment ?? '' },
            }),
          ),
    onSuccess: (found) => {
      queryClient.setQueryData(portalRequestKeys.detail(id), found);
      void queryClient.invalidateQueries({ queryKey: portalRequestKeys.all });
    },
  });
}

/** The portal home's counts (WP-032 D1): refetch on the person's channels to keep it live. */
export function usePortalSummary(enabled = true) {
  return useQuery({
    queryKey: [...portalKeys.all, 'summary'],
    queryFn: () => call(api.GET('/api/v1/portal/summary')),
    enabled,
  });
}

/**
 * Everything waiting for the person's decision: service requests, changes and other records
 * (ADR-060), from the same service call as the summary's `approvals` (Haider 12-16: one count).
 * Under `portalKeys.all`, so what refreshes the summary refreshes this too.
 */
export function usePortalInbox(enabled = true) {
  return useQuery({
    queryKey: [...portalKeys.all, 'inbox'],
    queryFn: () => call(api.GET('/api/v1/portal/approvals')),
    enabled,
  });
}

/** A count that may be a lower bound: "200+" when the server says it was cut (interim). */
export function approvalsCountText(count: number, capped: boolean | undefined): string {
  return capped === true ? `${String(count)}+` : String(count);
}

/** The most requested items the person may see, last 90 days (REQ-CAT-027). */
export function usePopularCatalogItems(enabled = true) {
  return useQuery({
    queryKey: ['catalog', 'items', 'popular'],
    queryFn: () =>
      call(api.GET('/api/v1/catalog/items/popular', { params: { query: { limit: 6 } } })),
    enabled,
    staleTime: 60_000,
  });
}

/** Published articles the person may read that match the words (portal search, WP-032 D2). */
export function usePortalArticleSearch(q: string, language: string) {
  const text = q.trim();
  return useQuery({
    queryKey: ['portal', 'search', 'articles', text, language],
    // Reader lines for requesters (WP-060 S2); a staff answer has every reader field too.
    queryFn: (): Promise<KbPortalArticleRow[]> =>
      call(
        api.GET('/api/v1/knowledge/articles', {
          params: {
            query: {
              view: 'published',
              q: text,
              limit: 10,
              language: language === 'ar' ? 'ar' : 'en', // knowledge has en and ar versions,
            },
          },
        }),
      ),
    enabled: text !== '',
    meta: { silent: true },
  });
}

export type PortalSettings = components['schemas']['PortalSettingsOut'];
export type PortalSearchSource = PortalSettings['search_sources'][number];
export const portalSettingsKey = ['portal', 'settings'] as const;

/** The portal's own settings (D-143): search order and switches; live on the tenant channel. */
export function usePortalSettings(enabled = true) {
  return useQuery({
    queryKey: portalSettingsKey,
    queryFn: () => call(api.GET('/api/v1/portal/settings')),
    enabled,
    staleTime: 60_000,
  });
}

/** Change them with If-Match on the version shown; the answer replaces the cache at once. */
export function usePortalSettingsChange() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      body,
      version,
    }: {
      body: components['schemas']['PortalSettingsPatch'];
      version: number;
    }) =>
      call(
        api.PATCH('/api/v1/portal/settings', {
          params: { header: { 'If-Match': `"${String(version)}"` } },
          body,
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(portalSettingsKey, saved);
    },
    onError: () => {
      void queryClient.invalidateQueries({ queryKey: portalSettingsKey });
    },
  });
}

// The portal's changes for requesters (WP-045d S4a, REQ-CHG-109): where a change they raised
// stands (stage, status, planned window) and its public conversation, never its plans, risk or
// private notes. Live on `t:{tenant}:portal_wi:{id}` and the person's own channel.
export type PortalChange = components['schemas']['PortalChangeOut'];
export type PortalChangeDetail = components['schemas']['PortalChangeDetailOut'];
export type PortalChangeInput = components['schemas']['PortalChangeIn'];

export const portalChangeKeys = {
  all: ['portal', 'changes'] as const,
  list: (state: PortalState | undefined) => ['portal', 'changes', 'list', state] as const,
  detail: (id: string) => ['portal', 'changes', 'detail', id] as const,
  conversation: (id: string) => ['portal', 'changes', 'conversation', id] as const,
  templates: ['portal', 'changes', 'templates'] as const,
};

/** "My changes", open first. */
export function usePortalChanges(state: PortalState | undefined) {
  return useQuery({
    queryKey: portalChangeKeys.list(state),
    queryFn: () => call(api.GET('/api/v1/portal/changes', { params: { query: { state } } })),
    placeholderData: keepPreviousData,
  });
}

export function usePortalChange(id: string) {
  return useQuery({
    queryKey: portalChangeKeys.detail(id),
    queryFn: () =>
      call(api.GET('/api/v1/portal/changes/{record_id}', { params: { path: { record_id: id } } })),
  });
}

/** Public replies and notes only, oldest first. */
export function usePortalChangeConversation(id: string) {
  return useQuery({
    queryKey: portalChangeKeys.conversation(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/portal/changes/{record_id}/conversation', {
          params: { path: { record_id: id } },
        }),
      ),
  });
}

/** The change forms offered to requesters, with their fields only. */
export function usePortalChangeTemplates(enabled = true) {
  return useQuery({
    queryKey: portalChangeKeys.templates,
    queryFn: () => call(api.GET('/api/v1/portal/changes/templates')),
    staleTime: 60_000,
    enabled,
  });
}

/** Raise a change. One Idempotency-Key per form, so a retry never creates two. */
export function useRaiseChange() {
  const queryClient = useQueryClient();
  const once = useSingleFlight(({ body, key }: { body: PortalChangeInput; key: string }) =>
    call(
      api.POST('/api/v1/portal/changes', {
        params: { header: { 'Idempotency-Key': key } },
        body,
      }),
    ),
  );
  return useMutation({
    mutationFn: once,
    onSuccess: (saved) => {
      queryClient.setQueryData(portalChangeKeys.detail(saved.id), saved);
      void queryClient.invalidateQueries({ queryKey: [...portalChangeKeys.all, 'list'] });
    },
  });
}

/** The requester's public reply on their own change. */
export function usePortalChangeReply(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: string) =>
      call(
        api.POST('/api/v1/portal/changes/{record_id}/replies', {
          params: { path: { record_id: id } },
          body: { body },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: portalChangeKeys.detail(id) });
      void queryClient.invalidateQueries({ queryKey: portalChangeKeys.conversation(id) });
    },
  });
}

// WP-046b S5 (REQ-INC-148): the requester's cancel, its ask, and editing after submitting.

/** Cancel the incident, or ask to, as the organisation set it; the record refreshes either way. */
export function usePortalCancel(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (reason: string) =>
      call(
        api.POST('/api/v1/portal/incidents/{record_id}/cancel', {
          params: { path: { record_id: id } },
          body: { reason },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: portalKeys.detail(id) });
      void queryClient.invalidateQueries({ queryKey: [...portalKeys.all, 'list'] });
    },
  });
}

/** Take back a waiting ask to cancel. */
export function usePortalWithdrawCancel(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      call(
        api.DELETE('/api/v1/portal/incidents/{record_id}/cancel-request', {
          params: { path: { record_id: id } },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: portalKeys.detail(id) });
    },
  });
}

/** Change the fields the organisation lets requesters edit, with the version read (If-Match). */
export function usePortalEdit(id: string) {
  const saved = useSavedRecord();
  return useMutation({
    mutationFn: ({ changes, version }: { changes: Record<string, unknown>; version: number }) =>
      call(
        api.PATCH('/api/v1/portal/incidents/{record_id}', {
          params: { path: { record_id: id }, header: { 'If-Match': `"${String(version)}"` } },
          body: { changes },
        }),
      ),
    onSuccess: saved,
  });
}
