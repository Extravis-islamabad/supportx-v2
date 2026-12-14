import { useQueryClient } from '@tanstack/react-query';
import {
  App,
  Flex,
  Form,
  InputNumber,
  Select,
  Skeleton,
  Switch,
  TimePicker,
  Typography,
} from 'antd';
import dayjs from 'dayjs';
import { useState } from 'react';

import {
  ApiError,
  serviceRequestKeys,
  useServiceRequestCatalogue,
  useServiceRequestSettingsChange,
  type OnBehalfScope,
} from '@supportx/api-client';
import {
  PageHeader,
  reportError,
  SettingsCard,
  StickySaveBar,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { SettingsBaseContext } from '../incidents/helpers';
import { LifecycleTab } from '../incidents/LifecycleTab';
import { PickListEditor } from '../incidents/PickListEditor';

// Whom a requester may raise a request for (REQ-SR-011), widest last. Staff raise for anyone;
// a requester always may raise for their own direct reports.
const SCOPES: OnBehalfScope[] = ['same_department', 'same_site', 'all_requesters', 'all_users'];

/**
 * Service request settings (WP-030): whom a requester may raise for, and whether requesters
 * see the approvals' names and comments (REQ-SR-024 AC3). The save sends If-Match on
 * the version the form started from; a change by someone else in between is refused (409), the
 * form reloads the saved settings and says so, never writing over their change.
 */
export function RequestSettingsPage() {
  const t = useLabel();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const catalogue = useServiceRequestCatalogue();
  const licence = useLicence();
  const change = useServiceRequestSettingsChange();
  // The draft and the version it started from; undefined: the saved values show.
  const [draft, setDraft] = useState<{
    scope: OnBehalfScope;
    hidden: boolean;
    signIn: boolean;
    starts: boolean;
    earlier: boolean;
    after: number;
    count: number;
    minute: number;
    version: number;
  }>();
  if (catalogue.isLoading || catalogue.data === undefined) return <Skeleton active />;
  const saved = catalogue.data;
  const scope = draft?.scope ?? saved.on_behalf_scope;
  const hidden = draft?.hidden ?? saved.approvals_hidden_from_requesters;
  const signIn = draft?.signIn ?? saved.approvals_require_sign_in;
  const starts = draft?.starts ?? saved.first_task_starts_work;
  const earlier = draft?.earlier ?? saved.auto_approve_earlier;
  // WP-047a S3a (REQ-SR-034): the approval reminder schedule.
  const after = draft?.after ?? saved.approval_reminder_after_days;
  const count = draft?.count ?? saved.approval_reminder_count;
  const minute = draft?.minute ?? saved.approval_reminder_minute;
  const edit = (
    next: Partial<{
      scope: OnBehalfScope;
      hidden: boolean;
      signIn: boolean;
      starts: boolean;
      earlier: boolean;
      after: number;
      count: number;
      minute: number;
    }>,
  ) => {
    setDraft({
      scope,
      hidden,
      signIn,
      starts,
      earlier,
      after,
      count,
      minute,
      version: draft?.version ?? saved.version,
      ...next,
    });
  };
  const changes =
    draft === undefined
      ? 0
      : [
          draft.scope !== saved.on_behalf_scope,
          draft.hidden !== saved.approvals_hidden_from_requesters,
          draft.signIn !== saved.approvals_require_sign_in,
          draft.starts !== saved.first_task_starts_work,
          draft.earlier !== saved.auto_approve_earlier,
          draft.after !== saved.approval_reminder_after_days,
          draft.count !== saved.approval_reminder_count,
          draft.minute !== saved.approval_reminder_minute,
        ].filter(Boolean).length;
  const submit = () => {
    if (draft === undefined) return;
    change.mutate(
      {
        body: {
          ...(draft.scope !== saved.on_behalf_scope && { on_behalf_scope: draft.scope }),
          ...(draft.hidden !== saved.approvals_hidden_from_requesters && {
            approvals_hidden_from_requesters: draft.hidden,
          }),
          ...(draft.signIn !== saved.approvals_require_sign_in && {
            approvals_require_sign_in: draft.signIn,
          }),
          ...(draft.starts !== saved.first_task_starts_work && {
            first_task_starts_work: draft.starts,
          }),
          ...(draft.earlier !== saved.auto_approve_earlier && {
            auto_approve_earlier: draft.earlier,
          }),
          ...(draft.after !== saved.approval_reminder_after_days && {
            approval_reminder_after_days: draft.after,
          }),
          ...(draft.count !== saved.approval_reminder_count && {
            approval_reminder_count: draft.count,
          }),
          ...(draft.minute !== saved.approval_reminder_minute && {
            approval_reminder_minute: draft.minute,
          }),
        },
        version: draft.version,
      },
      {
        onSuccess: () => {
          setDraft(undefined);
          void message.success(t('settings.saved'));
        },
        onError: (error) => {
          if (error instanceof ApiError && error.isConflict) {
            setDraft(undefined);
            void queryClient.invalidateQueries({ queryKey: serviceRequestKeys.settings });
          }
          reportError(error);
        },
      },
    );
  };
  return (
    <Flex vertical gap={16} style={{ maxWidth: 760 }}>
      <PageHeader title={t('nav.admin_requests')} />
      <SettingsCard title={t('requests.settings.raising_for_others')}>
        <Form layout="vertical" component="div">
          <Form.Item
            label={t('requests.settings.on_behalf_scope')}
            htmlFor="sr-on-behalf-scope"
            extra={
              <Typography.Text type="secondary">
                {t('requests.settings.on_behalf_help')}
              </Typography.Text>
            }
          >
            <Select
              id="sr-on-behalf-scope"
              data-testid="sr-on-behalf-scope"
              aria-label={t('requests.settings.on_behalf_scope')}
              value={scope}
              onChange={(value: OnBehalfScope) => {
                edit({ scope: value });
              }}
              options={SCOPES.map((code) => ({
                value: code,
                label: t(`work_item_on_behalf_scope.${code}`),
              }))}
              style={{ maxWidth: 360 }}
            />
          </Form.Item>
          <Form.Item
            label={t('requests.settings.hide_approvals')}
            htmlFor="sr-hide-approvals"
            extra={
              <Typography.Text type="secondary">
                {t('requests.settings.hide_approvals_help')}
              </Typography.Text>
            }
          >
            <Switch
              id="sr-hide-approvals"
              checked={hidden}
              onChange={(value) => {
                edit({ hidden: value });
              }}
              data-testid="sr-hide-approvals"
            />
          </Form.Item>
          <Form.Item
            label={t('requests.settings.require_sign_in')}
            htmlFor="sr-require-sign-in"
            extra={
              <Typography.Text type="secondary">
                {t('requests.settings.require_sign_in_help')}
              </Typography.Text>
            }
          >
            <Switch
              id="sr-require-sign-in"
              checked={signIn}
              onChange={(value) => {
                edit({ signIn: value });
              }}
              data-testid="sr-require-sign-in"
            />
          </Form.Item>
          {/* WP-047a S2b (REQ-SR-033, Professional): turning it off stays allowed. */}
          <Form.Item
            label={t('requests.settings.auto_approve_earlier')}
            htmlFor="sr-auto-approve-earlier"
            extra={
              <Typography.Text type="secondary">
                {licence.has('catalog') || earlier
                  ? t('requests.settings.auto_approve_earlier_help')
                  : t('why.professional_edition')}
              </Typography.Text>
            }
          >
            <Switch
              id="sr-auto-approve-earlier"
              checked={earlier}
              disabled={!licence.has('catalog') && !earlier}
              onChange={(value) => {
                edit({ earlier: value });
              }}
              data-testid="sr-auto-approve-earlier"
            />
          </Form.Item>
        </Form>
      </SettingsCard>
      <SettingsCard title={t('requests.settings.approval_reminders')}>
        <Typography.Paragraph type="secondary">
          {t('requests.settings.approval_reminders_help')}
        </Typography.Paragraph>
        <Flex gap={24} wrap>
          <Form layout="vertical" component="div">
            <Form.Item
              label={t('requests.settings.reminder_after_days')}
              htmlFor="sr-reminder-after-days"
            >
              <InputNumber
                id="sr-reminder-after-days"
                min={1}
                max={30}
                precision={0}
                value={after}
                onChange={(value) => {
                  if (value != null) edit({ after: value });
                }}
                data-testid="sr-reminder-after-days"
              />
            </Form.Item>
          </Form>
          <Form layout="vertical" component="div">
            <Form.Item label={t('requests.settings.reminder_count')} htmlFor="sr-reminder-count">
              <InputNumber
                id="sr-reminder-count"
                min={0}
                max={10}
                precision={0}
                value={count}
                onChange={(value) => {
                  if (value != null) edit({ count: value });
                }}
                data-testid="sr-reminder-count"
              />
            </Form.Item>
          </Form>
          <Form layout="vertical" component="div">
            <Form.Item label={t('requests.settings.reminder_at')} htmlFor="sr-reminder-at">
              <TimePicker
                id="sr-reminder-at"
                format="HH:mm"
                minuteStep={5}
                allowClear={false}
                value={dayjs().startOf('day').add(minute, 'minute')}
                onChange={(value) => {
                  edit({ minute: value.hour() * 60 + value.minute() });
                }}
                data-testid="sr-reminder-at"
              />
            </Form.Item>
          </Form>
        </Flex>
      </SettingsCard>
      <SettingsCard title={t('requests.settings.fulfilment')}>
        <Form layout="vertical" component="div">
          <Form.Item
            label={t('requests.settings.first_task_starts_work')}
            htmlFor="sr-first-task-starts"
            extra={
              <Typography.Text type="secondary">
                {t('requests.settings.first_task_starts_work_help')}
              </Typography.Text>
            }
          >
            <Switch
              id="sr-first-task-starts"
              checked={starts}
              onChange={(value) => {
                edit({ starts: value });
              }}
              data-testid="sr-first-task-starts"
            />
          </Form.Item>
        </Form>
      </SettingsCard>
      {/* One save bar for the page (template E, D-147). */}
      <StickySaveBar
        changes={changes}
        saving={change.isPending}
        onDiscard={() => {
          setDraft(undefined);
        }}
        onSave={submit}
        testId="sr-settings-save-bar"
      />
      <LifecycleTab catalogue={saved} base="service-requests" />
      {/* A request's own closure codes (QA P4-15: it offered an incident's "Fixed"), edited with
          the incidents' list editor on the request settings. */}
      <SettingsBaseContext.Provider value="service-requests">
        <PickListEditor
          list="closure_code"
          title={t('pick_list.closure_code')}
          description={t('requests.settings.closure_codes_help')}
          values={saved.closure_codes}
        />
      </SettingsBaseContext.Provider>
    </Flex>
  );
}
