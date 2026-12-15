import { ExclamationCircleOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Card,
  Empty,
  Flex,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Switch,
  Table,
  Typography,
} from 'antd';
import { useState } from 'react';

import {
  ApiError,
  monitoringKeys,
  useCreateMonitoringConnection,
  useIncidentTemplates,
  useMonitoringConnections,
  useProblemPolicy,
  useRotateWebhookSecret,
  useSaveProblemPolicy,
  useServiceAccounts,
  useTestMonitoringConnection,
  useUnmappedMonitoringGroups,
  useUpdateMonitoringConnection,
  useImportTopologyNow,
  useTopologyRuns,
  type MonitoringConnection,
  type TopologyRun,
  type MonitoringConnectionTest,
  type NewWebhookSecret,
  type ProblemPolicy,
  type ProblemPolicyRules,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { useTenantChannel } from '@supportx/realtime';
import {
  lengthLimit,
  reportError,
  ToneTag,
  WriteButton,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  type Tone,
} from '@supportx/ui';

import { templateLabel } from '../../incidents/labels';
import { KindMaps } from './KindMaps';
import { GroupPicker, SitePicker, UserPicker } from '../../incidents/pickers';

// WP-053 S7a, D-194: MonetX problems into incidents, Release 1's basic scope. Per connection:
// the webhook address (not a secret), a new signing secret (shown once), the severity → priority
// and host group → support group maps, the template, the service account, the default requester
// and whether recovery resolves an untouched incident (on by default).
// REQ-INT-045 (sites only in Release 1): the policy's default site, and per connection the MonetX
// groups with no site yet, each mapped in place through the connection's site map (If-Match).

const SEVERITIES = ['critical', 'major', 'minor', 'warning'] as const;
type Severity = (typeof SEVERITIES)[number];
const PRIORITIES = ['p1', 'p2', 'p3', 'p4'] as const;
type Priority = (typeof PRIORITIES)[number];
const DEFAULT_PRIORITY: Record<Severity, Priority> = {
  critical: 'p1',
  major: 'p2',
  minor: 'p3',
  warning: 'p4',
};

interface GroupRow {
  key: number;
  host: string;
  group: string | null;
}

interface Draft {
  priorities: Record<Severity, Priority>;
  groups: GroupRow[];
  fallback: string | null;
  template: string | null;
  account: string | null;
  requester: string | null;
  site: string | null;
  resolve: boolean;
  enabled: boolean;
}

let rowKey = 0;

function draftOf(policy: ProblemPolicy | null | undefined): Draft {
  const rules: ProblemPolicyRules | undefined = policy?.rules;
  return {
    priorities: { ...DEFAULT_PRIORITY, ...(rules?.priorities ?? {}) },
    groups: Object.entries(rules?.group_map ?? {}).map(([host, group]) => ({
      key: ++rowKey,
      host,
      group,
    })),
    fallback: rules?.fallback_group_id ?? null,
    template: rules?.template_id ?? null,
    account: policy?.service_account_id ?? null,
    requester: policy?.default_requester_id ?? null,
    site: policy?.default_site_id ?? null,
    resolve: rules?.resolve_on_recovery ?? true,
    enabled: policy?.enabled ?? false,
  };
}

function rulesOf(draft: Draft): ProblemPolicyRules {
  const groupMap: Record<string, string> = {};
  for (const row of draft.groups) {
    const host = row.host.trim();
    if (host !== '' && row.group !== null) groupMap[host] = row.group;
  }
  return {
    priorities: draft.priorities,
    group_map: groupMap,
    fallback_group_id: draft.fallback,
    template_id: draft.template,
    resolve_on_recovery: draft.resolve,
  };
}

/** What a refused save says, each line through labels (the rights named by their labels). */
function useRefusal(): (error: unknown) => string[] {
  const t = useLabel();
  const list = useListFormat();
  return (error) => {
    if (!(error instanceof ApiError)) return [t('errors.internal_error')];
    const fields = error.fieldErrors;
    if (fields.length === 0) return [t(error.messageKey, error.params)];
    return fields.map((field) => {
      if (field.code === 'monitoring_service_account_rights') {
        const rights = String(field.params?.rights ?? '')
          .split(',')
          .filter((right) => right !== '')
          .map((right) => t(`permission.${right}`));
        return t('monitoring.policy.missing_rights', { rights: list(rights) });
      }
      if (field.code === 'group_not_found') {
        // `body.rules.group_map.<host group>`: name the host group the admin typed.
        const host = field.field.startsWith('body.rules.group_map.')
          ? field.field.slice('body.rules.group_map.'.length)
          : null;
        return host === null
          ? t('monitoring.policy.fallback_gone')
          : t('monitoring.policy.group_gone', { host });
      }
      return t(`errors.field.${field.code}`, field.params);
    });
  };
}

function WebhookSection({ connection }: { connection: MonitoringConnection }) {
  const t = useLabel();
  const dates = useDateTime();
  const rotate = useRotateWebhookSecret();
  const refusal = useRefusal();
  const [shown, setShown] = useState<NewWebhookSecret | null>(null);
  const [error, setError] = useState<string[] | null>(null);
  // Closing drops the secret from the mutation's state too (lane C's #660 note 4): it was
  // shown once and must not linger in memory for a later render or a devtools peek.
  const close = () => {
    setShown(null);
    rotate.reset();
  };
  const newSecret = () => {
    setError(null);
    rotate.mutate(
      { connectionId: connection.id, version: connection.version },
      {
        onSuccess: setShown,
        onError: (e) => {
          setError(refusal(e));
        },
      },
    );
  };
  return (
    <Flex vertical gap={8} data-testid="monitoring-webhook">
      <Typography.Text strong>{t('monitoring.webhook.address')}</Typography.Text>
      {/* An address: isolated and left to right, so it never reorders in Arabic or Urdu. */}
      <Typography.Paragraph
        copyable={{ text: connection.webhook_url }}
        style={{ marginBottom: 0 }}
        data-testid="monitoring-webhook-url"
      >
        <bdi dir="ltr">{connection.webhook_url}</bdi>
      </Typography.Paragraph>
      <Typography.Text type="secondary">{t('monitoring.webhook.not_secret')}</Typography.Text>
      <Space wrap>
        <Typography.Text type="secondary" data-testid="monitoring-secret-state">
          {connection.has_webhook_secret
            ? t('monitoring.webhook.secret_set')
            : t('monitoring.webhook.no_secret')}
        </Typography.Text>
        <Button onClick={newSecret} loading={rotate.isPending} data-testid="monitoring-new-secret">
          {t('monitoring.webhook.new_secret')}
        </Button>
      </Space>
      {error !== null && <Alert type="error" showIcon message={error.join(' ')} />}
      <Modal
        open={shown !== null}
        title={t('monitoring.webhook.secret_title')}
        onOk={close}
        onCancel={close}
        cancelButtonProps={{ style: { display: 'none' } }}
        okText={t('monitoring.webhook.secret_done')}
        destroyOnHidden
      >
        {shown !== null && (
          <Flex vertical gap={8}>
            <Alert type="warning" showIcon message={t('monitoring.webhook.shown_once')} />
            <Typography.Paragraph
              copyable={{ text: shown.secret }}
              code
              data-testid="monitoring-secret-value"
            >
              <bdi dir="ltr">{shown.secret}</bdi>
            </Typography.Paragraph>
            {shown.previous_valid_until !== null && (
              <Typography.Text type="secondary">
                {t('monitoring.webhook.previous_until', {
                  when: dates.format(shown.previous_valid_until),
                })}
              </Typography.Text>
            )}
          </Flex>
        )}
      </Modal>
    </Flex>
  );
}

function PolicyForm({ connection }: { connection: MonitoringConnection }) {
  const t = useLabel();
  const policy = useProblemPolicy(connection.id);
  if (policy.isLoading) return <Typography.Text>{t('shell.loading')}</Typography.Text>;
  // Keyed on the version: a fresh read (ours after saving, or another admin's change heard
  // live) starts the form again from what the server holds.
  return (
    <PolicyEditor
      key={String(policy.data?.version ?? 0)}
      connection={connection}
      policy={policy.data ?? null}
    />
  );
}

function PolicyEditor({
  connection,
  policy,
}: {
  connection: MonitoringConnection;
  policy: ProblemPolicy | null;
}) {
  const t = useLabel();
  const { message } = App.useApp();
  const templates = useIncidentTemplates();
  const { locale } = useAppearance();
  const accounts = useServiceAccounts();
  const save = useSaveProblemPolicy();
  const refusal = useRefusal();
  const [draft, setDraft] = useState<Draft>(() => draftOf(policy));
  const [errors, setErrors] = useState<string[] | null>(null);
  const [key] = useState(() => crypto.randomUUID());
  const set = (patch: Partial<Draft>) => {
    setDraft((current) => ({ ...current, ...patch }));
  };
  const setRow = (key: number, patch: Partial<GroupRow>) => {
    set({ groups: draft.groups.map((row) => (row.key === key ? { ...row, ...patch } : row)) });
  };

  const submit = () => {
    setErrors(null);
    save.mutate(
      {
        connectionId: connection.id,
        version: policy?.version ?? null,
        key,
        body: {
          name: connection.name,
          rules: rulesOf(draft),
          enabled: draft.enabled,
          service_account_id: draft.account,
          default_requester_id: draft.requester,
          default_site_id: draft.site,
        },
      },
      {
        onSuccess: () => void message.success(t('monitoring.policy.saved')),
        onError: (error) => {
          setErrors(refusal(error));
        },
      },
    );
  };

  const id = (part: string) => `monitoring-${connection.id}-${part}`;
  return (
    <Form layout="vertical" onFinish={submit} data-testid="monitoring-policy">
      <Typography.Paragraph type="secondary">
        {t('monitoring.policy.every_problem')}
      </Typography.Paragraph>

      <Typography.Title level={5}>{t('monitoring.policy.priorities')}</Typography.Title>
      <Flex wrap gap={12}>
        {SEVERITIES.map((severity) => (
          <Form.Item
            key={severity}
            label={t(`monitoring.severity.${severity}`)}
            htmlFor={id(severity)}
          >
            <Select
              id={id(severity)}
              value={draft.priorities[severity]}
              onChange={(next: Priority) => {
                set({ priorities: { ...draft.priorities, [severity]: next } });
              }}
              options={PRIORITIES.map((p) => ({ value: p, label: t(`priority.${p}`) }))}
              style={{ minWidth: 160 }}
              data-testid={`monitoring-priority-${severity}`}
            />
          </Form.Item>
        ))}
      </Flex>

      <Typography.Title level={5}>{t('monitoring.policy.groups')}</Typography.Title>
      <Typography.Paragraph type="secondary">
        {t('monitoring.policy.groups_help')}
      </Typography.Paragraph>
      <Flex vertical gap={8}>
        {draft.groups.map((row, index) => (
          <Flex key={row.key} gap={8} wrap align="center" data-testid="monitoring-group-row">
            <Input
              value={row.host}
              count={lengthLimit(200)}
              onChange={(event) => {
                setRow(row.key, { host: event.target.value });
              }}
              aria-label={t('monitoring.policy.host_group_n', { n: index + 1 })}
              placeholder={t('monitoring.policy.host_group')}
              style={{ flex: '1 1 180px' }}
              data-testid="monitoring-host-group"
            />
            <div style={{ flex: '1 1 180px' }}>
              <GroupPicker
                value={row.group}
                onChange={(group) => {
                  setRow(row.key, { group });
                }}
                testId="monitoring-support-group"
                ariaLabel={t('monitoring.policy.support_group_n', { n: index + 1 })}
              />
            </div>
            <Button
              onClick={() => {
                set({ groups: draft.groups.filter((other) => other.key !== row.key) });
              }}
              aria-label={t('monitoring.policy.remove_row_n', { n: index + 1 })}
            >
              {t('monitoring.policy.remove_row')}
            </Button>
          </Flex>
        ))}
        <Button
          onClick={() => {
            set({ groups: [...draft.groups, { key: ++rowKey, host: '', group: null }] });
          }}
          style={{ alignSelf: 'flex-start' }}
          data-testid="monitoring-add-group"
        >
          {t('monitoring.policy.add_group')}
        </Button>
      </Flex>
      <Form.Item
        label={t('monitoring.policy.fallback')}
        htmlFor={id('fallback')}
        style={{ marginTop: 12 }}
      >
        <GroupPicker
          id={id('fallback')}
          value={draft.fallback}
          onChange={(fallback) => {
            set({ fallback });
          }}
          testId="monitoring-fallback"
          ariaLabel={t('monitoring.policy.fallback')}
        />
      </Form.Item>

      <Form.Item label={t('monitoring.policy.template')} htmlFor={id('template')}>
        <Select
          id={id('template')}
          allowClear
          showSearch
          optionFilterProp="label"
          value={draft.template}
          onChange={(next: string | undefined) => {
            set({ template: next ?? null });
          }}
          options={(templates.data ?? [])
            .filter((template) => !template.disabled || template.id === draft.template)
            .map((template) => ({ value: template.id, label: templateLabel(t, template, locale) }))}
          placeholder={t('monitoring.policy.pick_template')}
          data-testid="monitoring-template"
        />
      </Form.Item>
      <Form.Item
        label={t('monitoring.policy.account')}
        htmlFor={id('account')}
        extra={t('monitoring.policy.account_help')}
      >
        <Select
          id={id('account')}
          allowClear
          showSearch
          optionFilterProp="label"
          value={draft.account}
          onChange={(next: string | undefined) => {
            set({ account: next ?? null });
          }}
          options={(accounts.data ?? [])
            .filter((account) => account.active)
            .map((account) => ({ value: account.id, label: account.name }))}
          placeholder={t('monitoring.policy.pick_account')}
          data-testid="monitoring-account"
        />
      </Form.Item>
      <Form.Item label={t('monitoring.policy.requester')} htmlFor={id('requester')}>
        <UserPicker
          id={id('requester')}
          value={draft.requester}
          onChange={(requester) => {
            set({ requester });
          }}
          testId="monitoring-requester"
          ariaLabel={t('monitoring.policy.requester')}
        />
      </Form.Item>
      <Form.Item
        label={t('monitoring.policy.default_site')}
        htmlFor={id('site')}
        extra={t('monitoring.policy.default_site_help')}
      >
        <SitePicker
          id={id('site')}
          value={draft.site}
          onChange={(site) => {
            set({ site });
          }}
          testId="monitoring-default-site"
          ariaLabel={t('monitoring.policy.default_site')}
        />
      </Form.Item>
      <Form.Item extra={t('monitoring.policy.resolve_help')}>
        <Space>
          <Switch
            checked={draft.resolve}
            onChange={(resolve) => {
              set({ resolve });
            }}
            aria-label={t('monitoring.policy.resolve')}
            data-testid="monitoring-resolve"
          />
          <Typography.Text>{t('monitoring.policy.resolve')}</Typography.Text>
        </Space>
      </Form.Item>
      <Form.Item extra={t('monitoring.policy.enabled_help')}>
        <Space>
          <Switch
            checked={draft.enabled}
            onChange={(enabled) => {
              set({ enabled });
            }}
            aria-label={t('monitoring.policy.enabled')}
            data-testid="monitoring-enabled"
          />
          <Typography.Text>{t('monitoring.policy.enabled')}</Typography.Text>
        </Space>
      </Form.Item>
      {errors !== null && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12 }}
          data-testid="monitoring-policy-errors"
          message={
            <Flex vertical>
              {errors.map((line) => (
                <span key={line}>{line}</span>
              ))}
            </Flex>
          }
        />
      )}
      <Button
        type="primary"
        htmlType="submit"
        loading={save.isPending}
        data-testid="monitoring-save"
      >
        {t('actions.save')}
      </Button>
    </Form>
  );
}

