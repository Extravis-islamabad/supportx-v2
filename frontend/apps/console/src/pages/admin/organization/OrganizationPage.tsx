import { useListFormat } from '@supportx/labels';
import { PlusOutlined } from '@ant-design/icons';
import {
  Alert,
  App,
  Button,
  Modal,
  Flex,
  Form,
  Input,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Divider,
  Typography,
} from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { useLayoutEffect, useMemo, useState, type ReactNode } from 'react';
import { Navigate, useNavigate, useParams } from 'react-router';

import {
  ApiError,
  queryKeys,
  useSlaCalendars,
  useStructure,
  useStructureChange,
  useUser,
  useUsers,
  type StructureKind,
  useSession,
  groupUsedBy,
  type GroupUsedBy,
} from '@supportx/api-client';
import {
  ConflictDialog,
  Drawer,
  FormProblem,
  lengthLimit,
  markHandled,
  NoAccess,
  reportError,
  Tabs,
  ToneTag,
  useAccess,
  useConflict,
  useFormProblem,
  useLabel,
  useReportUnsaved,
  useLicence,
} from '@supportx/ui';

import { refreshList, useListChannel } from '@supportx/realtime';

import { useEsm } from '../../../useEsm';
import { CostCentresTab } from '../../costCentres/CostCentresTab';
import { GroupMembersAvailability } from '../../../GroupMembersAvailability';
import { GroupNotificationsSection } from '../notifications/GroupNotificationsSection';
import { useDiscardGuard } from '../../../discardGuard';

type Row = {
  id: string;
  version: number;
  disabled: boolean;
  name?: string;
  is_default?: boolean;
} & Record<string, unknown>;

type FieldKind =
  | 'text'
  | 'textarea'
  | 'language'
  | 'timezone'
  | 'site'
  | 'sites'
  | 'person'
  | 'parent'
  | 'desk'
  | 'calendar';

interface FieldSpec {
  name: string;
  kind: FieldKind;
  max?: number;
  required?: boolean;
  /** Only when adding (a desk's code never changes). */
  createOnly?: boolean;
}

const FIELDS: Record<StructureKind, FieldSpec[]> = {
  sites: [
    { name: 'name', kind: 'text', max: 200, required: true },
    { name: 'description', kind: 'textarea', max: 2000 },
    { name: 'region', kind: 'text', max: 100 },
    { name: 'time_zone', kind: 'timezone' },
    { name: 'calendar_id', kind: 'calendar' },
    { name: 'default_language', kind: 'language' },
    { name: 'address', kind: 'textarea', max: 1000 },
    { name: 'phone', kind: 'text', max: 50 },
    { name: 'email', kind: 'text', max: 320 },
  ],
  groups: [
    { name: 'name', kind: 'text', max: 200, required: true },
    { name: 'description', kind: 'textarea', max: 2000 },
    { name: 'lead_id', kind: 'person' },
    { name: 'site_ids', kind: 'sites' },
    { name: 'calendar_id', kind: 'calendar' },
    { name: 'email', kind: 'text', max: 320 },
    { name: 'sender_name', kind: 'text', max: 200 },
    { name: 'desk_id', kind: 'desk' },
  ],
  departments: [
    { name: 'name', kind: 'text', max: 200, required: true },
    { name: 'code', kind: 'text', max: 50 },
    { name: 'site_id', kind: 'site' },
    { name: 'head_id', kind: 'person' },
    { name: 'parent_id', kind: 'parent' },
    { name: 'description', kind: 'textarea', max: 2000 },
  ],
  desks: [{ name: 'code', kind: 'text', max: 50, required: true, createOnly: true }],
};

const KINDS: { kind: StructureKind; view: string; manage: string; feature?: 'esm' }[] = [
  { kind: 'sites', view: 'sites.view', manage: 'sites.manage' },
  { kind: 'departments', view: 'departments.view', manage: 'departments.manage' },
  { kind: 'groups', view: 'groups.view', manage: 'groups.manage' },
  // Desks are for enterprise service management (ESM): shown only with the feature (D-061).
  // Desks: the organisation's configure right (WP-042), or settings.manage for every area.
  { kind: 'desks', view: 'groups.view', manage: 'config.organisation', feature: 'esm' },
];

