import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { ApiError } from './errors';
import { useSingleFlight, type ActionRun, type AssignChange } from './incidents';
import type { components } from './schema';
import { portalKeys } from './portal';
import type { FilterExpression } from './users';

// Service requests and the catalog they come from (WP-030). A service request is a work item of
// its own type; this file covers what the console needs before its full record page: the
// catalog, the list, raising one from an item, and one record.
export type CatalogItem = components['schemas']['CatalogItemOut'];
export type CatalogCategory = components['schemas']['CategoryOut'];
export type CatalogQuestion = components['schemas']['QuestionIO'];
export type CatalogFormSection = components['schemas']['CatalogFormSectionIO'];
export type CatalogFormRule = components['schemas']['CatalogFormRuleIO'];
export type ServiceRequest = components['schemas']['WorkItemOut'];
export type ServiceRequestInput = components['schemas']['WorkItemIn'];
export type ApprovalStatus = components['schemas']['ApprovalStatus'];
export type OnBehalfScope = components['schemas']['OnBehalfScope'];
export type ServiceRequestCatalogue = components['schemas']['WorkItemCatalogueOut'];
export type Approval = components['schemas']['ApprovalOut'];
export type PendingApproval = components['schemas']['PendingApprovalOut'];
export type ApprovalDecision = components['schemas']['DecisionIn'];
export type ServiceRequestViewCount = components['schemas']['WorkItemViewCountOut'];

export interface ServiceRequestsQuery {
  /** The shared filter DSL (approval status, a search): the list route has no own params. */
  filter?: FilterExpression;
  /** A built-in view code from {@link useServiceRequestViews}. */
  view?: string;
  cursor?: string;
}

export const serviceRequestKeys = {
  all: ['service-requests'] as const,
  list: (query: ServiceRequestsQuery) => ['service-requests', 'list', query] as const,
  // Under 'list' so the list channel's refresh updates the view counts too.
  views: ['service-requests', 'list', 'views'] as const,
  detail: (id: string) => ['service-requests', 'detail', id] as const,
  settings: ['service-requests', 'settings'] as const,
  approvals: (id: string) => ['service-requests', 'detail', id, 'approvals'] as const,
  // Under the detail key: realtime, a conflict or a reload of the request refresh it (rule 5c).
  sla: (id: string) => ['service-requests', 'detail', id, 'sla'] as const,
  myApprovals: ['service-requests', 'my-approvals'] as const,
  catalog: ['catalog'] as const,
  items: ['catalog', 'items'] as const,
  item: (id: string) => ['catalog', 'items', id] as const,
  categories: ['catalog', 'categories'] as const,
};

/** The items the signed-in person may raise (staff: every item, disabled ones marked). */
export function useCatalogItems() {
  return useQuery({
    queryKey: serviceRequestKeys.items,
    queryFn: () => call(api.GET('/api/v1/catalog/items')),
  });
}

export function useCatalogItem(id: string | undefined) {
  return useQuery({
    queryKey: serviceRequestKeys.item(id ?? ''),
    queryFn: () =>
      call(api.GET('/api/v1/catalog/items/{item_id}', { params: { path: { item_id: id ?? '' } } })),
    enabled: id !== undefined && id !== '',
  });
}

/**
 * Catalog items' names by ID, retired and deleted ones too (WP-047b S1): what a report grouped
 * by item shows, the same names the server's report files use. At most 100 at once.
 */
export function useCatalogItemNames(ids: readonly string[], enabled = true) {
  const sorted = [...ids].sort().slice(0, 100);
  return useQuery({
    queryKey: ['catalog', 'item-names', sorted] as const,
    queryFn: () =>
      call(api.GET('/api/v1/catalog/items/names', { params: { query: { ids: sorted } } })),
    enabled: enabled && sorted.length > 0,
    staleTime: 60_000,
  });
}

export function useCatalogCategories() {
  return useQuery({
    queryKey: serviceRequestKeys.categories,
    queryFn: () => call(api.GET('/api/v1/catalog/categories')),
    staleTime: 60_000,
  });
}

