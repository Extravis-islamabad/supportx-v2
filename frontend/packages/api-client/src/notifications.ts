import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// Notifications (WP-023): the centre (your own entries), your preferences, the rules per event
// (admins), the mail-waiting status (admins) and a record's delivery log (staff). Live updates
// arrive on your personal channel (`notifications.created`, `notifications.read`,
// `notifications.preferences_changed`) and on the record's channel
// (`notifications.delivery_recorded`); `useNotificationsLive` in the console applies them.
export type NotificationEntry = components['schemas']['NotificationOut'];
export type NotificationCentre = components['schemas']['NotificationCentreOut'];
export type NotificationPreferences = components['schemas']['NotificationPreferencesOut'];
export type NotificationChoice = components['schemas']['NotificationChoiceOut'];
export type NotificationCategory = components['schemas']['NotificationCategory'];
export type NotificationChannel = components['schemas']['NotificationChannel'];
export type NotificationRule = components['schemas']['NotificationRuleOut'];
export type NotificationRuleInput = components['schemas']['NotificationRuleIn'];
export type NotificationCondition = components['schemas']['NotificationCondition'];
export type NotificationTemplateSummary = components['schemas']['NotificationTemplateSummaryOut'];
export type NotificationTemplate = components['schemas']['NotificationTemplateOut'];
export type NotificationTemplateTexts = components['schemas']['NotificationTemplateTexts'];
export type NotificationTemplateVersion = components['schemas']['NotificationTemplateVersionOut'];
export type NotificationLayout = components['schemas']['NotificationLayoutOut'];
export type NotificationStatus = components['schemas']['NotificationStatusOut'];
export type NotificationDelivery = components['schemas']['NotificationDeliveryOut'];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });
const PAGE = 30;

/** Your notification centre, newest first, a page at a time; `unread` is on every page. */
export function useNotifications(enabled = true) {
  return useInfiniteQuery({
    queryKey: queryKeys.notifications.centre,
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/notifications', {
          params: { query: { limit: PAGE, ...(pageParam ? { cursor: pageParam } : {}) } },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled,
    meta: { silent: true },
  });
}

/** Mark entries read (`ids` left out: all of them). The badge updates from the answer. */
export function useMarkNotificationsRead() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (ids: string[] | undefined) =>
      call(api.POST('/api/v1/notifications/read', { body: ids ? { ids } : {} })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.centre });
    },
  });
}

export function useNotificationPreferences() {
  return useQuery({
    queryKey: queryKeys.notifications.preferences,
    queryFn: () => call(api.GET('/api/v1/notifications/preferences')),
  });
}

/** Save your preferences (If-Match: the version read, 0 before the first save). */
export function useSaveNotificationPreferences() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      off,
      doNotDisturb,
      version,
    }: {
      off: { category: NotificationCategory; channel: NotificationChannel }[];
      doNotDisturb: boolean;
      version: number;
    }) =>
      call(
        api.PUT('/api/v1/notifications/preferences', {
          params: { header: ifMatch(version) },
          body: { off, do_not_disturb: doNotDisturb },
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.notifications.preferences, saved);
    },
  });
}

/** Every event with its rule (admins). */
export function useNotificationRules(enabled = true) {
  return useQuery({
    queryKey: queryKeys.notifications.rules,
    queryFn: () => call(api.GET('/api/v1/notifications/rules')),
    enabled,
  });
}

function useRulesChanged() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.rules });
  };
}

/** Save an event's rule (If-Match: its version, 0 while the default applies). */
export function useSaveNotificationRule() {
  const changed = useRulesChanged();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      eventCode,
      rule,
      version,
    }: {
      eventCode: string;
      rule: NotificationRuleInput;
      version: number;
    }) =>
      call(
        api.PUT('/api/v1/notifications/rules/{event_code}', {
          params: { path: { event_code: eventCode }, header: ifMatch(version) },
          body: rule,
        }),
      ),
    onSuccess: changed,
  });
}

