import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { ApiError } from './errors';
import type { components } from './schema';

// WP-053 S7a (D-194): MonetX connections and each one's problem policy (`monitoring.manage`).
// The page follows `monitoring.connections_changed` on the tenant channel (connections, topology
// runs and policies; no IDs) and refetches.

export type MonitoringConnection = components['schemas']['MonitoringConnectionOut'];
export type ProblemPolicy = components['schemas']['PolicyOut'];
export type ProblemPolicyInput = components['schemas']['PolicyIn'];
export type ProblemPolicyRules = components['schemas']['PolicyRules'];
export type NewWebhookSecret = components['schemas']['WebhookSecretOut'];
export type MonitoringConnectionInput = components['schemas']['MonitoringConnectionIn'];
export type MonitoringConnectionTest = components['schemas']['MonitoringConnectionTestOut'];
export type UnmappedMonitoringGroup = components['schemas']['UnmappedGroupOut'];
export type MonetxLinks = components['schemas']['MonetxLinksOut'];
/** One CI's health from MonetX: `state` is a `monitoring_health.<code>`; `reason` set = unread. */
export type CiHealth = components['schemas']['CiHealthOut'];

export const monitoringKeys = {
  all: ['monitoring'] as const,
  connections: ['monitoring', 'connections'] as const,
  policy: (connectionId: string) => ['monitoring', 'policy', connectionId] as const,
  unmapped: (connectionId: string) => ['monitoring', 'unmapped', connectionId] as const,
  runs: (connectionId: string) => ['monitoring', 'runs', connectionId] as const,
  allLinks: ['monitoring', 'links'] as const,
  links: (ciIds: readonly string[], workItemIds: readonly string[]) =>
    ['monitoring', 'links', [...ciIds].sort(), [...workItemIds].sort()] as const,
  /** Every CI health answer (a prefix: a live health change refreshes them all). */
  health: ['monitoring', 'health'] as const,
  healthOf: (ciIds: readonly string[]) => ['monitoring', 'health', ciIds] as const,
  /** Under `health`: a live health change refreshes a CI's open problems too. */
  problemsOf: (ciId: string) => ['monitoring', 'health', 'problems', ciId] as const,
};

/**
 * REQ-INT-045: MonetX groups this connection has seen (devices and problems) that its site map
 * leaves out, most seen first (at most 200). Refetched with the rest on the tenant signal.
 */
export function useUnmappedMonitoringGroups(connectionId: string) {
  return useQuery({
    queryKey: monitoringKeys.unmapped(connectionId),
    queryFn: () =>
      call(
        api.GET('/api/v1/monitoring/connections/{connection_id}/unmapped-groups', {
          params: { path: { connection_id: connectionId } },
        }),
      ),
  });
}

/** Most IDs of each kind one links request may carry (the API's limit). */
export const MONETX_LINK_IDS_MAX = 200;

/**
 * Links to the same CIs and work items in MonetX (REQ-INT-047): `{cis: {id: url}, work_items:
 * {id: url}}`. An ID the reader may not see, or with no link set, is absent (no dead link).
 * Under `monitoringKeys.all`, so `monitoring.connections_changed` (a template or a mapping
 * changed) refetches it.
 */
export function useMonetxLinks({
  ciIds = [],
  workItemIds = [],
}: {
  ciIds?: readonly string[];
  workItemIds?: readonly string[];
}) {
  const cis = ciIds.slice(0, MONETX_LINK_IDS_MAX);
  const items = workItemIds.slice(0, MONETX_LINK_IDS_MAX);
  return useQuery({
    queryKey: monitoringKeys.links(cis, items),
    queryFn: () =>
      call(
        api.GET('/api/v1/monitoring/links', {
          params: { query: { ci_ids: cis, work_item_ids: items } },
        }),
      ),
    enabled: cis.length > 0 || items.length > 0,
    // A link is an extra: if it can't be read the page simply shows none (AC2), never a toast.
    meta: { silent: true },
  });
}

