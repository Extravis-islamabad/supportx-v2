import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

export type SlaCalendar = components['schemas']['SlaCalendarOut'];
export type SlaCalendarIn = components['schemas']['SlaCalendarIn'];
export type SlaCalendarPatch = components['schemas']['SlaCalendarPatch'];
export type SlaWorkingPeriod = components['schemas']['SlaWorkingPeriod'];
export type SlaWeekPreset = components['schemas']['WeekPreset'];
export type SlaHolidayList = components['schemas']['SlaHolidayListOut'];
export type SlaHolidayListIn = components['schemas']['SlaHolidayListIn'];
export type SlaHolidayListPatch = components['schemas']['SlaHolidayListPatch'];
export type SlaHoliday = components['schemas']['SlaHolidayOut'];
export type SlaHolidayIn = components['schemas']['SlaHolidayIn'];
export type SlaHolidayPatch = components['schemas']['SlaHolidayPatch'];
export type SlaHolidayPart = components['schemas']['HolidayPart'];
export type SlaHolidayImport = components['schemas']['SlaHolidayImportOut'];
export type SlaSpecialHours = components['schemas']['SlaSpecialHoursOut'];
export type SlaSpecialHoursIn = components['schemas']['SlaSpecialHoursIn'];
export type SlaSpecialHoursPatch = components['schemas']['SlaSpecialHoursPatch'];
export type SlaPolicy = components['schemas']['SlaPolicyOut'];
export type SlaPolicyIn = components['schemas']['SlaPolicyIn'];
export type SlaPolicyPatch = components['schemas']['SlaPolicyPatch'];
export type SlaTargetRow = components['schemas']['SlaTargetRow'];
export type SlaLevel = components['schemas']['SlaLevelIn'];
export type SlaLevelOut = components['schemas']['SlaLevelOut'];
export type SlaSettings = components['schemas']['SlaSettingsOut'];
export type SlaSettingsPatch = components['schemas']['SlaSettingsPatch'];

function ifMatch(version: number) {
  return { 'If-Match': `"${String(version)}"` };
}

/** `key`: the form's Idempotency-Key, the same for a retried save (module template §8). */
function idempotent(key: string) {
  return { 'Idempotency-Key': key };
}

/**
 * Working calendars (WP-025): around the clock and the default operating hours first. Kept live
 * by the `sla.setup.changed` tenant message (ConsoleLayout), like every SLA set-up screen.
 */
export function useSlaCalendars(enabled = true) {
  return useQuery({
    queryKey: queryKeys.sla.calendars,
    queryFn: () => call(api.GET('/api/v1/sla/calendars')),
    enabled,
  });
}

/** Holiday lists with their counts and the calendars that use them. */
export function useSlaHolidayLists(enabled = true) {
  return useQuery({
    queryKey: queryKeys.sla.holidayLists,
    queryFn: () => call(api.GET('/api/v1/sla/holiday-lists')),
    enabled,
  });
}

/** The holidays of one list that touch `year`. */
export function useSlaHolidays(listId: string | null, year: number) {
  return useQuery({
    queryKey: queryKeys.sla.holidays(listId ?? '', year),
    queryFn: () =>
      call(
        api.GET('/api/v1/sla/holiday-lists/{list_id}/holidays', {
          params: { path: { list_id: listId ?? '' }, query: { year } },
        }),
      ),
    enabled: listId !== null,
  });
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.sla.all });
    // Sites and groups show the calendar they name.
    void queryClient.invalidateQueries({ queryKey: queryKeys.access.all });
    void queryClient.invalidateQueries({ queryKey: queryKeys.organization.all });
  };
}

/**
 * Add, change and delete calendars. Changes carry the version the editor started from (If-Match),
 * so a save made elsewhere meanwhile answers 409. Errors are shown by the editor itself.
 */