/** Back to the shipped default. */
export function useResetNotificationRule() {
  const changed = useRulesChanged();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ eventCode, version }: { eventCode: string; version: number }) =>
      call(
        api.DELETE('/api/v1/notifications/rules/{event_code}', {
          params: { path: { event_code: eventCode }, header: ifMatch(version) },
        }),
      ),
    onSuccess: changed,
  });
}

/** E-mails waiting because outgoing mail is not set up (admins' banner). */
/**
 * Whether a reply can go out by e-mail now (REQ-INC-060, QA6-INC-01): the outgoing mail sender,
 * not an inbound mailbox. For staff who reply; also who can set mail up (names only).
 */
export function useMailStatus(enabled = true) {
  return useQuery({
    queryKey: queryKeys.notifications.mailStatus,
    queryFn: () => call(api.GET('/api/v1/notifications/mail-status')),
    enabled,
    staleTime: 60_000,
    meta: { silent: true },
  });
}

export function useNotificationStatus(enabled = true) {
  return useQuery({
    queryKey: queryKeys.notifications.status,
    queryFn: () => call(api.GET('/api/v1/notifications/status')),
    enabled,
    refetchInterval: 60_000,
    meta: { silent: true },
  });
}

/**
 * A record's notifications: to whom, how, when, and whether they went (REQ-INC-134). For the
 * record page's history (lane A); refresh it on the record channel's
 * `notifications.delivery_recorded`.
 */
export function useRecordDeliveries(recordType: string, recordId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.notifications.deliveries(recordType, recordId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/notifications/deliveries', {
          params: { query: { record_type: recordType, record_id: recordId ?? '' } },
        }),
      ),
    enabled: recordId !== undefined,
  });
}

// --- WP-056 S1: a tenant's own templates (REQ-NTF-011, REQ-NTF-013) ---------------------------

function useTemplatesChanged() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.templates });
  };
}

/** Every event's template in one language (admins). */
export function useNotificationTemplates(language: string) {
  return useQuery({
    queryKey: queryKeys.notifications.templateList(language),
    queryFn: () =>
      call(api.GET('/api/v1/notifications/templates', { params: { query: { language } } })),
  });
}

/** One event's template with the shipped texts and the picker's variables. */
export function useNotificationTemplate(eventCode: string | null, language: string) {
  return useQuery({
    queryKey: queryKeys.notifications.template(eventCode ?? '', language),
    queryFn: () =>
      call(
        api.GET('/api/v1/notifications/templates/{event_code}/{language}', {
          params: { path: { event_code: eventCode ?? '', language } },
        }),
      ),
    enabled: eventCode !== null,
  });
}

/** A template's versions, newest first. */
export function useNotificationTemplateVersions(eventCode: string | null, language: string) {
  return useQuery({
    queryKey: queryKeys.notifications.templateVersions(eventCode ?? '', language),
    queryFn: () =>
      call(
        api.GET('/api/v1/notifications/templates/{event_code}/{language}/versions', {
          params: { path: { event_code: eventCode ?? '', language } },
        }),
      ),
    enabled: eventCode !== null,
  });
}

/** Save an event's template (If-Match: its version, 0 while the shipped one applies). */
export function useSaveNotificationTemplate() {
  const changed = useTemplatesChanged();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      eventCode,
      language,
      texts,
      version,
    }: {
      eventCode: string;
      language: string;
      texts: NotificationTemplateTexts;
      version: number;
    }) =>
      call(
        api.PUT('/api/v1/notifications/templates/{event_code}/{language}', {
          params: { path: { event_code: eventCode, language }, header: ifMatch(version) },
          body: texts,
        }),
      ),
    onSuccess: changed,
  });
}

/** Back to the shipped template; the versions stay. */
export function useResetNotificationTemplate() {
  const changed = useTemplatesChanged();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      eventCode,
      language,
      version,
    }: {
      eventCode: string;
      language: string;
      version: number;
    }) =>
      call(
        api.DELETE('/api/v1/notifications/templates/{event_code}/{language}', {
          params: { path: { event_code: eventCode, language }, header: ifMatch(version) },
        }),
      ),
    onSuccess: changed,
  });
}