export function useServiceRequests(query: ServiceRequestsQuery) {
  return useQuery({
    queryKey: serviceRequestKeys.list(query),
    queryFn: () =>
      call(
        // By POST (lane C): a filter may hold a protected value, never put in a URL.
        api.POST('/api/v1/service-requests/list', {
          body: {
            include_total: false,
            cursor: query.cursor,
            filter: query.filter,
            params: query.view === undefined ? {} : { view: [query.view] },
          },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

/** The built-in views (approval views included, REQ-SR-009) with how many requests each holds. */
export function useServiceRequestViews() {
  return useQuery({
    queryKey: serviceRequestKeys.views,
    queryFn: () => call(api.GET('/api/v1/service-requests/views')),
  });
}

export function useServiceRequest(id: string) {
  return useQuery({
    queryKey: serviceRequestKeys.detail(id),
    queryFn: () =>
      call(
        api.GET('/api/v1/service-requests/{record_id}', { params: { path: { record_id: id } } }),
      ),
  });
}

/**
 * The names of the records a request's lookup answers chose (WP-047b S2c): null for one the
 * reader may not see. Under the record's key, so the record's live refresh refreshes it too.
 */
export function useServiceRequestAnswerNames(id: string, enabled = true) {
  return useQuery({
    queryKey: [...serviceRequestKeys.detail(id), 'answer-names'] as const,
    queryFn: () =>
      call(
        api.GET('/api/v1/service-requests/{record_id}/answer-names', {
          params: { path: { record_id: id } },
        }),
      ),
    enabled: enabled && id !== '',
    meta: { silent: true },
  });
}

/** Raise a request from an item. One Idempotency-Key per form, so a retry never makes two. */
export function useRaiseServiceRequest() {
  const queryClient = useQueryClient();
  const once = useSingleFlight(({ body, key }: { body: ServiceRequestInput; key: string }) =>
    call(
      api.POST('/api/v1/service-requests', {
        params: { header: { 'Idempotency-Key': key } },
        body,
      }),
    ),
  );
  return useMutation({
    mutationFn: once,
    onSuccess: (made) => {
      queryClient.setQueryData(serviceRequestKeys.detail(made.id), made);
      void queryClient.invalidateQueries({ queryKey: [...serviceRequestKeys.all, 'list'] });
    },
  });
}

/** The service request type's settings (statuses, prefix, whom requesters may raise for). */
export function useServiceRequestCatalogue(enabled = true) {
  return useQuery({
    queryKey: serviceRequestKeys.settings,
    queryFn: () => call(api.GET('/api/v1/service-requests/settings')),
    enabled,
    staleTime: 60_000,
  });
}

/**
 * Change service request settings with If-Match on the version the screen showed; the answer
 * replaces the cached settings at once, other screens follow `work_items.settings_changed`.
 */
export function useServiceRequestSettingsChange() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      body,
      version,
    }: {
      body: Partial<components['schemas']['WorkItemSettingsPatch']>;
      version: number;
    }) =>
      call(
        api.PATCH('/api/v1/service-requests/settings', {
          params: { header: { 'If-Match': `"${String(version)}"` } },
          body,
        }),
      ),
    onSuccess: (catalogue) => {
      queryClient.setQueryData(serviceRequestKeys.settings, catalogue);
    },
  });
}

/** A request's approvals (REQ-SR-024): for those who see it and for its approvers. */
export function useApprovals(recordId: string) {
  return useQuery({
    queryKey: serviceRequestKeys.approvals(recordId),
    queryFn: () =>
      call(
        api.GET('/api/v1/service-requests/{record_id}/approvals', {
          params: { path: { record_id: recordId } },
        }),
      ),
    enabled: recordId !== '',
  });
}

/** The approvals waiting for the signed-in person (the header drawer, REQ-SR-025). */
export function useMyApprovals() {
  return useQuery({
    queryKey: serviceRequestKeys.myApprovals,
    queryFn: () => call(api.GET('/api/v1/service-requests/my-approvals')),
  });
}

/** One type's approvals waiting for you (exported so screens name it in `covers`, §8.3). */
export const typeApprovalsKey = (type: 'problems' | 'releases' | 'changes') =>
  [type, 'my-approvals'] as const;

/**
 * Problem and release approvals waiting for you (QA10-P1-08): the header drawer lists them with
 * the service requests'. Optional: a plan without the type answers with an error, and the drawer
 * then simply has none of them, never a toast.
 */
export function useMyTypeApprovals(type: 'problems' | 'releases' | 'changes') {
  return useQuery({
    queryKey: typeApprovalsKey(type),
    meta: { silent: true },
    retry: false,
    queryFn: () =>
      call(
        type === 'problems'
          ? api.GET('/api/v1/problems/my-approvals')
          : type === 'releases'
            ? api.GET('/api/v1/releases/my-approvals')
            : api.GET('/api/v1/changes/my-approvals'),
      ),
  });
}

/** The approvals you decided in the last 30 days, newest first (WP-032 D6). */
export function useMyDecidedApprovals() {
  return useQuery({
    queryKey: [...serviceRequestKeys.myApprovals, 'decided'],
    queryFn: () => call(api.GET('/api/v1/service-requests/my-approvals/decided')),
  });
}

/** Approve several at once with one comment (≤ 20, approve only); each outcome comes back. */
export function useApproveMany() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (body: {
      items: { record_id: string; approval_id: string; version: number }[];
      comment: string | null;
    }) => call(api.POST('/api/v1/service-requests/approvals/decisions', { body })),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.myApprovals });
      // The portal's one inbox list and its count (tile, badge, header) move with it.
      void queryClient.invalidateQueries({ queryKey: portalKeys.all });
    },
  });
}