/** An address MonetX can be read at: http(s), a host, no credentials in it. */
function validBaseUrl(value: string): boolean {
  try {
    const url = new URL(value.trim());
    return (
      (url.protocol === 'https:' || url.protocol === 'http:') &&
      url.hostname !== '' &&
      url.username === '' &&
      url.password === ''
    );
  } catch {
    return false;
  }
}

/** The two link templates (REQ-INT-047), by their API field. */
const LINK_FIELDS = ['problem_url_template', 'device_url_template'] as const;
type LinkField = (typeof LINK_FIELDS)[number];

/** Each link's input: its labels (static keys) and test ID. */
const LINK_INPUTS: {
  field: LinkField;
  part: string;
  label: string;
  help: string;
  testId: string;
}[] = [
  {
    field: 'problem_url_template',
    part: 'problem-link',
    label: 'monitoring.connection.problem_link',
    help: 'monitoring.connection.problem_link_help',
    testId: 'monitoring-connection-problem-link',
  },
  {
    field: 'device_url_template',
    part: 'device-link',
    label: 'monitoring.connection.device_link',
    help: 'monitoring.connection.device_link_help',
    testId: 'monitoring-connection-device-link',
  },
];

/** The server's refusal of a link template, by field (each message through labels). */
function linkErrorsOf(
  error: unknown,
  t: ReturnType<typeof useLabel>,
): Partial<Record<LinkField, string>> {
  const out: Partial<Record<LinkField, string>> = {};
  if (!(error instanceof ApiError)) return out;
  for (const field of error.fieldErrors) {
    const name = LINK_FIELDS.find((key) => field.field === `body.${key}`);
    if (name !== undefined) out[name] = t(`errors.field.${field.code}`, field.params);
  }
  return out;
}

