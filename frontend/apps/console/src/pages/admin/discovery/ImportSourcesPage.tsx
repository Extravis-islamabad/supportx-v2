import { useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Empty,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Switch,
  Table,
  Typography,
} from 'antd';
import { useState } from 'react';

import {
  ApiError,
  discoveryKeys,
  targetFields,
  useImportSourceChange,
  useImportSourceCredential,
  useImportSourceRunAs,
  useImportSourceRuns,
  useImportSources,
  useImportTargets,
  useRunImportSourceNow,
  useSetImportSourceCredential,
  useSetImportSourceRunAsRole,
  type ImportSource,
  type ImportSourceInput,
  type ImportSourceRun,
  type ImportTarget,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import {
  Drawer,
  ServiceRolesSection,
  lengthLimit,
  ToneTag,
  WriteButton,
  reportError,
  useAccess,
  useDateTime,
  useLabel,
  type Tone,
} from '@supportx/ui';

// WP-065 I1 (ADR-059): discovery's import sources. A source says where rows come from (its
// connection), which records they become (a target), how columns map and match, and how often
// it runs, as its own identity "Import: <name>". `discovery.view` reads; `discovery.manage`
// changes, sets the credential and gives the identity roles. Live: `discovery.sources_changed`.

const CONNECTORS = ['rest', 'file_drop'] as const;
const MODES = ['add_update', 'add', 'update'] as const;
// Minutes between runs (60 to 10 080 on the server); null runs only when asked.
const SCHEDULES = [null, 60, 360, 1440, 10080] as const;
// A file drop's settings (WP-065 I2): the backend's closed list (domain/file_drop.py). The
// shared sheet reader takes the first sheet and finds a CSV's separator, so neither is asked.
const FILE_FORMATS = ['csv', 'xlsx'] as const;
const ENCODINGS = ['utf-8', 'utf-8-sig', 'windows-1256', 'iso-8859-1'] as const;

interface FileDrop {
  url: string;
  format: (typeof FILE_FORMATS)[number];
  header_row: number;
  encoding: (typeof ENCODINGS)[number];
}

function fileDropOf(settings: Record<string, unknown> | undefined): FileDrop {
  const value = settings ?? {};
  const pick = <T extends string>(found: unknown, allowed: readonly T[], fallback: T): T =>
    allowed.find((code) => code === found) ?? fallback;
  return {
    url: typeof value.url === 'string' ? value.url : '',
    format: pick(value.format, FILE_FORMATS, 'csv'),
    header_row: typeof value.header_row === 'number' ? value.header_row : 1,
    encoding: pick(value.encoding, ENCODINGS, 'utf-8'),
  };
}
const CREDENTIAL_TYPES = ['api_token', 'client_secret', 'password'] as const;
const STATUS_TONE: Record<string, Tone> = {
  queued: 'default',
  reading: 'info',
  running: 'info',
  checked: 'success',
  done: 'success',
  failed: 'error',
  cancelled: 'default',
};

// The targets with a name (ADR-061's registered ones); any other reads as "Other records",
// never its code (rule 5d).
const TARGETS = ['assets.asset', 'assets.consumable', 'assets.vendor'] as const;

function useTargetName() {
  const t = useLabel();
  return (code: string) =>
    (TARGETS as readonly string[]).includes(code)
      ? t(`import_target.${code}`)
      : t('import_target.other');
}

function useScheduleName() {
  const t = useLabel();
  return (minutes: number | null | undefined) =>
    minutes === null || minutes === undefined
      ? t('discovery.schedule.manual')
      : (SCHEDULES as readonly (number | null)[]).includes(minutes)
        ? t(`discovery.schedule.every_${String(minutes)}`)
        : t('discovery.schedule.custom');
}

interface Draft {
  name: string;
  connector: ImportSourceInput['connector'];
  target: string | null;
  mode: NonNullable<ImportSourceInput['mode']>;
  match_key: string | null;
  mapping: string[];
  schedule_minutes: number | null;
  enabled: boolean;
  drop: FileDrop;
}

function draftOf(row: ImportSource | null): Draft {
  return {
    name: row?.name ?? '',
    connector: (row?.connector ?? 'rest') as Draft['connector'],
    target: row?.target ?? null,
    mode: (row?.mode ?? 'add_update') as Draft['mode'],
    match_key: row?.match_key ?? null,
    mapping: row?.mapping ?? [''],
    schedule_minutes: row?.schedule_minutes ?? null,
    enabled: row?.enabled ?? true,
    drop: fileDropOf(row?.settings),
  };
}

export function ImportSourcesPage() {
  const t = useLabel();
  const access = useAccess();
  const queryClient = useQueryClient();
  const view = access.can('discovery.view');
  const manage = access.can('discovery.manage');
  const sources = useImportSources(view);
  const targetName = useTargetName();
  const scheduleName = useScheduleName();
  const dates = useDateTime();
  const [editing, setEditing] = useState<{ row: ImportSource | null; key: string }>();
  const [opened, setOpened] = useState<string>();
  useTenantChannel(
    (event) => {
      if (event.type === 'discovery.sources_changed') {
        void queryClient.invalidateQueries({ queryKey: discoveryKeys.all });
      }
    },
    { covers: [discoveryKeys.all] },
  );
  if (!view) {
    return <Alert type="info" showIcon message={t('discovery.page.no_access')} />;
  }
  const rows = sources.data ?? [];
  const shown = rows.find((row) => row.id === opened);
  return (
    <Flex vertical gap={12} data-testid="import-sources">
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {t('nav.admin_import_sources')}
        </Typography.Title>
        {manage && (
          <WriteButton
            type="primary"
            onClick={() => {
              setEditing({ row: null, key: crypto.randomUUID() });
            }}
            data-testid="import-source-add"
          >
            {t('discovery.add')}
          </WriteButton>
        )}
      </Flex>
      <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
        {t('discovery.page.help')}
      </Typography.Paragraph>
      <Table<ImportSource>
        size="small"
        rowKey="id"
        pagination={false}
        loading={sources.isLoading}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <Empty description={t('discovery.none')} /> }}
        columns={[
          {
            key: 'name',
            title: t('discovery.col.name'),
            render: (_: unknown, row: ImportSource) => (
              <Button
                type="link"
                style={{ padding: 0 }}
                onClick={() => {
                  setOpened(row.id);
                }}
                data-testid={`import-source-${row.id}`}
              >
                <bdi>{row.name}</bdi>
              </Button>
            ),
          },
          {
            key: 'connector',
            title: t('discovery.col.connector'),
            render: (_: unknown, row: ImportSource) =>
              t(`import_source_connector.${row.connector}`),
          },
          {
            key: 'target',
            title: t('discovery.col.target'),
            render: (_: unknown, row: ImportSource) => targetName(row.target),
          },
          {
            key: 'schedule',
            title: t('discovery.col.schedule'),
            render: (_: unknown, row: ImportSource) =>
              row.enabled ? scheduleName(row.schedule_minutes) : t('discovery.paused'),
          },
          {
            key: 'next',
            title: t('discovery.col.next_run'),
            render: (_: unknown, row: ImportSource) =>
              row.next_run_at === null ? '–' : dates.format(row.next_run_at),
          },
          {
            key: 'credential',
            title: t('discovery.col.credential'),
            render: (_: unknown, row: ImportSource) => (
              <ToneTag tone={row.has_credential ? 'success' : 'warning'}>
                {row.has_credential
                  ? t('discovery.credential.set')
                  : t('discovery.credential.none')}
              </ToneTag>
            ),
          },
        ]}
      />
      {editing !== undefined && (
        <SourceDialog
          row={editing.row}
          formKey={editing.key}
          onClose={() => {
            setEditing(undefined);
          }}
        />
      )}
      {shown !== undefined && (
        <SourceDrawer
          row={shown}
          manage={manage}
          onEdit={() => {
            setEditing({ row: shown, key: crypto.randomUUID() });
          }}
          onClose={() => {
            setOpened(undefined);
          }}
        />
      )}
    </Flex>
  );
}

