import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { ApiError } from './errors';
import { queryKeys } from './keys';
import type { components } from './schema';

// WP-037: the tenant's AI settings (Admin › AI). Every AI feature reads them to know whether it
// may show; a change reaches every screen live (`ai.settings_changed`).

export type AiSettings = components['schemas']['AiSettingsOut'];
export type AiSettingsInput = components['schemas']['AiSettingsPatch'];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** A stale change: fetch the saved version, so the conflict dialog can compare. */
function onConflict(refresh: () => void) {
  return (error: unknown) => {
    if (error instanceof ApiError && error.isConflict) refresh();
  };
}

/**
 * The AI switches, the features with their state, and the model. `silent`: for screens that
 * only hide an AI feature when the settings cannot be read (no toast).
 */
export function useAiSettings(enabled = true, silent = false) {
  return useQuery({
    meta: silent ? { silent: true } : undefined,
    queryKey: queryKeys.ai.settings,
    queryFn: () => call(api.GET('/api/v1/ai/settings')),
    enabled,
  });
}

/** Change the AI settings (If-Match); refusals come back by field. */
export function useSaveAiSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ body, version }: { body: AiSettingsInput; version: number }) =>
      call(api.PATCH('/api/v1/ai/settings', { params: { header: ifMatch(version) }, body })),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.ai.settings, saved);
    },
    onError: onConflict(
      () => void queryClient.invalidateQueries({ queryKey: queryKeys.ai.settings }),
    ),
  });
}

// WP-038: a record's conversation summary (REQ-INC-137). Made on request through the gateway;
// a newer reply or note marks it stale (`ai.summary_changed` on the record channel).

export type AiSummary = components['schemas']['SummaryOut'];
export type SummaryRecordType = 'incident';

/** The record's latest summary at your level, or `summary: null` when none was made yet. */
export function useAiSummary(recordType: SummaryRecordType, id: string, enabled = true) {
  return useQuery({
    meta: { silent: true }, // an optional card: it hides or shows its own state, never a toast
    queryKey: queryKeys.ai.summary(recordType, id),
    queryFn: () =>
      call(
        api.GET('/api/v1/ai/summaries/{record_type}/{record_id}', {
          params: { path: { record_type: recordType, record_id: id } },
        }),
      ),
    enabled: enabled && id !== '',
  });
}

/** Summarise the conversation now; the answer replaces the stored one. */
export function useRefreshAiSummary(recordType: SummaryRecordType, id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      call(
        api.POST('/api/v1/ai/summaries/{record_type}/{record_id}/refresh', {
          params: { path: { record_type: recordType, record_id: id } },
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.ai.summary(recordType, id), saved);
    },
  });
}

// WP-038: writing help in the reply and note editors (REQ-INC-136). The answer goes to a
// review panel only; what the person did with it is recorded (REQ-AI-031).

export type WritingRequest = components['schemas']['WritingIn'];
/** A suggested text. `external` is null when the answer did not say where its model runs (an
 * older server mid-update): the screen then names no place rather than guess (REQ-AI-013). */
export type WritingAnswer = Omit<components['schemas']['WritingOut'], 'external'> & {
  external: boolean | null;
};
export type AiOutcome = 'accepted' | 'edited' | 'discarded' | 'ignored';

/** A draft from an instruction, or the person's text improved. */
export function useWritingHelp(recordType: SummaryRecordType, id: string) {
  return useMutation({
    meta: { silent: true }, // the panel shows the refusal or failure itself
    mutationFn: (body: WritingRequest) =>
      call(
        api.POST('/api/v1/ai/writing/{record_type}/{record_id}', {
          params: { path: { record_type: recordType, record_id: id } },
          body,
        }),
      ),
  });
}

/** What the person did with an AI answer: kept, edited or thrown away. */
export function useAiOutcome() {
  return useMutation({
    meta: { silent: true }, // usage reporting only: never in the person's way
    mutationFn: ({
      callId,
      outcome,
      editRatio,
    }: {
      callId: string;
      outcome: AiOutcome;
      /** Edited: how much of the answer changed, in % (REQ-AI-034 AC2). */
      editRatio?: number;
    }) =>
      call(
        api.POST('/api/v1/ai/calls/{call_id}/outcome', {
          params: { path: { call_id: callId } },
          body: editRatio === undefined ? { outcome } : { outcome, edit_ratio: editRatio },
        }),
      ),
  });
}