/** Admin › Organisation (WP-021): sites, departments, support groups and desks. */
export function OrganizationPage() {
  const t = useLabel();
  const { can } = useAccess();
  const esm = useEsm();
  const navigate = useNavigate();
  const { section } = useParams();
  // Desks need the ESM licence and the `esm` release flag (D-226: hidden for the POC).
  const tabs = KINDS.filter((k) => can(k.view) && (k.feature === undefined || esm));
  // WP-065 B7 (D-231): cost centres and their financial owners, for those who keep them.
  const costCentres = can('cost_centres.manage');
  const keys = [...tabs.map((k) => k.kind as string), ...(costCentres ? ['cost_centres'] : [])];
  const first = keys[0];
  if (first === undefined) return <NoAccess titleKey="nav.admin_organization" />;
  if (section === undefined || !keys.includes(section))
    return <Navigate to={`/admin/organization/${first}`} replace />;
  return (
    <Tabs
      activeKey={section}
      onChange={(key) => void navigate(`/admin/organization/${key}`)}
      items={[
        ...tabs.map((k) => ({
          key: k.kind,
          label: t(`organization.${k.kind}`),
          children: (
            <UnitsTab
              kind={k.kind}
              editable={can(k.manage) || (k.kind === 'desks' && can('settings.manage'))}
            />
          ),
        })),
        ...(costCentres
          ? [
              {
                key: 'cost_centres',
                label: t('organization.cost_centres'),
                children: <CostCentresTab />,
              },
            ]
          : []),
      ]}
    />
  );
}

/** A text field an admin typed (shown as written). */
function typedText(row: Row, name: string): string {
  const value = row[name];
  return typeof value === 'string' ? value : '';
}

function unitName(row: Row, t: ReturnType<typeof useLabel>, language: string): string {
  if (typeof row.name === 'string') return row.name;
  const labels = row.labels as Record<string, string> | undefined;
  return labels?.[language] ?? labels?.en ?? t(`desk.${String(row.code)}`);
}