function SourceDialog({
  row,
  formKey,
  onClose,
}: {
  row: ImportSource | null;
  formKey: string;
  onClose: () => void;
}) {
  const t = useLabel();
  const { message } = App.useApp();
  const targets = useImportTargets();
  const targetName = useTargetName();
  const scheduleName = useScheduleName();
  const change = useImportSourceChange();
  const [draft, setDraft] = useState<Draft>(() => draftOf(row));
  const [problem, setProblem] = useState<string | null>(null);
  const set = (patch: Partial<Draft>) => {
    setDraft((current) => ({ ...current, ...patch }));
  };
  const target: ImportTarget | undefined = (targets.data ?? []).find(
    (found) => found.code === draft.target,
  );
  const fields = targetFields(target);
  const fieldOptions = [
    { value: '', label: t('discovery.mapping.skip') },
    ...fields.map((field) => ({ value: field.key, label: t(field.label_key) })),
  ];
  const save = () => {
    if (draft.target === null) {
      setProblem(t('errors.field.import_target_unknown'));
      return;
    }
    const body: ImportSourceInput = {
      name: draft.name.trim(),
      connector: draft.connector,
      target: draft.target,
      mode: draft.mode,
      match_key: draft.match_key,
      mapping: draft.mapping,
      schedule_minutes: draft.schedule_minutes,
      enabled: draft.enabled,
      scope: row?.scope ?? {},
      settings:
        draft.connector === 'file_drop' ? { ...draft.drop, url: draft.drop.url.trim() } : {},
    };
    const done = {
      onSuccess: () => {
        void message.success(t('discovery.saved'));
        onClose();
      },
      onError: (error: unknown) => {
        if (error instanceof ApiError) {
          const field = error.fieldErrors[0];
          setProblem(
            field === undefined ? t(error.messageKey, error.params) : t(field.message_key),
          );
          return;
        }
        reportError(error);
      },
    };
    if (row === null) {
      change.mutate({ kind: 'create', key: formKey, body }, done);
    } else {
      change.mutate({ kind: 'update', id: row.id, version: row.version, body }, done);
    }
  };
  return (
    <Modal
      open
      width={680}
      title={row === null ? t('discovery.add') : t('discovery.edit', { name: row.name })}
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      onOk={save}
      onCancel={onClose}
      confirmLoading={change.isPending}
      destroyOnHidden
      data-testid="import-source-dialog"
    >
      <Form layout="vertical">
        {problem !== null && (
          <Alert type="error" showIcon message={problem} data-testid="import-source-problem" />
        )}
        <Form.Item label={t('discovery.col.name')} htmlFor="import-source-name" required>
          <Input
            id="import-source-name"
            count={lengthLimit(100)}
            value={draft.name}
            onChange={(event) => {
              set({ name: event.target.value });
            }}
            data-testid="import-source-name"
          />
        </Form.Item>
        <Flex gap={12} wrap>
          <Form.Item
            label={t('discovery.col.connector')}
            htmlFor="import-source-connector"
            style={{ flex: '1 1 200px' }}
          >
            <Select
              id="import-source-connector"
              value={draft.connector}
              options={CONNECTORS.map((code) => ({
                value: code,
                label: t(`import_source_connector.${code}`),
              }))}
              onChange={(connector: Draft['connector']) => {
                set({ connector });
              }}
              data-testid="import-source-connector"
            />
          </Form.Item>
          <Form.Item
            label={t('discovery.col.target')}
            htmlFor="import-source-target"
            required
            style={{ flex: '1 1 200px' }}
          >
            <Select
              id="import-source-target"
              loading={targets.isLoading}
              value={draft.target}
              options={(targets.data ?? []).map((found) => ({
                value: found.code,
                label: targetName(found.code),
              }))}
              onChange={(code: string) => {
                set({ target: code, match_key: null, mapping: [''] });
              }}
              data-testid="import-source-target"
            />
          </Form.Item>
        </Flex>
        <Flex gap={12} wrap>
          <Form.Item
            label={t('discovery.field.mode')}
            htmlFor="import-source-mode"
            style={{ flex: '1 1 200px' }}
          >
            <Select
              id="import-source-mode"
              value={draft.mode}
              options={MODES.map((code) => ({ value: code, label: t(`import_mode.${code}`) }))}
              onChange={(mode: Draft['mode']) => {
                set({ mode });
              }}
            />
          </Form.Item>
          <Form.Item
            label={t('discovery.field.match_key')}
            htmlFor="import-source-match"
            style={{ flex: '1 1 200px' }}
          >
            <Select
              id="import-source-match"
              allowClear
              value={draft.match_key}
              options={fields
                .filter((field) => field.match_key)
                .map((field) => ({ value: field.key, label: t(field.label_key) }))}
              onChange={(key: string | undefined) => {
                set({ match_key: key ?? null });
              }}
              data-testid="import-source-match"
            />
          </Form.Item>
        </Flex>
        {draft.connector === 'file_drop' && (
          <FileDropFields
            drop={draft.drop}
            onChange={(drop) => {
              set({ drop: { ...draft.drop, ...drop } });
            }}
          />
        )}
        <Form.Item label={t('discovery.field.mapping')} extra={t('discovery.mapping.help')}>
          <Flex vertical gap={6} data-testid="import-source-mapping">
            {draft.mapping.map((key, index) => (
              // The column's position is its identity: a mapping is an ordered list.
              <Flex key={index} gap={8} align="center">
                <Typography.Text style={{ minWidth: 96 }}>
                  {t('discovery.mapping.column', { n: index + 1 })}
                </Typography.Text>
                <Select
                  style={{ flex: 1 }}
                  value={key}
                  options={fieldOptions}
                  aria-label={t('discovery.mapping.column', { n: index + 1 })}
                  disabled={target === undefined}
                  onChange={(value: string) => {
                    set({ mapping: draft.mapping.map((k, at) => (at === index ? value : k)) });
                  }}
                  data-testid={`import-source-column-${String(index)}`}
                />
                <Button
                  type="text"
                  disabled={draft.mapping.length === 1}
                  onClick={() => {
                    set({ mapping: draft.mapping.filter((_, at) => at !== index) });
                  }}
                >
                  {t('discovery.mapping.remove')}
                </Button>
              </Flex>
            ))}
            <Button
              disabled={target === undefined || draft.mapping.length >= 40}
              onClick={() => {
                set({ mapping: [...draft.mapping, ''] });
              }}
              data-testid="import-source-column-add"
            >
              {t('discovery.mapping.add')}
            </Button>
          </Flex>
        </Form.Item>
        <Flex gap={12} wrap align="center">
          <Form.Item
            label={t('discovery.col.schedule')}
            htmlFor="import-source-schedule"
            style={{ flex: '1 1 200px' }}
          >
            <Select
              id="import-source-schedule"
              value={draft.schedule_minutes ?? 'manual'}
              options={SCHEDULES.map((minutes) => ({
                value: minutes ?? 'manual',
                label: scheduleName(minutes),
              }))}
              onChange={(value: number | 'manual') => {
                set({ schedule_minutes: value === 'manual' ? null : value });
              }}
              data-testid="import-source-schedule"
            />
          </Form.Item>
          <Form.Item label={t('discovery.field.enabled')} htmlFor="import-source-enabled">
            <Switch
              id="import-source-enabled"
              checked={draft.enabled}
              onChange={(enabled) => {
                set({ enabled });
              }}
            />
          </Form.Item>
        </Flex>
      </Form>
    </Modal>
  );
}