/**
 * Add or change a MonetX connection (S6's API, `monitoring.manage`). The API token is
 * write-only: the form never shows or pre-fills it, and sends it only when typed (new, or
 * Replace); otherwise `token` is left out and the server keeps the current one.
 *
 * The problem and device links (REQ-INT-047) are optional templates; the server checks them
 * (same host and port as the address, only the shown placeholder) and its refusal shows under
 * the field. Empty sends null: no link is shown anywhere.
 */
function ConnectionForm({
  connection,
  onDone,
}: {
  connection: MonitoringConnection | null;
  onDone: () => void;
}) {
  const t = useLabel();
  const { message } = App.useApp();
  const create = useCreateMonitoringConnection();
  const update = useUpdateMonitoringConnection();
  const refusal = useRefusal();
  const [key] = useState(() => crypto.randomUUID());
  const [name, setName] = useState(connection?.name ?? '');
  const [baseUrl, setBaseUrl] = useState(connection?.base_url ?? '');
  const [enabled, setEnabled] = useState(connection?.enabled ?? true);
  const [replacing, setReplacing] = useState(connection === null);
  const [token, setToken] = useState('');
  const [links, setLinks] = useState<Record<LinkField, string>>({
    problem_url_template: connection?.problem_url_template ?? '',
    device_url_template: connection?.device_url_template ?? '',
  });
  const [linkErrors, setLinkErrors] = useState<Partial<Record<LinkField, string>>>({});
  // The server's refusal of the address, under its field (lane C's QA: http said nothing).
  const [urlError, setUrlError] = useState<string | null>(null);
  const [errors, setErrors] = useState<string[] | null>(null);
  const urlOk = validBaseUrl(baseUrl);
  const prefix = `monitoring-connection-${connection?.id ?? 'new'}`;

  const submit = () => {
    setErrors(null);
    setLinkErrors({});
    if (name.trim() === '' || !urlOk) {
      setErrors([t('monitoring.connection.check_fields')]);
      return;
    }
    const body = {
      name: name.trim(),
      base_url: baseUrl.trim(),
      enabled,
      site_map: connection?.site_map ?? {},
      problem_url_template: links.problem_url_template.trim() || null,
      device_url_template: links.device_url_template.trim() || null,
      // Only a typed token is sent; an untouched form never sends one back.
      ...(replacing && token !== '' ? { token } : {}),
    };
    const done = {
      onSuccess: () => {
        setToken('');
        void message.success(t('monitoring.connection.saved'));
        onDone();
      },
      onError: (error: unknown) => {
        const byField = linkErrorsOf(error, t);
        setLinkErrors(byField);
        const url =
          error instanceof ApiError
            ? error.fieldErrors.find((field) => field.field === 'body.base_url')
            : undefined;
        setUrlError(url === undefined ? null : t(`errors.field.${url.code}`, url.params));
        // A link's or the address's refusal shows under its field; anything else in the summary.
        const rest =
          error instanceof ApiError &&
          error.fieldErrors.length > 0 &&
          error.fieldErrors.every(
            (field) =>
              field.field === 'body.base_url' ||
              LINK_FIELDS.some((key) => field.field === `body.${key}`),
          )
            ? null
            : refusal(error);
        setErrors(rest);
      },
    };
    if (connection === null) create.mutate({ body, key }, done);
    else update.mutate({ id: connection.id, version: connection.version, body }, done);
  };

  return (
    <Form layout="vertical" onFinish={submit} data-testid="monitoring-connection-form">
      <Form.Item label={t('monitoring.connection.name')} htmlFor={`${prefix}-name`} required>
        <Input
          id={`${prefix}-name`}
          value={name}
          count={lengthLimit(120)}
          onChange={(event) => {
            setName(event.target.value);
          }}
          data-testid="monitoring-connection-name"
        />
      </Form.Item>
      <Form.Item
        label={t('monitoring.connection.base_url')}
        htmlFor={`${prefix}-url`}
        required
        validateStatus={urlError !== null || (baseUrl !== '' && !urlOk) ? 'error' : undefined}
        help={
          urlError ??
          (baseUrl !== '' && !urlOk ? (
            t('monitoring.connection.base_url_invalid')
          ) : /^http:\/\//i.test(baseUrl.trim()) ? (
            // Plain http works only for a host the installation lists (a dev receiver): said
            // before saving (lane C's QA, 12-15). In the text colour with a warning icon, never
            // Ant Design's warning yellow (1.90:1 at 12 px; lane C's #955 check).
            <Typography.Text data-testid="monitoring-connection-http-warning">
              <ExclamationCircleOutlined aria-hidden />{' '}
              {t('monitoring.connection.base_url_http_warning')}
            </Typography.Text>
          ) : (
            t('monitoring.connection.base_url_help')
          ))
        }
      >
        <Input
          id={`${prefix}-url`}
          dir="ltr"
          value={baseUrl}
          count={lengthLimit(500)}
          onChange={(event) => {
            setBaseUrl(event.target.value);
            setUrlError(null);
          }}
          placeholder={t('monitoring.connection.base_url_example')}
          data-testid="monitoring-connection-url"
        />
      </Form.Item>
      <Form.Item label={t('monitoring.connection.token')} htmlFor={`${prefix}-token`}>
        {replacing ? (
          <Input.Password
            id={`${prefix}-token`}
            dir="ltr"
            value={token}
            autoComplete="new-password"
            count={lengthLimit(4000)}
            onChange={(event) => {
              setToken(event.target.value);
            }}
            placeholder={t('monitoring.connection.token_placeholder')}
            data-testid="monitoring-connection-token"
          />
        ) : (
          <Space wrap>
            <Typography.Text data-testid="monitoring-connection-token-state">
              {connection?.has_secret === true
                ? t('monitoring.connection.token_set')
                : t('monitoring.connection.token_not_set')}
            </Typography.Text>
            <Button
              onClick={() => {
                setReplacing(true);
              }}
              data-testid="monitoring-connection-replace-token"
            >
              {t('monitoring.connection.replace_token')}
            </Button>
          </Space>
        )}
      </Form.Item>
      {LINK_INPUTS.map(({ field, part, label, help, testId }) => {
        const refused = linkErrors[field];
        return (
          <Form.Item
            key={field}
            label={t(label)}
            htmlFor={`${prefix}-${part}`}
            validateStatus={refused === undefined ? undefined : 'error'}
            help={refused ?? t(help)}
          >
            <Input
              id={`${prefix}-${part}`}
              dir="ltr"
              value={links[field]}
              count={lengthLimit(1000)}
              onChange={(event) => {
                const value = event.target.value;
                setLinks((current) => ({ ...current, [field]: value }));
              }}
              data-testid={testId}
            />
          </Form.Item>
        );
      })}
      <Form.Item>
        <Space>
          <Switch
            checked={enabled}
            onChange={setEnabled}
            aria-label={t('monitoring.connection.enabled')}
            data-testid="monitoring-connection-enabled"
          />
          <Typography.Text>{t('monitoring.connection.enabled')}</Typography.Text>
        </Space>
      </Form.Item>
      {errors !== null && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12 }}
          data-testid="monitoring-connection-errors"
          message={
            <Flex vertical>
              {errors.map((line) => (
                <span key={line}>{line}</span>
              ))}
            </Flex>
          }
        />
      )}
      <Space>
        <Button
          type="primary"
          htmlType="submit"
          loading={create.isPending || update.isPending}
          data-testid="monitoring-connection-save"
        >
          {t('actions.save')}
        </Button>
        <Button onClick={onDone}>{t('actions.cancel')}</Button>
      </Space>
    </Form>
  );
}