/**
 * Approve or reject with If-Match on the approval's version; the first decision decides. A
 * change's approver decides through the change's own route (`type: 'changes'`, REQ-CHG-109
 * AC3), the same engine and body.
 */
export function useDecideApproval() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      recordId,
      approvalId,
      version,
      body,
      type = 'service-requests',
    }: {
      recordId: string;
      approvalId: string;
      version: number;
      body: ApprovalDecision;
      type?: 'service-requests' | 'changes';
    }) => {
      const params = {
        path: { record_id: recordId, approval_id: approvalId },
        header: { 'If-Match': `"${String(version)}"` },
      };
      return call(
        type === 'changes'
          ? api.POST('/api/v1/changes/{record_id}/approvals/{approval_id}/decision', {
              params,
              body,
            })
          : api.POST('/api/v1/service-requests/{record_id}/approvals/{approval_id}/decision', {
              params,
              body,
            }),
      );
    },
    onSettled: (_data, _error, { recordId, type }) => {
      // The portal's one inbox list and its count (tile, badge, header) move with any decision.
      void queryClient.invalidateQueries({ queryKey: portalKeys.all });
      if (type === 'changes') {
        void queryClient.invalidateQueries({ queryKey: typeApprovalsKey('changes') });
        return;
      }
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.detail(recordId) });
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.myApprovals });
    },
  });
}

/** The requester withdraws a request awaiting approval (REQ-SR-061). */
/** One adjustment of a request's running approval (WP-047a S2b, REQ-SR-042), with its reason. */
export type ApproverChange =
  | { kind: 'add'; stage: number; approverId: string; reason: string }
  | { kind: 'replace'; approvalId: string; approverId: string; reason: string }
  | { kind: 'stage'; approverIds: string[]; rule: Approval['rule']; reason: string }
  | { kind: 'remind'; reason: string };

/**
 * Adjust a request's running approval (REQ-SR-042), If-Match on the request's version. The
 * answer is the request's approvals, which replace the cached list at once.
 */