function UnitsTab({ kind, editable }: { kind: StructureKind; editable: boolean }) {
  const t = useLabel();
  const listFormat = useListFormat();
  const { message } = App.useApp();
  const rows = useStructure(kind);
  const { remove } = useStructureChange(kind);
  // A person's site changing changes a site's people count: follow the people list (live, §8).
  const { can } = useAccess();
  const queryClient = useQueryClient();
  useListChannel(
    kind === 'sites' && can('users.view') ? 'users' : null,
    (message) => {
      if (message.covered !== true) refreshList(queryClient, queryKeys.access.units('sites'));
    },
    { covers: [queryKeys.access.units('sites')] },
  );
  const [editing, setEditing] = useState<Row | 'new'>();
  // Live: a change by another admin arrives as organization.structure_changed on the tenant's
  // channel; ConsoleLayout refreshes these lists.
  const sites = useStructure('sites', kind === 'groups' || kind === 'departments');
  const siteName = useMemo(
    () => new Map((sites.data ?? []).map((s) => [s.id, s.name])),
    [sites.data],
  );
  const data = (rows.data ?? []) as unknown as Row[];
  const language = document.documentElement.lang || 'en';

  // A unit someone changed before it was removed (409): the shared dialog (QA WP-029 BUG-05).
  const conflict = useConflict();
  const [removing, setRemoving] = useState<Row>();
  const live = data.find((r) => r.id === removing?.id);
  const removeRow = (row: Row, version = row.version) => {
    remove.mutate(
      { id: row.id, version },
      {
        onSuccess: () => {
          void message.success(t('organization.removed', { name: unitName(row, t, language) }));
        },
        onError: (error) => {
          if (error instanceof ApiError && error.code.endsWith('_in_use')) {
            // Say what still uses it, so the admin knows to make it inactive instead.
            const uses = listFormat(
              Object.entries(error.params).map(([what, count]) =>
                t(`organization.uses.${what}`, { count: Number(count) }),
              ),
              'conjunction',
            );
            markHandled(error); // said here, with what still uses it
            void message.warning(t('organization.in_use', { uses }));
            return;
          }
          if (conflict.take(error)) {
            setRemoving(row);
            return;
          }
          reportError(error);
        },
      },
    );
  };

  return (
    <Space direction="vertical" size="middle" style={{ width: '100%' }}>
      <Flex justify="space-between" align="baseline" wrap gap={8}>
        <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
          {t(`organization.${kind}.explain`)}
        </Typography.Paragraph>
        {editable && (
          <Button
            type="primary"
            icon={<PlusOutlined />}
            onClick={() => {
              setEditing('new');
            }}
            data-testid={`${kind}-add`}
          >
            {t(`organization.${kind}.add`)}
          </Button>
        )}
      </Flex>
      <Table<Row>
        rowKey="id"
        loading={rows.isPending}
        dataSource={data}
        pagination={false}
        data-testid={`${kind}-table`}
        onRow={(row) => ({
          onClick: () => {
            if (editable) setEditing(row);
          },
          style: editable ? { cursor: 'pointer' } : undefined,
          'data-testid': `${kind}-row-${unitName(row, t, language)}`,
        })}
        columns={[
          {
            key: 'name',
            title: t('organization.col.name'),
            render: (_, row) => (
              <Flex gap={6} wrap align="center">
                <bdi>{unitName(row, t, language)}</bdi>
                {row.is_default === true && (
                  <ToneTag tone="info">{t('organization.default')}</ToneTag>
                )}
                {row.disabled && <ToneTag tone="warning">{t('organization.inactive')}</ToneTag>}
              </Flex>
            ),
          },
          ...(kind === 'departments'
            ? [
                {
                  key: 'code',
                  title: t('organization.field.code'),
                  // A department code is the admin's own text (like a name), not a system code.
                  render: (_: unknown, row: Row) => <bdi>{typedText(row, 'code')}</bdi>,
                },
              ]
            : []),
          ...(kind === 'groups' || kind === 'departments'
            ? [
                {
                  key: 'sites',
                  // One site per department, several per group (QA WP-021 C1).
                  title: t(
                    kind === 'departments'
                      ? 'organization.field.site_id'
                      : 'organization.field.site_ids',
                  ),
                  render: (_: unknown, row: Row) => {
                    const ids =
                      (row.site_ids as string[] | undefined) ??
                      (row.site_id ? [row.site_id as string] : []);
                    return listFormat(ids.map((id) => siteName.get(id) ?? ''));
                  },
                },
              ]
            : []),
          // PEO-01: a site's people (their own site) and who has access to it (the `site` scope)
          // are different things; each column says which one it counts.
          ...(kind === 'sites'
            ? [
                {
                  key: 'people',
                  title: t('organization.col.people'),
                  render: (_: unknown, row: Row) => Number(row.people_count ?? 0),
                },
              ]
            : []),
          ...(kind === 'sites' || kind === 'groups'
            ? [
                {
                  key: 'members',
                  title: t(
                    kind === 'sites' ? 'organization.col.site_access' : 'organization.col.members',
                  ),
                  render: (_: unknown, row: Row) => (row.member_ids as string[]).length,
                },
              ]
            : []),
          ...(editable && kind !== 'desks'
            ? [
                {
                  key: 'actions',
                  title: <span className="sr-only">{t('organization.col.actions')}</span>,
                  render: (_: unknown, row: Row) =>
                    row.is_default === true ? null : (
                      <Popconfirm
                        title={t('organization.remove.confirm', {
                          name: unitName(row, t, language),
                        })}
                        okText={t('organization.remove')}
                        cancelText={t('actions.cancel')}
                        onConfirm={() => {
                          removeRow(row);
                        }}
                        onPopupClick={(event) => {
                          event.stopPropagation();
                        }}
                      >
                        <Button
                          danger
                          size="small"
                          onClick={(event) => {
                            event.stopPropagation();
                          }}
                          data-testid={`${kind}-remove-${unitName(row, t, language)}`}
                        >
                          {t('organization.remove')}
                        </Button>
                      </Popconfirm>
                    ),
                },
              ]
            : []),
        ]}
      />
      <ConflictDialog
        open={conflict.open}
        error={conflict.error}
        fieldLabel={(field) => t(`organization.field.${field}`)}
        opened={unitView(kind, removing)}
        latest={unitView(kind, live)}
        onReload={() => {
          conflict.clear();
          setRemoving(undefined);
        }}
        onKeepMine={() => {
          conflict.clear();
          if (live !== undefined) removeRow(live, conflict.latestVersion ?? live.version);
          setRemoving(undefined);
        }}
      />
      <UnitEditor
        kind={kind}
        row={editing === 'new' ? undefined : editing}
        open={editing !== undefined}
        latest={
          editing === 'new' || editing === undefined
            ? undefined
            : data.find((r) => r.id === editing.id)
        }
        onClose={() => {
          setEditing(undefined);
        }}
      />
    </Space>
  );
}