/** The connection's settings, its test, and an Edit that opens the form. */
function ConnectionSection({ connection }: { connection: MonitoringConnection }) {
  const t = useLabel();
  const test = useTestMonitoringConnection();
  const [editing, setEditing] = useState(false);
  const [result, setResult] = useState<MonitoringConnectionTest | null>(null);
  if (editing) {
    return (
      <ConnectionForm
        connection={connection}
        onDone={() => {
          setEditing(false);
        }}
      />
    );
  }
  return (
    <Flex vertical gap={8} data-testid="monitoring-connection-settings">
      <Typography.Text>
        <bdi dir="ltr">{connection.base_url}</bdi>
      </Typography.Text>
      {/* Two facts, two tags: never read as one run-on line (lane C's QA, 12-15). */}
      <Space wrap>
        <ToneTag
          tone={connection.enabled ? 'success' : 'default'}
          testId="monitoring-connection-state"
        >
          {connection.enabled
            ? t('monitoring.connection.is_enabled')
            : t('monitoring.connection.is_disabled')}
        </ToneTag>
        <ToneTag
          tone={connection.has_secret ? 'info' : 'warning'}
          testId="monitoring-connection-token-state"
        >
          {connection.has_secret
            ? t('monitoring.connection.token_set')
            : t('monitoring.connection.token_not_set')}
        </ToneTag>
      </Space>
      <Space wrap>
        <Button
          onClick={() => {
            setEditing(true);
          }}
          data-testid="monitoring-connection-edit"
        >
          {t('actions.edit')}
        </Button>
        <Button
          loading={test.isPending}
          onClick={() => {
            setResult(null);
            test.mutate(connection.id, {
              onSuccess: setResult,
              onError: () => {
                setResult({ ok: false, reason: null });
              },
            });
          }}
          data-testid="monitoring-connection-test"
        >
          {t('monitoring.connection.test')}
        </Button>
      </Space>
      {result !== null && (
        <Alert
          type={result.ok ? 'success' : 'error'}
          showIcon
          data-testid="monitoring-connection-test-result"
          message={
            result.ok
              ? t('monitoring.connection.test_ok')
              : result.reason != null
                ? t(`monitoring_reason.${result.reason}`)
                : t('monitoring.connection.test_failed')
          }
        />
      )}
      <TopologyRuns connectionId={connection.id} />
    </Flex>
  );
}