/** Make a version active again (a new version naming it; the audit records who). */
export function useRestoreNotificationTemplate() {
  const changed = useTemplatesChanged();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      eventCode,
      language,
      number,
      version,
    }: {
      eventCode: string;
      language: string;
      number: number;
      version: number;
    }) =>
      call(
        api.POST(
          '/api/v1/notifications/templates/{event_code}/{language}/versions/{number}/restore',
          {
            params: {
              path: { event_code: eventCode, language, number },
              header: ifMatch(version),
            },
          },
        ),
      ),
    onSuccess: changed,
  });
}

/** The shared header and footer in one language. */
export function useNotificationLayout(language: string) {
  return useQuery({
    queryKey: queryKeys.notifications.layout(language),
    queryFn: () =>
      call(api.GET('/api/v1/notifications/layout/{language}', { params: { path: { language } } })),
  });
}

/** Save the shared header and footer (If-Match: its version, 0 while none is saved). */
export function useSaveNotificationLayout() {
  const changed = useTemplatesChanged();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      language,
      header,
      footer,
      version,
    }: {
      language: string;
      header: string;
      footer: string;
      version: number;
    }) =>
      call(
        api.PUT('/api/v1/notifications/layout/{language}', {
          params: { path: { language }, header: ifMatch(version) },
          body: { header, footer },
        }),
      ),
    onSuccess: changed,
  });
}

// WP-056 S2c (REQ-NTF-026): a support group's own notification subscriptions.
export type NotificationGroupSubscriptions =
  components['schemas']['NotificationGroupSubscriptionsOut'];
export type NotificationGroupEvent = components['schemas']['NotificationGroupEventOut'];
export const GROUP_SUBSCRIPTIONS_CHANGED = 'notifications.group_subscriptions_changed';

/** Every group event, the group's choice, and which the organisation turned off (AC2). */
export function useGroupSubscriptions(groupId: string) {
  return useQuery({
    queryKey: queryKeys.notifications.groupSubscriptions(groupId),
    queryFn: () =>
      call(
        api.GET('/api/v1/notifications/groups/{group_id}/subscriptions', {
          params: { path: { group_id: groupId } },
        }),
      ),
    retry: false, // 403: the section hides itself (lane B)
  });
}

/** Save the group's choices (If-Match: the version read, 0 before the first save). */
export function useSaveGroupSubscriptions() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      groupId,
      events,
      version,
    }: {
      groupId: string;
      events: Record<string, 'members' | 'head' | null>;
      version: number;
    }) =>
      call(
        api.PUT('/api/v1/notifications/groups/{group_id}/subscriptions', {
          params: { path: { group_id: groupId }, header: ifMatch(version) },
          body: { events },
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.notifications.groupSubscriptions(saved.group_id), saved);
    },
  });
}

// WP-056 S2b (REQ-NTF-012): a template against a real record, and a test e-mail to oneself.
export type NotificationPreview = components['schemas']['NotificationPreviewOut'];
/** Around a missing variable's name in a preview's texts (AC3); the editor highlights it. */
export const PREVIEW_MISSING = '⁤';

interface PreviewArgs {
  eventCode: string;
  language: string;
  record: string;
  texts?: NotificationTemplateTexts;
}

/** The template as you would read it on `record` (your own access); nothing is saved. */
export function usePreviewNotificationTemplate() {
  return useMutation({
    meta: { silent: true },
    gcTime: 0,
    mutationFn: ({ eventCode, language, record, texts }: PreviewArgs) =>
      call(
        api.POST('/api/v1/notifications/templates/{event_code}/{language}/preview', {
          params: { path: { event_code: eventCode, language } },
          body: { record, texts: texts ?? null },
        }),
      ),
  });
}

/** One test e-mail of the template to your own address only, marked "Test". */
export function useSendTestNotificationTemplate() {
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ eventCode, language, record, texts }: PreviewArgs) =>
      call(
        api.POST('/api/v1/notifications/templates/{event_code}/{language}/test-send', {
          params: { path: { event_code: eventCode, language } },
          body: { record, texts: texts ?? null },
        }),
      ),
  });
}