function FileDropFields({
  drop,
  onChange,
}: {
  drop: FileDrop;
  onChange: (drop: Partial<FileDrop>) => void;
}) {
  const t = useLabel();
  return (
    <Flex vertical data-testid="import-source-file-drop">
      <Form.Item
        label={t('discovery.field.url')}
        htmlFor="import-source-url"
        extra={t('discovery.field.url_help')}
        required
      >
        <Input
          id="import-source-url"
          dir="ltr"
          inputMode="url"
          count={lengthLimit(2048)}
          value={drop.url}
          onChange={(event) => {
            onChange({ url: event.target.value });
          }}
          data-testid="import-source-url"
        />
      </Form.Item>
      <Flex gap={12} wrap>
        <Form.Item
          label={t('discovery.field.format')}
          htmlFor="import-source-format"
          style={{ flex: '1 1 160px' }}
        >
          <Select
            id="import-source-format"
            value={drop.format}
            options={FILE_FORMATS.map((code) => ({
              value: code,
              label: t(`import_file_format.${code}`),
            }))}
            onChange={(format: FileDrop['format']) => {
              onChange({ format });
            }}
            data-testid="import-source-format"
          />
        </Form.Item>
        <Form.Item
          label={t('discovery.field.header_row')}
          htmlFor="import-source-header-row"
          style={{ flex: '0 1 140px' }}
        >
          <InputNumber
            id="import-source-header-row"
            min={1}
            max={1000}
            precision={0}
            value={drop.header_row}
            onChange={(value) => {
              onChange({ header_row: value ?? 1 });
            }}
            style={{ width: '100%' }}
            data-testid="import-source-header-row"
          />
        </Form.Item>
        <Form.Item
          label={t('discovery.field.encoding')}
          htmlFor="import-source-encoding"
          style={{ flex: '1 1 200px' }}
        >
          <Select
            id="import-source-encoding"
            value={drop.encoding}
            disabled={drop.format === 'xlsx'}
            options={ENCODINGS.map((code) => ({
              value: code,
              label: t(`import_file_encoding.${code}`),
            }))}
            onChange={(encoding: FileDrop['encoding']) => {
              onChange({ encoding });
            }}
            data-testid="import-source-encoding"
          />
        </Form.Item>
      </Flex>
      <Typography.Text type="secondary" style={{ marginBlockEnd: 16 }}>
        {t('discovery.field.file_help')}
      </Typography.Text>
    </Flex>
  );
}