const RUN_TONES: Record<string, Tone> = { running: 'info', done: 'success', failed: 'error' };
// What an import counted, in the order people read it; an unknown key is never shown raw.
const RUN_COUNTS = [
  'created',
  'updated',
  'linked',
  'relinked',
  'restored',
  'links_stale',
  'unlinked',
  'stale',
  'ended',
] as const;

/**
 * REQ-CMDB-013: the connection's topology imports, newest first, and "Import now" (it starts within
 * a minute; one already waiting is returned, never a second). Live: a run's change arrives on the
 * tenant channel the page already follows (monitoring.connections_changed).
 */
function TopologyRuns({ connectionId }: { connectionId: string }) {
  const t = useLabel();
  const { message } = App.useApp();
  const dates = useDateTime();
  const runs = useTopologyRuns(connectionId);
  const importNow = useImportTopologyNow();
  return (
    <Flex vertical gap={8} data-testid="monitoring-runs">
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Text strong>{t('monitoring.runs.title')}</Typography.Text>
        <WriteButton
          loading={importNow.isPending}
          onClick={() => {
            importNow.mutate(connectionId, {
              onSuccess: () => {
                void message.success(t('monitoring.runs.requested'));
              },
              onError: reportError,
            });
          }}
          data-testid="monitoring-import-now"
        >
          {t('monitoring.runs.import_now')}
        </WriteButton>
      </Flex>
      <Table<TopologyRun>
        rowKey="id"
        size="small"
        pagination={false}
        loading={runs.isPending}
        dataSource={runs.data ?? []}
        locale={{ emptyText: t('monitoring.runs.none') }}
        columns={[
          {
            key: 'state',
            title: t('monitoring.runs.state'),
            render: (_, run) => (
              <ToneTag tone={RUN_TONES[run.state] ?? 'default'}>
                {t(`monitoring_run_state.${run.state}`)}
              </ToneTag>
            ),
          },
          {
            key: 'started',
            title: t('monitoring.runs.started'),
            render: (_, run) => dates.format(run.started_at),
          },
          {
            key: 'what',
            title: t('monitoring.runs.what'),
            // The outcome only once the run is done; a running one says nothing yet (lane C, #955).
            render: (_, run) =>
              run.state === 'running' ? null : run.error_code !== null ? (
                <Typography.Text type="danger">
                  {t(`monitoring_reason.${run.error_code}`)}
                </Typography.Text>
              ) : (
                RUN_COUNTS.filter((key) => (run.counts[key] ?? 0) > 0)
                  .map((key) => t(`monitoring.runs.count_${key}`, { n: run.counts[key] }))
                  .join(' · ') || t('monitoring.runs.no_change')
              ),
          },
        ]}
      />
    </Flex>
  );
}