export function useChangeApprovers() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      recordId,
      version,
      change,
    }: {
      recordId: string;
      version: number;
      change: ApproverChange;
    }) => {
      const header = { 'If-Match': `"${String(version)}"` };
      const path = { record_id: recordId };
      switch (change.kind) {
        case 'add':
          return call(
            api.POST('/api/v1/service-requests/{record_id}/approvals/approvers', {
              params: { path, header },
              body: { stage: change.stage, approver_id: change.approverId, reason: change.reason },
            }),
          );
        case 'replace':
          return call(
            api.POST('/api/v1/service-requests/{record_id}/approvals/{approval_id}/replace', {
              params: { path: { ...path, approval_id: change.approvalId }, header },
              body: { approver_id: change.approverId, reason: change.reason },
            }),
          );
        case 'stage':
          return call(
            api.POST('/api/v1/service-requests/{record_id}/approvals/stages', {
              params: { path, header },
              body: {
                approver_ids: change.approverIds,
                rule: change.rule ?? 'any',
                reason: change.reason,
              },
            }),
          );
        case 'remind':
          return call(
            api.POST('/api/v1/service-requests/{record_id}/approvals/reminders', {
              params: { path, header },
              body: { reason: change.reason },
            }),
          );
      }
    },
    onSuccess: (approvals, { recordId }) => {
      queryClient.setQueryData(serviceRequestKeys.approvals(recordId), approvals);
    },
    onSettled: (_data, _error, { recordId }) => {
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.detail(recordId) });
    },
  });
}

/** Whom an approver's question goes to (WP-047a S3a, REQ-SR-037). */
export type ClarificationAddressee = components['schemas']['Addressee'];

/**
 * Ask a question instead of deciding (REQ-SR-037), If-Match on the approval's version as a
 * decision. The stage stays pending; the answer arrives on the record channel.
 */
export function useAskClarification() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      recordId,
      approvalId,
      version,
      question,
      addressee,
    }: {
      recordId: string;
      approvalId: string;
      version: number;
      question: string;
      addressee: ClarificationAddressee;
    }) =>
      call(
        api.POST('/api/v1/service-requests/{record_id}/approvals/{approval_id}/clarification', {
          params: {
            path: { record_id: recordId, approval_id: approvalId },
            header: { 'If-Match': `"${String(version)}"` },
          },
          body: { question, addressee },
        }),
      ),
    onSettled: (_data, _error, { recordId }) => {
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.approvals(recordId) });
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.myApprovals });
    },
  });
}

export function useWithdrawRequest() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ recordId, version }: { recordId: string; version: number }) =>
      call(
        api.POST('/api/v1/service-requests/{record_id}/withdraw', {
          params: {
            path: { record_id: recordId },
            header: { 'If-Match': `"${String(version)}"` },
          },
        }),
      ),
    onSettled: (_data, _error, { recordId }) => {
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.detail(recordId) });
    },
  });
}

/** What a signed action link would do (WP-030 s3): never acts; the token goes in the body. */
export function usePeekActionLink(token: string | undefined) {
  return useQuery({
    queryKey: ['action-links', 'peek', token ?? ''],
    queryFn: () => call(api.POST('/api/v1/action-links/peek', { body: { token: token ?? '' } })),
    enabled: token !== undefined && token !== '',
    retry: false,
    staleTime: Infinity,
    meta: { silent: true }, // the page says why a link does nothing
  });
}

/** Take a signed action link's action, once. */
export function useActionLink() {
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ token, body }: { token: string; body: Record<string, unknown> }) =>
      call(api.POST('/api/v1/action-links/use', { body: { token, body } })),
  });
}

export type RequestTask = components['schemas']['WorkItemTaskOut'];

/** A request's tasks, its fulfilment plan's first (WP-030 s3). Under the record's key: live. */
export function useRequestTasks(recordId: string) {
  return useQuery({
    queryKey: [...serviceRequestKeys.detail(recordId), 'tasks'] as const,
    queryFn: () =>
      call(
        api.GET('/api/v1/service-requests/{record_id}/tasks', {
          params: { path: { record_id: recordId } },
        }),
      ),
    enabled: recordId !== '',
  });
}