function initial(kind: StructureKind, row: Row | undefined): Record<string, unknown> {
  if (row === undefined) return kind === 'groups' ? { site_ids: [] } : {};
  const values: Record<string, unknown> = { disabled: row.disabled };
  for (const field of FIELDS[kind]) values[field.name] = row[field.name] ?? null;
  if (kind === 'desks') {
    const labels = (row.labels as Record<string, string> | undefined) ?? {};
    values.label_en = labels.en ?? '';
    values.label_ar = labels.ar ?? '';
    values.label_ur = labels.ur ?? '';
  }
  return values;
}

/**
 * A unit's form values with every field named: the record's, else empty. The form's store
 * outlives the drawer's content, and antd merges a remounted form's `initialValues` UNDER what the
 * store still holds, so a field left out would keep the last record's value (VMQA-45).
 */
function formValues(kind: StructureKind, row: Row | undefined): Record<string, unknown> {
  const empty: Record<string, unknown> = { disabled: false };
  for (const field of FIELDS[kind]) empty[field.name] = null;
  if (kind === 'desks') Object.assign(empty, { label_en: '', label_ar: '', label_ur: '' });
  return { ...empty, ...initial(kind, row) };
}

/** What a person edits of a unit, by the form's field names, for the conflict dialog. */
function unitView(kind: StructureKind, row: Row | undefined): object | undefined {
  if (row === undefined) return undefined;
  const names = [...FIELDS[kind].map((field) => field.name), 'disabled'];
  if (kind === 'desks') names.push('labels');
  return Object.fromEntries(names.map((name) => [name, row[name] ?? null]));
}