/**
 * REQ-INT-045 AC3(a): MonetX groups this connection has seen with no SupportX site. "Map to site"
 * adds one to the connection's site map through the ordinary connection change (If-Match on the
 * version read), so a change made elsewhere meanwhile is refused, never overwritten.
 */
function UnmappedGroups({ connection }: { connection: MonitoringConnection }) {
  const t = useLabel();
  const { message } = App.useApp();
  const groups = useUnmappedMonitoringGroups(connection.id);
  const update = useUpdateMonitoringConnection();
  const refusal = useRefusal();
  const [chosen, setChosen] = useState<Record<string, string | null>>({});
  const [errors, setErrors] = useState<string[] | null>(null);
  const [mapping, setMapping] = useState<string | null>(null);
  const items = groups.data ?? [];
  const map = (name: string) => {
    const site = chosen[name];
    if (site == null) return;
    setErrors(null);
    setMapping(name);
    update.mutate(
      {
        id: connection.id,
        version: connection.version,
        body: {
          name: connection.name,
          base_url: connection.base_url,
          enabled: connection.enabled,
          site_map: { ...connection.site_map, [name]: site },
        },
      },
      {
        onSuccess: () => void message.success(t('monitoring.unmapped.mapped')),
        onError: (error) => {
          setErrors(refusal(error));
        },
      },
    );
  };
  return (
    <Flex vertical gap={8} data-testid="monitoring-unmapped">
      <Typography.Text strong>{t('monitoring.unmapped.title')}</Typography.Text>
      <Typography.Text type="secondary">{t('monitoring.unmapped.help')}</Typography.Text>
      {groups.isLoading ? (
        <Typography.Text>{t('shell.loading')}</Typography.Text>
      ) : items.length === 0 ? (
        <Typography.Text type="secondary" data-testid="monitoring-unmapped-none">
          {t('monitoring.unmapped.none')}
        </Typography.Text>
      ) : (
        items.map((group) => (
          <Flex key={group.name} gap={8} wrap align="center" data-testid="monitoring-unmapped-row">
            {/* MonetX's own name: isolated, so it never reorders the right-to-left line. */}
            <Typography.Text style={{ flex: '1 1 160px' }}>
              <bdi>{group.name}</bdi>
            </Typography.Text>
            <Typography.Text type="secondary" style={{ flex: '1 1 160px' }}>
              {t('monitoring.unmapped.counts', {
                devices: group.devices,
                problems: group.problems,
              })}
            </Typography.Text>
            <div style={{ flex: '1 1 180px' }}>
              <SitePicker
                value={chosen[group.name] ?? null}
                onChange={(site) => {
                  setChosen((current) => ({ ...current, [group.name]: site }));
                }}
                placeholder={t('monitoring.unmapped.pick_site')}
                testId="monitoring-unmapped-site"
                ariaLabel={t('monitoring.unmapped.site_for', { name: group.name })}
              />
            </div>
            <Button
              disabled={chosen[group.name] == null}
              loading={update.isPending && mapping === group.name}
              onClick={() => {
                map(group.name);
              }}
              data-testid="monitoring-unmapped-map"
            >
              {t('monitoring.unmapped.map')}
            </Button>
          </Flex>
        ))
      )}
      {errors !== null && (
        <Alert
          type="error"
          showIcon
          data-testid="monitoring-unmapped-errors"
          message={errors.join(' ')}
        />
      )}
    </Flex>
  );
}