function SourceDrawer({
  row,
  manage,
  onEdit,
  onClose,
}: {
  row: ImportSource;
  manage: boolean;
  onEdit: () => void;
  onClose: () => void;
}) {
  const t = useLabel();
  const { modal, message } = App.useApp();
  const change = useImportSourceChange();
  const runNow = useRunImportSourceNow();
  const [dryRun, setDryRun] = useState(false);
  const remove = () => {
    void modal.confirm({
      title: t('discovery.remove.title', { name: row.name }),
      content: t('discovery.remove.body'),
      okText: t('discovery.remove.ok'),
      okButtonProps: { danger: true },
      cancelText: t('actions.cancel'),
      onOk: () =>
        change.mutateAsync({ kind: 'remove', id: row.id, version: row.version }).then(() => {
          onClose();
        }, reportError),
    });
  };
  const run = () => {
    runNow.mutate(
      { id: row.id, dryRun },
      {
        onSuccess: () => void message.success(t('discovery.run.queued')),
        onError: (error) => {
          if (error instanceof ApiError) {
            void message.error(t(error.messageKey, error.params));
            return;
          }
          reportError(error);
        },
      },
    );
  };
  return (
    <Drawer
      open
      width={640}
      title={<bdi>{row.name}</bdi>}
      onClose={onClose}
      destroyOnHidden
      data-testid="import-source-drawer"
      extra={
        manage && (
          <Flex gap={8} wrap>
            <Button onClick={onEdit} data-testid="import-source-edit">
              {t('actions.edit')}
            </Button>
            <Button danger onClick={remove} data-testid="import-source-remove">
              {t('discovery.remove.ok')}
            </Button>
          </Flex>
        )
      }
    >
      <Flex vertical gap={16}>
        {manage && (
          <Card size="small" title={t('discovery.run.title')}>
            <Flex gap={12} align="center" wrap>
              <WriteButton
                type="primary"
                loading={runNow.isPending}
                disabled={!row.enabled}
                onClick={run}
                data-testid="import-source-run"
              >
                {t('discovery.run.now')}
              </WriteButton>
              <Checkbox
                checked={dryRun}
                onChange={(event) => {
                  setDryRun(event.target.checked);
                }}
              >
                {t('discovery.run.dry')}
              </Checkbox>
            </Flex>
          </Card>
        )}
        {manage && <CredentialCard row={row} />}
        <RunAsCard row={row} manage={manage} />
        <RunsCard row={row} />
      </Flex>
    </Drawer>
  );
}