export function useSlaCalendarChange() {
  const refresh = useRefresh();
  const create = useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: SlaCalendarIn; key: string }) =>
      call(api.POST('/api/v1/sla/calendars', { body, params: { header: idempotent(key) } })),
    onSuccess: refresh,
  });
  const update = useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version, body }: { id: string; version: number; body: SlaCalendarPatch }) =>
      call(
        api.PATCH('/api/v1/sla/calendars/{calendar_id}', {
          params: { path: { calendar_id: id }, header: ifMatch(version) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
  const remove = useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/sla/calendars/{calendar_id}', {
          params: { path: { calendar_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: refresh,
  });
  return { create, update, remove };
}

/** Add, rename and delete holiday lists. */
export function useSlaHolidayListChange() {
  const refresh = useRefresh();
  const create = useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: SlaHolidayListIn; key: string }) =>
      call(api.POST('/api/v1/sla/holiday-lists', { body, params: { header: idempotent(key) } })),
    onSuccess: refresh,
  });
  const update = useMutation({
    meta: { silent: true },
    mutationFn: ({
      id,
      version,
      body,
    }: {
      id: string;
      version: number;
      body: SlaHolidayListPatch;
    }) =>
      call(
        api.PATCH('/api/v1/sla/holiday-lists/{list_id}', {
          params: { path: { list_id: id }, header: ifMatch(version) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
  const remove = useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/sla/holiday-lists/{list_id}', {
          params: { path: { list_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: refresh,
  });
  return { create, update, remove };
}

/** Add, change and remove holidays of one list; import an iCalendar file; copy a year. */
export function useSlaHolidayChange(listId: string) {
  const refresh = useRefresh();
  const path = { list_id: listId };
  const create = useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: SlaHolidayIn; key: string }) =>
      call(
        api.POST('/api/v1/sla/holiday-lists/{list_id}/holidays', {
          params: { path, header: idempotent(key) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
  const update = useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version, body }: { id: string; version: number; body: SlaHolidayPatch }) =>
      call(
        api.PATCH('/api/v1/sla/holiday-lists/{list_id}/holidays/{holiday_id}', {
          params: { path: { ...path, holiday_id: id }, header: ifMatch(version) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
  const remove = useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/sla/holiday-lists/{list_id}/holidays/{holiday_id}', {
          params: { path: { ...path, holiday_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: refresh,
  });
  const importFile = useMutation({
    meta: { silent: true },
    mutationFn: ({ file, key }: { file: File; key: string }) =>
      call(
        api.POST('/api/v1/sla/holiday-lists/{list_id}/import', {
          params: { path, header: idempotent(key) },
          // The raw file is the body (no multipart), like the people import (WP-021).
          body: file as unknown as never,
          bodySerializer: (body: unknown) => body as BodyInit,
          headers: { 'Content-Type': 'text/calendar' },
        }),
      ),
    onSuccess: refresh,
  });
  const copyYear = useMutation({
    meta: { silent: true },
    mutationFn: ({ year, key }: { year: number; key: string }) =>
      call(
        api.POST('/api/v1/sla/holiday-lists/{list_id}/copy-year', {
          params: { path, header: idempotent(key) },
          body: { year },
        }),
      ),
    onSuccess: refresh,
  });
  return { create, update, remove, importFile, copyYear };
}

/** Special hours for date ranges of one calendar (Ramadan, a Friday prayer break). */
export function useSlaSpecialHoursChange(calendarId: string) {
  const refresh = useRefresh();
  const path = { calendar_id: calendarId };
  const create = useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: SlaSpecialHoursIn; key: string }) =>
      call(
        api.POST('/api/v1/sla/calendars/{calendar_id}/special-hours', {
          params: { path, header: idempotent(key) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
  const update = useMutation({
    meta: { silent: true },
    mutationFn: ({
      id,
      version,
      body,
    }: {
      id: string;
      version: number;
      body: SlaSpecialHoursPatch;
    }) =>
      call(
        api.PATCH('/api/v1/sla/calendars/{calendar_id}/special-hours/{special_id}', {
          params: { path: { ...path, special_id: id }, header: ifMatch(version) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
  const remove = useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/sla/calendars/{calendar_id}/special-hours/{special_id}', {
          params: { path: { ...path, special_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: refresh,
  });
  return { create, update, remove };
}

/** A record type's policies in order, the default one last (WP-025 session 2). Live like the
 * rest of the SLA set-up (`sla.setup.changed`). */
export function useSlaPolicies(recordType: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.sla.policies(recordType),
    queryFn: () =>
      call(
        api.GET('/api/v1/sla/record-types/{record_type}/policies', {
          params: { path: { record_type: recordType } },
        }),
      ),
    enabled,
  });
}

/** Add, change, delete and reorder policies; errors are shown by the editor itself. */
export function useSlaPolicyChange(recordType: string) {
  const refresh = useRefresh();
  const create = useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: SlaPolicyIn; key: string }) =>
      call(
        api.POST('/api/v1/sla/record-types/{record_type}/policies', {
          body,
          params: { path: { record_type: recordType }, header: idempotent(key) },
        }),
      ),
    onSuccess: refresh,
  });
  const update = useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version, body }: { id: string; version: number; body: SlaPolicyPatch }) =>
      call(
        api.PATCH('/api/v1/sla/policies/{policy_id}', {
          params: { path: { policy_id: id }, header: ifMatch(version) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
  const remove = useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/sla/policies/{policy_id}', {
          params: { path: { policy_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: refresh,
  });
  const reorder = useMutation({
    meta: { silent: true },
    mutationFn: (policyIds: string[]) =>
      call(
        api.PUT('/api/v1/sla/record-types/{record_type}/policies/order', {
          params: { path: { record_type: recordType } },
          body: { policy_ids: policyIds },
        }),
      ),
    onSuccess: refresh,
  });
  return { create, update, remove, reorder };
}

/** A record type's SLA settings: warning point, priority-change and reopen rules. */
export function useSlaSettings(recordType: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.sla.settings(recordType),
    queryFn: () =>
      call(
        api.GET('/api/v1/sla/record-types/{record_type}/settings', {
          params: { path: { record_type: recordType } },
        }),
      ),
    enabled,
  });
}

export function useSlaSettingsChange(recordType: string) {
  const refresh = useRefresh();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ version, body }: { version: number; body: SlaSettingsPatch }) =>
      call(
        api.PATCH('/api/v1/sla/record-types/{record_type}/settings', {
          params: { path: { record_type: recordType }, header: ifMatch(version) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
}

/** How many records have an open target on a calendar (REQ-SLA-010 AC3), shown before saving. */
export function useSlaCalendarOpenRecords(calendarId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.sla.openRecords(calendarId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/sla/calendars/{calendar_id}/open-records', {
          params: { path: { calendar_id: calendarId ?? '' } },
        }),
      ),
    enabled: calendarId !== undefined,
    meta: { silent: true },
  });
}

// --- WP-048a S1: breach reasons (REQ-SLA-021), the escalation-message switch (REQ-SLA-026),
// a site's policies mode (REQ-SLA-007).

export type SlaBreachReason = components['schemas']['SlaBreachReasonOut'];
export type SlaTenantSettings = components['schemas']['SlaTenantSettingsOut'];
export type SlaTenantSettingsPatch = components['schemas']['SlaTenantSettingsPatch'];
export type SlaSiteMode = components['schemas']['SlaSiteModeOut'];
export type SlaSiteModeCode = SlaSiteMode['mode'];

export function useSlaBreachReasons(enabled = true) {
  return useQuery({
    queryKey: queryKeys.sla.breachReasons,
    queryFn: () => call(api.GET('/api/v1/sla/breach-reasons')),
    enabled,
  });
}

export function useSlaBreachReasonAdd() {
  const refresh = useRefresh();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ labels, key }: { labels: Record<string, string>; key: string }) =>
      call(
        api.POST('/api/v1/sla/breach-reasons', {
          params: { header: { 'Idempotency-Key': key } },
          body: { labels, enabled: true },
        }),
      ),
    onSuccess: refresh,
  });
}

export function useSlaBreachReasonChange() {
  const refresh = useRefresh();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      id,
      version,
      body,
    }: {
      id: string;
      version: number;
      body: components['schemas']['SlaBreachReasonPatch'];
    }) =>
      call(
        api.PATCH('/api/v1/sla/breach-reasons/{reason_id}', {
          params: { path: { reason_id: id }, header: ifMatch(version) },
          body,
        }),
      ),
    onSuccess: refresh,
  });
}

/** `silent`: the every-page banner only adapts to the settings, so a failed read shows no toast. */
export function useSlaTenantSettings(enabled = true, silent = false) {
  return useQuery({
    meta: silent ? { silent: true } : undefined,
    queryKey: queryKeys.sla.tenantSettings,
    queryFn: () => call(api.GET('/api/v1/sla/settings')),
    enabled,
  });
}

export function useSlaTenantSettingsChange() {
  const refresh = useRefresh();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ version, body }: { version: number; body: SlaTenantSettingsPatch }) =>
      call(api.PATCH('/api/v1/sla/settings', { params: { header: ifMatch(version) }, body })),
    onSuccess: refresh,
  });
}