/** The server's limit of CIs per health read (`HEALTH_IDS_MAX`). */
// 100 IDs keep the query string near 4.4 KB: a reverse proxy in front (nginx's 8 KB default
// header buffer) never answers 414 (lane C's #746 note). The server takes up to 200.
export const HEALTH_BATCH = 100;
/**
 * Health is read again this often while the screen is visible. The server keeps a CI "watched"
 * (re-read every 15 s, a change published on the CI's channels) only 60 s after someone last
 * read it (`WATCH_SECONDS`), so an open screen reads at half that to stay watched.
 */
export const HEALTH_REFRESH_MS = 30_000;

/** CI health for a screen: by CI ID (an unseen CI is absent), and whether MonetX was unreadable. */
export interface CiHealthAnswer {
  byId: ReadonlyMap<string, CiHealth>;
  /** A read failed, or MonetX could not be reached for some CI (it then reads with a reason). */
  unavailable: boolean;
  pending: boolean;
}

const NO_IDS: readonly string[] = [];

function chunks(ids: readonly string[]): string[][] {
  const sorted = [...new Set(ids)].sort();
  const out: string[][] = [];
  for (let at = 0; at < sorted.length; at += HEALTH_BATCH) {
    out.push(sorted.slice(at, at + HEALTH_BATCH));
  }
  return out;
}

function combineHealth(
  results: readonly { data?: { items: CiHealth[] }; isError: boolean; isPending: boolean }[],
): CiHealthAnswer {
  const byId = new Map<string, CiHealth>();
  let unavailable = false;
  for (const result of results) {
    if (result.isError && result.data === undefined) unavailable = true;
    for (const item of result.data?.items ?? []) {
      byId.set(item.ci_id, item);
      if (item.reason != null) unavailable = true;
    }
  }
  return { byId, unavailable, pending: results.some((r) => r.isPending) };
}

/**
 * Health of these CIs from MonetX (REQ-CMDB-012), read-only, in reads of at most 200. Errors
 * are silent: without health the screen still works and says "Health unavailable" itself.
 * Read again every 30 s while visible (see HEALTH_REFRESH_MS); a live `health` change on a CI's
 * channels is the screen's cue to refresh `monitoringKeys.health` sooner.
 */
export function useCiHealth(ciIds: readonly string[], enabled = true): CiHealthAnswer {
  const groups = chunks(enabled ? ciIds : NO_IDS);
  return useQueries({
    queries: groups.map((ids) => ({
      queryKey: monitoringKeys.healthOf(ids),
      queryFn: () =>
        call(api.GET('/api/v1/monitoring/health', { params: { query: { ci_ids: ids } } })),
      meta: { silent: true },
      retry: false,
      refetchInterval: HEALTH_REFRESH_MS,
      // Expanding a map asks for a new set: the chips already shown stay while it loads.
      placeholderData: (previous: { items: CiHealth[] } | undefined) => previous,
    })),
    combine: combineHealth,
  });
}

/** The tenant's MonetX connections (with the webhook address and whether a secret is set). */
export function useMonitoringConnections(enabled = true) {
  return useQuery({
    queryKey: monitoringKeys.connections,
    queryFn: () => call(api.GET('/api/v1/monitoring/connections')),
    enabled,
  });
}

/** A connection's problem policy, or null when it has none. */
export function useProblemPolicy(connectionId: string | undefined) {
  return useQuery({
    queryKey: monitoringKeys.policy(connectionId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/monitoring/connections/{connection_id}/policy', {
          params: { path: { connection_id: connectionId ?? '' } },
        }),
      ),
    enabled: connectionId !== undefined,
  });
}

