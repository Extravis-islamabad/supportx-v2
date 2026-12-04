import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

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
export type MonetxLinks = components['schemas']['MonetxLinksOut'];

export const monitoringKeys = {
  all: ['monitoring'] as const,
  connections: ['monitoring', 'connections'] as const,
  policy: (connectionId: string) => ['monitoring', 'policy', connectionId] as const,
  allLinks: ['monitoring', 'links'] as const,
  links: (ciIds: readonly string[], workItemIds: readonly string[]) =>
    ['monitoring', 'links', [...ciIds].sort(), [...workItemIds].sort()] as const,
};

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
    onSettled: () => void queryClient.invalidateQueries({ queryKey: monitoringKeys.connections }),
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