function ConnectionCard({ connection }: { connection: MonitoringConnection }) {
  return (
    <Card
      title={<bdi>{connection.name}</bdi>}
      data-testid={`monitoring-connection-${connection.id}`}
    >
      <Flex vertical gap={24}>
        <ConnectionSection connection={connection} />
        <UnmappedGroups connection={connection} />
        <KindMaps key={connection.version} connection={connection} />
        <WebhookSection connection={connection} />
        <PolicyForm connection={connection} />
      </Flex>
    </Card>
  );
}

export function MonitoringPage() {
  const t = useLabel();
  const manage = useAccess().can('monitoring.manage');
  const [addingOpen, setAddingOpen] = useState(false);
  const queryClient = useQueryClient();
  const connections = useMonitoringConnections(manage);
  useTenantChannel(
    (event) => {
      if (event.type === 'monitoring.connections_changed') {
        void queryClient.invalidateQueries({ queryKey: monitoringKeys.all });
      }
    },
    { covers: [monitoringKeys.all] },
  );
  if (!manage) {
    return <Alert type="info" showIcon message={t('monitoring.page.no_access')} />;
  }
  const items = connections.data ?? [];
  const adding = (
    <Card title={t('monitoring.connection.add_title')} data-testid="monitoring-connection-new">
      <ConnectionForm
        connection={null}
        onDone={() => {
          setAddingOpen(false);
        }}
      />
    </Card>
  );
  return (
    <Flex vertical gap={16} data-testid="monitoring-page">
      <Typography.Title level={3} style={{ margin: 0 }}>
        {t('monitoring.page.title')}
      </Typography.Title>
      <Typography.Paragraph type="secondary">{t('monitoring.page.intro')}</Typography.Paragraph>
      {addingOpen ? (
        adding
      ) : (
        <Button
          type="primary"
          onClick={() => {
            setAddingOpen(true);
          }}
          style={{ alignSelf: 'flex-start' }}
          data-testid="monitoring-connection-add"
        >
          {t('monitoring.connection.add')}
        </Button>
      )}
      {connections.isLoading ? (
        <Typography.Text>{t('shell.loading')}</Typography.Text>
      ) : items.length === 0 ? (
        <Empty description={t('monitoring.page.none')} />
      ) : (
        items.map((connection) => <ConnectionCard key={connection.id} connection={connection} />)
      )}
    </Flex>
  );
}
