import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { ApiError } from './errors';
import type { components } from './schema';

// REQ-RUL-026: a configuration object's versions, one against today's, and a restore. The keys
// sit under each kind's own prefix, so the realtime refresh that keeps the object live keeps its
// history live too (a restore, or anyone's save, shows at once).

export type ConfigKind =
  'business_rule' | 'trigger' | 'routing_rule' | 'notification_rule' | 'sla_policy';
export type ConfigHistory = components['schemas']['ConfigHistoryOut'];
export type ConfigVersion = components['schemas']['ConfigVersionOut'];
export type ConfigVersionDetail = components['schemas']['ConfigVersionDetailOut'];

function ifMatch(version: number) {
  return { 'If-Match': `"${String(version)}"` };
}

const PREFIX: Record<ConfigKind, readonly string[]> = {
  business_rule: ['automation', 'history', 'business_rule'],
  trigger: ['automation', 'history', 'trigger'],
  routing_rule: ['automation', 'history', 'routing_rule'],
  notification_rule: ['notifications', 'history', 'rule'],
  sla_policy: ['sla', 'history', 'policy'],
};

export const configHistoryKeys = {
  list: (kind: ConfigKind, id: string) => [...PREFIX[kind], id] as const,
  version: (kind: ConfigKind, id: string, version: number) =>
    [...PREFIX[kind], id, version] as const,
};

function fetchHistory(kind: ConfigKind, id: string) {
  switch (kind) {
    case 'business_rule':
      return call(
        api.GET('/api/v1/automation/rules/{rule_id}/history', {
          params: { path: { rule_id: id } },
        }),
      );
    case 'trigger':
      return call(
        api.GET('/api/v1/automation/triggers/{trigger_id}/history', {
          params: { path: { trigger_id: id } },
        }),
      );
    case 'routing_rule':
      return call(
        api.GET('/api/v1/automation/routing/{rule_id}/history', {
          params: { path: { rule_id: id } },
        }),
      );
    case 'notification_rule':
      return call(
        api.GET('/api/v1/notifications/rules/{event_code}/history', {
          params: { path: { event_code: id } },
        }),
      );
    case 'sla_policy':
      return call(
        api.GET('/api/v1/sla/policies/{policy_id}/history', {
          params: { path: { policy_id: id } },
        }),
      );
  }
}

function fetchVersion(kind: ConfigKind, id: string, version: number) {
  switch (kind) {
    case 'business_rule':
      return call(
        api.GET('/api/v1/automation/rules/{rule_id}/history/{version}', {
          params: { path: { rule_id: id, version } },
        }),
      );
    case 'trigger':
      return call(
        api.GET('/api/v1/automation/triggers/{trigger_id}/history/{version}', {
          params: { path: { trigger_id: id, version } },
        }),
      );
    case 'routing_rule':
      return call(
        api.GET('/api/v1/automation/routing/{rule_id}/history/{version}', {
          params: { path: { rule_id: id, version } },
        }),
      );
    case 'notification_rule':
      return call(
        api.GET('/api/v1/notifications/rules/{event_code}/history/{version}', {
          params: { path: { event_code: id, version } },
        }),
      );
    case 'sla_policy':
      return call(
        api.GET('/api/v1/sla/policies/{policy_id}/history/{version}', {
          params: { path: { policy_id: id, version } },
        }),
      );
  }
}

async function restore(kind: ConfigKind, id: string, version: number, current: number) {
  const header = ifMatch(current);
  switch (kind) {
    case 'business_rule':
      await call(
        api.POST('/api/v1/automation/rules/{rule_id}/history/{version}/restore', {
          params: { path: { rule_id: id, version }, header },
        }),
      );
      return;
    case 'trigger':
      await call(
        api.POST('/api/v1/automation/triggers/{trigger_id}/history/{version}/restore', {
          params: { path: { trigger_id: id, version }, header },
        }),
      );
      return;
    case 'routing_rule':
      await call(
        api.POST('/api/v1/automation/routing/{rule_id}/history/{version}/restore', {
          params: { path: { rule_id: id, version }, header },
        }),
      );
      return;
    case 'notification_rule':
      await call(
        api.POST('/api/v1/notifications/rules/{event_code}/history/{version}/restore', {
          params: { path: { event_code: id, version }, header },
        }),
      );
      return;
    case 'sla_policy':
      await call(
        api.POST('/api/v1/sla/policies/{policy_id}/history/{version}/restore', {
          params: { path: { policy_id: id, version }, header },
        }),
      );
      return;
  }
}

/** An object's versions, newest first (only while `id` is set: the drawer is open). */
export function useConfigHistory(kind: ConfigKind, id: string | null) {
  return useQuery({
    queryKey: configHistoryKeys.list(kind, id ?? ''),
    queryFn: () => fetchHistory(kind, id ?? ''),
    enabled: id !== null,
  });
}

/** One version's content and its differences from today's. */
export function useConfigVersion(kind: ConfigKind, id: string | null, version: number | null) {
  return useQuery({
    queryKey: configHistoryKeys.version(kind, id ?? '', version ?? -1),
    queryFn: () => fetchVersion(kind, id ?? '', version ?? -1),
    enabled: id !== null && version !== null,
  });
}

/** Bring a version back (If-Match: today's version); the object and its history refresh. */
export function useRestoreConfigVersion(kind: ConfigKind) {
  const queryClient = useQueryClient();
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: [PREFIX[kind][0]] });
  };
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version, current }: { id: string; version: number; current: number }) =>
      restore(kind, id, version, current),
    onSuccess: refresh,
    onError: (error: unknown) => {
      if (error instanceof ApiError && error.isConflict) refresh();
    },
  });
}