/** Set a task's status with If-Match; the last required plan task done may fulfil it. */
export function useRequestTaskStatus(recordId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ task, status }: { task: RequestTask; status: RequestTask['status'] }) =>
      call(
        api.PATCH('/api/v1/service-requests/{record_id}/tasks/{task_id}', {
          params: {
            path: { record_id: recordId, task_id: task.id },
            header: { 'If-Match': `"${String(task.version)}"` },
          },
          body: { status },
        }),
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.detail(recordId) });
    },
  });
}

/**
 * An e-mailed link without sign-in (D-132): what it would do; never acts. `tenant` is the
 * link's `?t=` slug, for addresses that name no tenant.
 */
export function usePublicPeekActionLink(token: string | undefined, tenant?: string | null) {
  return useQuery({
    queryKey: ['action-links', 'public-peek', token ?? '', tenant ?? ''],
    queryFn: () =>
      call(
        api.POST('/api/v1/public/action-links/peek', {
          body: { token: token ?? '', tenant: tenant ?? null },
        }),
      ),
    enabled: token !== undefined && token !== '',
    retry: false,
    staleTime: Infinity,
    meta: { silent: true }, // the page says why a link does nothing
  });
}

/** Take an e-mailed link's action without sign-in, once (D-132). */
export function usePublicActionLink() {
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      token,
      tenant,
      body,
    }: {
      token: string;
      tenant?: string | null;
      body: Record<string, unknown>;
    }) =>
      call(
        api.POST('/api/v1/public/action-links/use', {
          body: { token, tenant: tenant ?? null, body },
        }),
      ),
  });
}

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** A request saved by an action: the record at once, its lists refetched (Haider E2). */
function useSavedRequest() {
  const queryClient = useQueryClient();
  return (saved: ServiceRequest) => {
    queryClient.setQueryData(serviceRequestKeys.detail(saved.id), saved);
    // A save moves the clocks (an assign, a pause): the SLA panel follows (lane B, #346).
    void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.sla(saved.id) });
    void queryClient.invalidateQueries({ queryKey: [...serviceRequestKeys.all, 'list'] });
  };
}

function useRefetchOnConflict(id: string) {
  const queryClient = useQueryClient();
  return (error: unknown) => {
    if (error instanceof ApiError && error.isConflict) {
      void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.detail(id) });
    }
  };
}

/** The PATCH body of a service request's own fields (the type's schema). */
export type ServiceRequestPatch = Partial<components['schemas']['WorkItemPatch']>;

/**
 * Edit a request's fields in place (R5-UX-13): the same PATCH and If-Match as the form, so the
 * server's field access (ADR-047), rules and history apply.
 */
export function useUpdateServiceRequest(id: string) {
  const saved = useSavedRequest();
  const refetch = useRefetchOnConflict(id);
  const once = useSingleFlight(
    ({ changes, version }: { changes: ServiceRequestPatch; version: number }) =>
      call(
        api.PATCH('/api/v1/service-requests/{record_id}', {
          params: { path: { record_id: id }, header: ifMatch(version) },
          body: { confirm_lose_access: false, ...changes },
        }),
      ),
  );
  return useMutation({
    meta: { silent: true },
    mutationFn: once,
    onSuccess: saved,
    onError: refetch,
  });
}