// WP-059a S2b (REQ-AI-019): the tenant's own masking patterns and the masking report.

export type MaskPattern = components['schemas']['MaskPatternOut'];
export type MaskReportRow = components['schemas']['MaskReportRowOut'];

export function useMaskPatterns(enabled = true) {
  return useQuery({
    queryKey: queryKeys.ai.maskPatterns,
    queryFn: () => call(api.GET('/api/v1/ai/mask-patterns')),
    enabled,
  });
}

/** Add a pattern (one Idempotency-Key per form); refusals come back by field. */
export function useAddMaskPattern() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (body: { name: string; pattern: string }) =>
      call(
        api.POST('/api/v1/ai/mask-patterns', {
          params: { header: { 'Idempotency-Key': crypto.randomUUID() } },
          body: { ...body, enabled: true },
        }),
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: queryKeys.ai.maskPatterns }),
  });
}

/** Switch a pattern on or off (If-Match). */
export function useToggleMaskPattern() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ pattern, enabled }: { pattern: MaskPattern; enabled: boolean }) =>
      call(
        api.PATCH('/api/v1/ai/mask-patterns/{pattern_id}', {
          params: { path: { pattern_id: pattern.id }, header: ifMatch(pattern.version) },
          body: { enabled },
        }),
      ),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: queryKeys.ai.maskPatterns }),
  });
}

/** Remove a pattern (If-Match). */
export function useRemoveMaskPattern() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (pattern: MaskPattern) =>
      call(
        api.DELETE('/api/v1/ai/mask-patterns/{pattern_id}', {
          params: { path: { pattern_id: pattern.id }, header: ifMatch(pattern.version) },
        }),
      ),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: queryKeys.ai.maskPatterns }),
  });
}

/** What a pattern would mask in sample text; nothing is stored. */
export function useTryMaskPattern() {
  return useMutation({
    meta: { silent: true },
    mutationFn: (body: { pattern: string; sample: string }) =>
      call(api.POST('/api/v1/ai/mask-patterns/try', { body })),
  });
}

/** Counts of masked values by day, feature and kind, never the values (REQ-AI-019 AC2). */
export function useMaskingReport(days: number, enabled = true) {
  return useQuery({
    queryKey: queryKeys.ai.maskingReport(days),
    queryFn: () => call(api.GET('/api/v1/ai/masking-report', { params: { query: { days } } })),
    enabled,
  });
}

// WP-059a S4 (REQ-AI-033): the AI call log, for `ai.view_logs` holders. Opening one entry is
// audited on the server (who and when), so the detail is read only when the person opens it.

export type AiCall = components['schemas']['AiCallOut'];
export type AiCallStatus = 'ok' | 'failed' | 'refused';

export interface AiCallFilters {
  feature?: string;
  status?: AiCallStatus;
  outcome?: string;
  limit: number;
}

/** The chosen filters in the shared filter language (each an exact match), or none. */
function callFilter(filters: AiCallFilters): { filter?: string } {
  const terms = (['feature', 'status', 'outcome'] as const)
    .filter((field) => filters[field] !== undefined && filters[field] !== '')
    .map((field) => ({ field, op: 'eq', value: filters[field] }));
  return terms.length > 0 ? { filter: JSON.stringify({ and: terms }) } : {};
}

/** One page of the log, newest first; more rows by raising `limit`. */
export function useAiCalls(filters: AiCallFilters, enabled = true) {
  return useQuery({
    queryKey: queryKeys.ai.callList(filters),
    queryFn: () =>
      call(
        api.GET('/api/v1/ai/calls', {
          params: { query: { limit: filters.limit, ...callFilter(filters) } },
        }),
      ),
    enabled,
  });
}

/** One entry, when opened (each opening is audited). */
export function useAiCall(id: string | null) {
  return useQuery({
    queryKey: queryKeys.ai.call(id ?? ''),
    queryFn: () =>
      call(api.GET('/api/v1/ai/calls/{call_id}', { params: { path: { call_id: id ?? '' } } })),
    enabled: id !== null,
    staleTime: Infinity, // one audited read per opening, never a background refetch
  });
}