export function useSlaSiteMode(siteId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.sla.site(siteId ?? ''),
    queryFn: () =>
      call(api.GET('/api/v1/sla/sites/{site_id}', { params: { path: { site_id: siteId ?? '' } } })),
    enabled: siteId !== undefined,
  });
}

export function useSlaSiteModeChange(siteId: string) {
  const refresh = useRefresh();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ version, mode }: { version: number; mode: SlaSiteModeCode }) =>
      call(
        api.PUT('/api/v1/sla/sites/{site_id}', {
          params: { path: { site_id: siteId }, header: ifMatch(version) },
          body: { mode },
        }),
      ),
    onSuccess: refresh,
  });
}

/** Say why a record's SLA was breached (REQ-SLA-021), then the caller retries its resolve. */
export function useGiveBreachReason(
  base: 'incidents' | 'service-requests' | 'problems' | 'changes',
) {
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ recordId, reasonId }: { recordId: string; reasonId: string }) => {
      const params = { path: { record_id: recordId } };
      const body = { reason_id: reasonId };
      if (base === 'incidents') {
        return call(api.PUT('/api/v1/incidents/{record_id}/sla/breach-reason', { params, body }));
      }
      if (base === 'service-requests') {
        return call(
          api.PUT('/api/v1/service-requests/{record_id}/sla/breach-reason', { params, body }),
        );
      }
      if (base === 'problems') {
        return call(api.PUT('/api/v1/problems/{record_id}/sla/breach-reason', { params, body }));
      }
      return call(api.PUT('/api/v1/changes/{record_id}/sla/breach-reason', { params, body }));
    },
  });
}