/** Give a request to a group and a technician (Haider E2); the same rules as an incident's. */
export function useAssignServiceRequest(id: string) {
  const saved = useSavedRequest();
  const refetch = useRefetchOnConflict(id);
  const once = useSingleFlight((change: AssignChange) =>
    call(
      api.POST('/api/v1/service-requests/{record_id}/assign', {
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
    onError: refetch,
  });
}

/** Take a request (make it yours; the group asked for when you are in several). */
export function useTakeServiceRequest(id: string) {
  const saved = useSavedRequest();
  const refetch = useRefetchOnConflict(id);
  const once = useSingleFlight(({ version, groupId }: { version: number; groupId?: string }) =>
    call(
      api.POST('/api/v1/service-requests/{record_id}/take', {
        params: { path: { record_id: id }, header: ifMatch(version) },
        body: groupId === undefined ? undefined : { group_id: groupId },
      }),
    ),
  );
  return useMutation({
    meta: { silent: true },
    mutationFn: once,
    onSuccess: saved,
    onError: refetch,
  });
}

/** Run a request's life cycle move with If-Match (the same input as an incident's, so the
 * status bar and its dialogs are shared: Haider E2). */
export function useServiceRequestAction(id: string) {
  const saved = useSavedRequest();
  const refetch = useRefetchOnConflict(id);
  const once = useSingleFlight((run: ActionRun) => {
    const text = run.reasonText?.trim() ?? '';
    const plain =
      run.reasonCode === undefined &&
      text === '' &&
      run.resolution === undefined &&
      run.closureCode === undefined &&
      run.confirmOpenWork !== true &&
      run.groupId === undefined;
    return call(
      api.POST('/api/v1/service-requests/{record_id}/actions/{action}', {
        params: { path: { record_id: id, action: run.action }, header: ifMatch(run.version) },
        body: plain
          ? undefined
          : {
              reason_code: run.reasonCode ?? null,
              reason_text: text === '' ? null : text,
              confirm_open_work: run.confirmOpenWork === true,
              ...(run.groupId === undefined ? {} : { group_id: run.groupId }),
              ...(run.resolution === undefined ? {} : { resolution: run.resolution }),
              ...(run.closureCode === undefined ? {} : { closure_code: run.closureCode }),
            },
      }),
    );
  });
  return useMutation({
    meta: { silent: true },
    mutationFn: once,
    onSuccess: saved,
    onError: refetch,
  });
}

// WP-046a S6 (REQ-INC-066): stopping mails to an address kept informed, without sign-in. The
// page asks first; only its button stops them (lane B's terms).

/** What a stop link would do (never acts). */
export function usePeekNotifyLink(token: string | undefined, tenant: string | null) {
  return useQuery({
    queryKey: ['notify-links', 'peek', token ?? '', tenant ?? ''],
    queryFn: () =>
      call(
        api.POST('/api/v1/public/notify-links/peek', {
          body: { token: token ?? '', tenant },
        }),
      ),
    enabled: token !== undefined && token !== '',
    retry: false,
    staleTime: Infinity,
    meta: { silent: true }, // the page says why a link does nothing
  });
}

/** Stop the mails, once. */
export function useStopNotifyLink() {
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ token, tenant }: { token: string; tenant: string | null }) =>
      call(api.POST('/api/v1/public/notify-links/stop', { body: { token, tenant } })),
  });
}

// WP-047a S3b (REQ-SR-035): approval delegations.
export type Delegation = components['schemas']['DelegationOut'];
export type DelegationInput = components['schemas']['DelegationIn'];
export type DelegationPatch = components['schemas']['DelegationPatch'];

export const delegationKeys = {
  all: ['approval-delegations'] as const,
  list: (delegatorId: string | undefined) =>
    ['approval-delegations', 'list', delegatorId ?? 'mine'] as const,
};

/** Your delegations (as delegator or delegate), or one person's with the right. */
export function useDelegations(delegatorId?: string) {
  return useQuery({
    queryKey: delegationKeys.list(delegatorId),
    queryFn: () =>
      call(
        api.GET('/api/v1/approval-delegations', {
          params: { query: delegatorId ? { delegator_id: delegatorId } : {} },
        }),
      ),
  });
}

/** Set a delegation; one Idempotency-Key per form. */
export function useCreateDelegation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ body, key }: { body: DelegationInput; key: string }) =>
      call(
        api.POST('/api/v1/approval-delegations', {
          params: { header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: delegationKeys.all });
    },
  });
}

/** End a delegation now (If-Match): what is still pending moves back. */
export function useEndDelegation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.POST('/api/v1/approval-delegations/{delegation_id}/end', {
          params: {
            path: { delegation_id: id },
            header: { 'If-Match': `"${String(version)}"` },
          },
        }),
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: delegationKeys.all });
    },
  });
}