/** Add the policy (`version` null, with an Idempotency-Key) or change it (If-Match). */
export function useSaveProblemPolicy() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      connectionId,
      body,
      version,
      key,
    }: {
      connectionId: string;
      body: ProblemPolicyInput;
      version: number | null;
      key: string;
    }) => {
      const path = { connection_id: connectionId };
      return version === null
        ? call(
            api.POST('/api/v1/monitoring/connections/{connection_id}/policy', {
              params: { path, header: { 'Idempotency-Key': key } },
              body,
            }),
          )
        : call(
            api.PUT('/api/v1/monitoring/connections/{connection_id}/policy', {
              params: { path, header: { 'If-Match': `"${String(version)}"` } },
              body,
            }),
          );
    },
    onSuccess: (_data, { connectionId }) =>
      void queryClient.invalidateQueries({ queryKey: monitoringKeys.policy(connectionId) }),
    onError: (error: unknown, { connectionId }) => {
      if (error instanceof ApiError && error.isConflict) {
        void queryClient.invalidateQueries({ queryKey: monitoringKeys.policy(connectionId) });
      }
    },
  });
}

/** A new webhook signing secret, shown once (asks for a recent sign-in; If-Match). */
export function useRotateWebhookSecret() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ connectionId, version }: { connectionId: string; version: number }) =>
      call(
        api.POST('/api/v1/monitoring/connections/{connection_id}/webhook-secret', {
          params: {
            path: { connection_id: connectionId },
            header: { 'If-Match': `"${String(version)}"` },
          },
        }),
      ),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: monitoringKeys.connections }),
  });
}

/** Add a connection (Idempotency-Key). The token is write-only: it never comes back. */
export function useCreateMonitoringConnection() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: MonitoringConnectionInput; key: string }) =>
      call(
        api.POST('/api/v1/monitoring/connections', {
          params: { header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: monitoringKeys.connections }),
  });
}

/** Change a connection (If-Match). Leave `token` out to keep the current one. */
export function useUpdateMonitoringConnection() {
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
      body: MonitoringConnectionInput;
    }) =>
      call(
        api.PUT('/api/v1/monitoring/connections/{connection_id}', {
          params: {
            path: { connection_id: id },
            header: { 'If-Match': `"${String(version)}"` },
          },
          body,
        }),
      ),
    onSettled: (_data, _error, { id }) => {
      void queryClient.invalidateQueries({ queryKey: monitoringKeys.connections });
      // A changed site map changes which groups are unmapped (REQ-INT-045).
      void queryClient.invalidateQueries({ queryKey: monitoringKeys.unmapped(id) });
    },
  });
}

/** One read of MonetX: ok, or a labelled reason code (`monitoring_reason.<code>`). */
export function useTestMonitoringConnection() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (id: string) =>
      call(
        api.GET('/api/v1/monitoring/connections/{connection_id}/test', {
          params: { path: { connection_id: id } },
        }),
      ),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: monitoringKeys.connections }),
  });
}

export type TopologyRun = components['schemas']['TopologyRunOut'];

/** A connection's latest topology imports, newest first (REQ-CMDB-013; monitoring.manage). */
export function useTopologyRuns(connectionId: string, enabled = true) {
  return useQuery({
    queryKey: monitoringKeys.runs(connectionId),
    queryFn: () =>
      call(
        api.GET('/api/v1/monitoring/connections/{connection_id}/runs', {
          params: { path: { connection_id: connectionId } },
        }),
      ),
    enabled,
  });
}

/** Import the topology now: it starts within a minute (a waiting run is returned instead). */
export function useImportTopologyNow() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (connectionId: string) =>
      call(
        api.POST('/api/v1/monitoring/connections/{connection_id}/runs', {
          params: { path: { connection_id: connectionId } },
        }),
      ),
    onSuccess: (_run, connectionId) =>
      void queryClient.invalidateQueries({ queryKey: monitoringKeys.runs(connectionId) }),
  });
}

export type CiProblems = components['schemas']['CiProblemsOut'];

/** A CI's open MonetX problems, read-only (REQ-CMDB-012); titles read live, never stored. */
export function useCiProblems(ciId: string, enabled = true) {
  return useQuery({
    queryKey: monitoringKeys.problemsOf(ciId),
    queryFn: () =>
      call(api.GET('/api/v1/monitoring/health/problems', { params: { query: { ci_id: ciId } } })),
    enabled,
    // A side panel: MonetX's trouble is said in the panel, never a toast over the page.
    meta: { silent: true },
  });
}