// --- re-applying a policy (WP-048a S2; REQ-SLA-031) -----------------------------------------

export type SlaReapplyJob = components['schemas']['SlaReapplyJobOut'];
/** The live message of a re-apply job, on the admin's own channel (IDs only). */
export const SLA_REAPPLY_CHANGED = 'sla.reapply.changed';

/** Re-apply a policy's current version to its open records on older ones (a background job). */
export function useSlaReapply(recordType: string) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ key, policyId }: { key: string; policyId: string }) =>
      call(
        api.POST('/api/v1/sla/record-types/{record_type}/policies/{policy_id}/reapply', {
          params: {
            path: { record_type: recordType, policy_id: policyId },
            header: { 'Idempotency-Key': key },
          },
          body: {},
        }),
      ),
    onSuccess: (job) => {
      // Shown at once, then read again: a fast job may have moved on before the screen listens.
      queryClient.setQueryData(queryKeys.sla.reapplyJob(job.id), job);
      void queryClient.invalidateQueries({ queryKey: queryKeys.sla.reapplyJob(job.id) });
    },
  });
}

/** One re-apply job's counts (refetched on its live message). */
export function useSlaReapplyJob(id: string | undefined) {
  return useQuery({
    queryKey: queryKeys.sla.reapplyJob(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/sla/reapply-jobs/{job_id}', { params: { path: { job_id: id ?? '' } } }),
      ),
    enabled: id !== undefined,
  });
}

/**
 * How many open records a re-apply would move now (QA 12-08, F3): shown in the confirmation,
 * fetched each time it opens (never a stale count), and nothing runs.
 */
export function useSlaReapplyCount(recordType: string, policyId: string, enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.sla.reapplyCount(recordType, policyId),
    queryFn: () =>
      call(
        api.GET('/api/v1/sla/record-types/{record_type}/policies/{policy_id}/reapply-count', {
          params: { path: { record_type: recordType, policy_id: policyId } },
        }),
      ),
    enabled,
    staleTime: 0,
    gcTime: 0,
  });
}

// REQ-SLA-032: test which SLA would apply; the same choice a save makes, nothing saved.
export type SlaPolicyTest = components['schemas']['SlaPolicyTestOut'];
export type SlaPolicyTestInput = components['schemas']['SlaPolicyTestIn'];

/** What a save at the start would do, for an existing record or sample values. */
export function useTestSlaPolicy(recordType: string) {
  return useMutation({
    meta: { silent: true },
    gcTime: 0,
    mutationFn: (body: SlaPolicyTestInput) =>
      call(
        api.POST('/api/v1/sla/record-types/{record_type}/policies/test', {
          params: { path: { record_type: recordType } },
          body,
        }),
      ),
  });
}