function CredentialCard({ row }: { row: ImportSource }) {
  const t = useLabel();
  const dates = useDateTime();
  const { message } = App.useApp();
  const info = useImportSourceCredential(row.id, row.has_credential);
  const save = useSetImportSourceCredential();
  const [type, setType] = useState<(typeof CREDENTIAL_TYPES)[number]>('api_token');
  const [value, setValue] = useState('');
  const store = () => {
    save.mutate(
      { id: row.id, version: row.version, body: { secret_type: type, value } },
      {
        onSuccess: () => {
          setValue(''); // the value leaves memory once it is stored
          void message.success(t('discovery.credential.saved'));
        },
        onError: reportError,
      },
    );
  };
  return (
    <Card
      size="small"
      title={t('discovery.credential.title')}
      data-testid="import-source-credential"
    >
      <Flex vertical gap={8}>
        <Typography.Text type="secondary">
          {info.data === undefined
            ? t('discovery.credential.none')
            : t('discovery.credential.set_at', {
                type: t(`secret_type.${info.data.secret_type}`),
                at: dates.format(info.data.set_at),
              })}
        </Typography.Text>
        <Flex gap={8} wrap>
          <Select
            style={{ minWidth: 180 }}
            value={type}
            aria-label={t('discovery.credential.type')}
            options={CREDENTIAL_TYPES.map((code) => ({
              value: code,
              label: t(`secret_type.${code}`),
            }))}
            onChange={setType}
          />
          <Input.Password
            style={{ flex: '1 1 220px' }}
            autoComplete="new-password"
            value={value}
            count={lengthLimit(4000)}
            aria-label={t('discovery.credential.value')}
            visibilityToggle={false}
            onChange={(event) => {
              setValue(event.target.value);
            }}
            data-testid="import-source-credential-value"
          />
          <WriteButton
            loading={save.isPending}
            disabled={value.trim() === ''}
            onClick={store}
            data-testid="import-source-credential-save"
          >
            {row.has_credential
              ? t('discovery.credential.replace')
              : t('discovery.credential.save')}
          </WriteButton>
        </Flex>
      </Flex>
    </Card>
  );
}