/** Add or change one unit. Keeps the version it opened; a save elsewhere shows the conflict. */
function UnitEditor({
  kind,
  row,
  latest,
  open,
  onClose,
}: {
  kind: StructureKind;
  row: Row | undefined;
  latest: Row | undefined;
  open: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const { can } = useAccess();
  const licence = useLicence();
  const esm = useEsm();
  // The working calendar (WP-025) only for people who may see SLA set-up; never sent otherwise,
  // so saving a site cannot clear a calendar someone else chose. A group's desk only while desks
  // are shown (D-226); hidden, it is never sent, so the group keeps the desk it has.
  const fields = FIELDS[kind].filter(
    (field) =>
      (field.kind !== 'calendar' || (licence.has('sla') && can('sla.view'))) &&
      (field.kind !== 'desk' || esm),
  );
  const me = useSession().data?.user.id;
  const { message } = App.useApp();
  const { create, update } = useStructureChange(kind);
  const [form] = Form.useForm<Record<string, unknown>>();
  const [problems, setProblems] = useState<Record<string, string>>({});
  // A refusal with no field to point at (a rule, a limit) is shown above Save (QA WP-029 BUG-02).
  const problem = useFormProblem();
  const [conflict, setConflict] = useState<unknown>();
  // REQ-ADM-032 (D-236): disabling a group first shows what would still route to it. A warning,
  // never a refusal: the save waits for the person's yes.
  const [routing, setRouting] = useState<{
    found: Record<string, GroupUsedBy>;
    values: Record<string, unknown>;
    at: number | undefined;
  }>();
  const [version, setVersion] = useState<number | undefined>(row?.version);
  const [opened, setOpened] = useState<string | undefined>(row?.id);
  // The unit as this form is based on it: the conflict dialog compares it with the live one
  // (units keep no field history, so the server cannot name the fields: QA WP-029 BUG-05).
  const [base, setBase] = useState<Row | undefined>(row);
  // Unsaved input (QA P1-03): asked about before closing, Esc or leaving the page, and never
  // kept for the next opening (the form store outlives the drawer's content).
  const [dirty, setDirty] = useState(false);
  const closed = () => {
    form.resetFields();
    setDirty(false);
    onClose();
  };
  const close = useDiscardGuard(dirty, closed);
  useReportUnsaved(open && dirty);
  if (row?.id !== opened) {
    setOpened(row?.id);
    setVersion(row?.version);
    setBase(row);
    setProblems({});
    problem.clear();
  }
  // Each opening shows its own record (VMQA-45): set before paint, so the last one never shows.
  useLayoutEffect(() => {
    if (open)
      form.setFieldsValue(formValues(kind, row) as Parameters<typeof form.setFieldsValue>[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per opening of a record, not on every live update of it (the stale banner covers those)
  }, [open, row?.id, kind, form]);
  const stale = latest !== undefined && version !== undefined && latest.version !== version;

  const body = (values: Record<string, unknown>) => {
    const out: Record<string, unknown> = {};
    for (const field of fields) {
      if (row !== undefined && field.createOnly) continue;
      const value = values[field.name];
      out[field.name] = typeof value === 'string' && value.trim() === '' ? null : (value ?? null);
    }
    if (kind === 'desks') {
      const labels: Record<string, string> = {};
      for (const language of ['en', 'ar', 'ur']) {
        const label = values[`label_${language}`];
        if (typeof label === 'string' && label.trim() !== '') labels[language] = label.trim();
      }
      out.labels = labels;
    }
    if (row !== undefined) out.disabled = values.disabled === true;
    return out;
  };

  const failed = (error: unknown) => {
    if (error instanceof ApiError && error.isConflict && error.code === 'version_conflict') {
      setConflict(error);
      return;
    }
    if (error instanceof ApiError && error.status === 422 && error.fieldErrors.length > 0) {
      markHandled(error);
      setProblems(
        Object.fromEntries(
          error.fieldErrors.map((f) => [
            f.field.replace(/^body\./, '').replace(/^labels.*/, 'label_en'),
            t(f.message_key, f.params ?? {}),
          ]),
        ),
      );
      return;
    }
    problem.show(error);
  };

  const save = (values: Record<string, unknown>, at = version, confirmed = false) => {
    setProblems({});
    problem.clear();
    const disabling = kind === 'groups' && row !== undefined && !row.disabled;
    if (disabling && values.disabled === true && !confirmed) {
      groupUsedBy(row.id).then((found) => {
        if (Object.keys(found).length === 0) save(values, at, true);
        else setRouting({ found, values, at });
      }, failed);
      return;
    }
    const done = () => {
      void message.success(t('common.saved'));
      closed();
    };
    if (row === undefined) {
      create.mutate(body(values) as never, { onSuccess: done, onError: failed });
    } else {
      update.mutate(
        { id: row.id, version: at ?? row.version, body: body(values) },
        { onSuccess: done, onError: failed },
      );
    }
  };

  const help = (name: string) =>
    problems[name] === undefined ? {} : { validateStatus: 'error' as const, help: problems[name] };

  return (
    <Drawer
      open={open}
      onClose={close}
      width={520}
      destroyOnHidden
      title={row === undefined ? t(`organization.${kind}.add`) : t(`organization.${kind}.edit`)}
      data-testid={`${kind}-editor`}
    >
      <Modal
        open={routing !== undefined}
        destroyOnHidden
        title={t('organization.group.disable.title')}
        okText={t('organization.group.disable.confirm')}
        okButtonProps={{ danger: true }}
        onOk={() => {
          if (routing !== undefined) save(routing.values, routing.at, true);
          setRouting(undefined);
        }}
        onCancel={() => {
          setRouting(undefined);
        }}
        data-testid="group-disable-warning"
      >
        <Flex vertical gap={8}>
          {Object.entries(routing?.found ?? {}).map(([what, use]) => (
            <Flex vertical gap={4} key={what}>
              {use.fallback && (
                <Typography.Text strong data-testid="group-disable-fallback">
                  {t('organization.group.disable.fallback')}
                </Typography.Text>
              )}
              {use.count > 0 && (
                <>
                  <Typography.Text>{t('organization.group.disable.intro')}</Typography.Text>
                  {use.names === null ? (
                    <Typography.Text type="secondary" data-testid="group-disable-hidden">
                      {t('organization.group.disable.hidden', { count: use.count })}
                    </Typography.Text>
                  ) : (
                    <ul
                      style={{ margin: 0, paddingInlineStart: 20 }}
                      data-testid={`group-disable-${what}`}
                    >
                      {use.names.map((name) => (
                        <li key={name}>
                          <bdi>{name}</bdi>
                        </li>
                      ))}
                      {use.count > use.names.length && (
                        <li>
                          {t('organization.group.disable.more', {
                            count: use.count - use.names.length,
                          })}
                        </li>
                      )}
                    </ul>
                  )}
                </>
              )}
            </Flex>
          ))}
        </Flex>
      </Modal>
      {stale && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message={t('organization.changed_elsewhere')}
          data-testid="unit-stale"
        />
      )}
      <Form
        form={form}
        layout="vertical"
        initialValues={initial(kind, row)}
        onValuesChange={() => {
          setDirty(true);
        }}
        onFinish={(values) => {
          save(values);
        }}
      >
        {fields
          .filter((field) => row === undefined || !field.createOnly)
          .map((field) => (
            <Form.Item
              key={field.name}
              name={field.name}
              label={t(`organization.field.${field.name}`)}
              required={field.required}
              {...help(field.name)}
            >
              <FieldInput field={field} unitId={row?.id} />
            </Form.Item>
          ))}
        {kind === 'desks' &&
          (['en', 'ar', 'ur'] as const).map((language) => (
            <Form.Item
              key={language}
              name={`label_${language}`}
              label={t('organization.field.label', { language: t(`locale.${language}`) })}
              required={language === 'en'}
              {...help(`label_${language}`)}
            >
              <Input count={lengthLimit(100)} dir={language === 'en' ? 'ltr' : 'rtl'} />
            </Form.Item>
          ))}
        {row !== undefined && row.is_default !== true && (
          <Form.Item
            name="disabled"
            label={t('organization.field.disabled')}
            valuePropName="checked"
            extra={t('organization.field.disabled.help')}
          >
            <Switch data-testid="unit-disabled" />
          </Form.Item>
        )}
        <FormProblem problem={problem} />
        <Button
          type="primary"
          htmlType="submit"
          loading={create.isPending || update.isPending}
          data-testid="unit-save"
        >
          {t('actions.save')}
        </Button>
      </Form>
      {kind === 'groups' && row !== undefined && (
        <>
          <Divider />
          <Typography.Title level={2} style={{ fontSize: 16 }}>
            {t('availability.group_members')}
          </Typography.Title>
          {/* The lead or an admin sets a sick member Away (QA WP-029 follow-up). */}
          <GroupMembersAvailability
            groupId={row.id}
            canSet={can('users.manage') || (me !== undefined && row.lead_id === me)}
          />
          {/* WP-056 S2c (lane A): the group's own notifications, saved on their own. */}
          <GroupNotificationsSection groupId={row.id} />
        </>
      )}
      <ConflictDialog
        open={conflict !== undefined}
        error={conflict}
        fieldLabel={(field) => t(`organization.field.${field}`)}
        opened={unitView(kind, base)}
        latest={unitView(kind, latest)}
        onReload={() => {
          setConflict(undefined);
          closed();
        }}
        onKeepMine={() => {
          setConflict(undefined);
          if (latest === undefined) return;
          setBase(latest);
          setVersion(latest.version);
          save(form.getFieldsValue(), latest.version);
        }}
      />
    </Drawer>
  );
}

const ZONES: string[] =
  typeof Intl.supportedValuesOf === 'function' ? Intl.supportedValuesOf('timeZone') : [];

/** A person as the pickers name them: the name, with the e-mail so equal names differ. */
function personLabel(p: { display_name: string; email?: string | null }): string {
  return p.email == null ? p.display_name : `${p.display_name} (${p.email})`;
}

function FieldInput({
  field,
  unitId,
  value,
  onChange,
}: {
  field: FieldSpec;
  unitId: string | undefined;
  value?: unknown;
  onChange?: (value: unknown) => void;
}): ReactNode {
  const t = useLabel();
  const sites = useStructure('sites', ['site', 'sites'].includes(field.kind));
  const departments = useStructure('departments', field.kind === 'parent');
  const desks = useStructure('desks', field.kind === 'desk');
  const calendars = useSlaCalendars(field.kind === 'calendar');
  const [search, setSearch] = useState('');
  const people = useUsers({ q: search, limit: 20 }, field.kind === 'person');
  const found = people.data?.pages.flatMap((page) => page.items) ?? [];
  // VMQA-54: the chosen person by name when the search page doesn't hold them (never "Current
  // person"); a person the admin may not see stays the stand-in.
  const missing =
    field.kind === 'person' && typeof value === 'string' && !found.some((p) => p.id === value)
      ? value
      : undefined;
  const chosen = useUser(missing, { silent: true });
  const common = { value: value ?? undefined, onChange, 'data-testid': `unit-${field.name}` };
  switch (field.kind) {
    case 'text':
      return (
        <Input
          {...common}
          value={(value as string | null) ?? ''}
          onChange={(event) => onChange?.(event.target.value)}
          count={lengthLimit(field.max ?? 200)}
        />
      );
    case 'textarea':
      return (
        <Input.TextArea
          {...common}
          rows={3}
          value={(value as string | null) ?? ''}
          onChange={(event) => onChange?.(event.target.value)}
          count={lengthLimit(field.max ?? 2000)}
        />
      );
    case 'language':
      return (
        <Select
          {...common}
          allowClear
          options={['en', 'ar', 'ur'].map((code) => ({ value: code, label: t(`locale.${code}`) }))}
        />
      );
    case 'timezone':
      return (
        <Select
          {...common}
          allowClear
          showSearch
          options={ZONES.map((zone) => ({ value: zone, label: zone }))}
        />
      );
    case 'site':
    case 'sites':
      return (
        <Select
          {...common}
          allowClear
          showSearch
          optionFilterProp="label"
          mode={field.kind === 'sites' ? 'multiple' : undefined}
          options={(sites.data ?? [])
            .filter(
              (s) => !s.disabled || (Array.isArray(value) ? value.includes(s.id) : value === s.id),
            )
            .map((s) => ({ value: s.id, label: s.name }))}
        />
      );
    case 'parent':
      return (
        <Select
          {...common}
          allowClear
          showSearch
          optionFilterProp="label"
          options={(departments.data ?? [])
            .filter((d) => d.id !== unitId)
            .map((d) => ({ value: d.id, label: d.name }))}
        />
      );
    case 'desk':
      return (
        <Select
          {...common}
          options={(desks.data ?? []).map((d) => ({
            value: d.id,
            label: d.labels.en ?? t(`desk.${d.code}`),
          }))}
        />
      );
    case 'calendar':
      return (
        <Select
          {...common}
          allowClear
          showSearch
          optionFilterProp="label"
          placeholder={t('sla.calendar.none')}
          options={(calendars.data ?? []).map((c) => ({
            value: c.id,
            label: c.system_key === null ? c.name : t(`sla_calendar.${c.system_key}`),
          }))}
        />
      );
    case 'person': {
      const options = found.map((p) => ({ value: p.id, label: personLabel(p) }));
      if (missing !== undefined) {
        options.unshift({
          value: missing,
          label: chosen.data ? personLabel(chosen.data) : t('organization.current_person'),
        });
      }
      return (
        <Select
          {...common}
          allowClear
          showSearch
          filterOption={false}
          onSearch={setSearch}
          options={options}
        />
      );
    }
  }
}