function RunAsCard({ row, manage }: { row: ImportSource; manage: boolean }) {
  const t = useLabel();
  const runAs = useImportSourceRunAs(row.id, manage);
  const set = useSetImportSourceRunAsRole();
  if (!manage || runAs.data === undefined) return null;
  const change = (roleId: string, held: boolean) => {
    set.mutate({ id: row.id, roleId, held }, { onError: reportError });
  };
  return (
    <Card size="small" title={t('discovery.run_as.title')}>
      <ServiceRolesSection
        data={runAs.data}
        readOnly={!manage}
        pending={set.isPending}
        onGive={(roleId) => {
          change(roleId, true);
        }}
        onTake={(roleId) => {
          change(roleId, false);
        }}
        notMade={t('discovery.run_as.help')}
        help={
          <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
            {t('discovery.run_as.help')}
          </Typography.Paragraph>
        }
        testId="import-source-run-as"
      />
    </Card>
  );
}

function RunsCard({ row }: { row: ImportSource }) {
  const t = useLabel();
  const dates = useDateTime();
  const runs = useImportSourceRuns(row.id);
  return (
    <Card size="small" title={t('discovery.runs.title')}>
      <Table<ImportSourceRun>
        size="small"
        rowKey="id"
        pagination={false}
        loading={runs.isLoading}
        dataSource={runs.data?.items ?? []}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <Empty description={t('discovery.runs.none')} /> }}
        data-testid="import-source-runs"
        columns={[
          {
            key: 'when',
            title: t('discovery.runs.when'),
            render: (_: unknown, run: ImportSourceRun) => dates.format(run.created_at),
          },
          {
            key: 'status',
            title: t('discovery.runs.status'),
            render: (_: unknown, run: ImportSourceRun) => (
              <Flex vertical gap={2}>
                <ToneTag tone={STATUS_TONE[run.status] ?? 'default'}>
                  {t(`import_status.${run.status}`)}
                </ToneTag>
                {run.failure !== null && (
                  <Typography.Text type="danger">{t(`errors.${run.failure}`)}</Typography.Text>
                )}
              </Flex>
            ),
          },
          {
            key: 'counts',
            title: t('discovery.runs.counts'),
            render: (_: unknown, run: ImportSourceRun) =>
              t('discovery.runs.count_line', {
                created: run.created,
                updated: run.updated,
                failed: run.failed,
                review: run.needs_review,
              }),
          },
        ]}
      />
    </Card>
  );
}
