import {
  Alert,
  Button,
  DatePicker,
  Flex,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Segmented,
  Select,
  Table,
  Tag,
  Typography,
} from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { useEffect, useRef, useState, type FC } from 'react';
import { useSearchParams } from 'react-router';

import {
  usePurchaseOrder,
  usePurchaseOrders,
  useRevealLicenceKeys,
  useLicenceAllocations,
  useSoftwareCompliance,
  useSoftwareLicenceChange,
  useSoftwareLicences,
  useSoftwareLicenceTypes,
  useSoftwareTitles,
  useTenantSettings,
  useVendors,
  type SoftwareLicenceRow,
  type SoftwareLicenceType,
} from '@supportx/api-client';
import {
  CellText,
  EmptyText,
  KpiTile,
  lengthLimit,
  pickerFormat,
  reportError,
  ToneTag,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  WriteButton,
} from '@supportx/ui';

import { Problems } from '../admin/incidents/shared';
import { CostCentrePicker } from '../costCentres/CostCentrePicker';
import { LicenceHolding } from './LicenceHolding';
import { useAssetSaveProblems } from '../assets/problems';

import { LicenceDocuments } from './LicenceDocuments';
import { problemText } from '../assets/problemText';
import { LicenceRenewal } from './LicenceRenewal';
import { LicenceRights } from './LicenceRights';

const EXPIRING_DAYS = [30, 60, 90];
const RENEWAL_DAYS = 90;
const RENEWALS = ['monthly', 'quarterly', 'half_yearly', 'annual', 'custom'] as const;
type Renewal = (typeof RENEWALS)[number];

/** A licence type's name: a built-in one by its code's label, an admin's own by its name. */
function useLicenceTypeName() {
  const t = useLabel();
  return (type: SoftwareLicenceType | undefined) =>
    type === undefined
      ? ''
      : type.system && type.code !== null
        ? t(`software_licence_type.${type.code}`)
        : (type.name ?? '');
}

export interface Draft {
  title_id: string | null;
  licence_type_id: string | null;
  kind: 'standard' | 'upgrade';
  upgrades_id: string | null;
  name: string;
  quantity: number | null;
  keys: string;
  vendor_id: string | null;
  acquired_on: string | null;
  expires_on: string | null;
  renewal: Renewal | null;
  renewal_months: number | null;
  purchase_cost: number | null;
  order_id: string | null;
  purchase_order_line_id: string | null;
  cost_centre_id: string | null;
  /** BID-046: who owns it (reminders go to them), where it is held, and its contract. */
  owner_id: string | null;
  department_id: string | null;
  site_id: string | null;
  org_wide: boolean;
  contract_id: string | null;
  description: string;
}

const draftOf = (row: SoftwareLicenceRow | null): Draft => ({
  title_id: row?.title_id ?? null,
  licence_type_id: row?.licence_type_id ?? null,
  kind: row?.kind ?? 'standard',
  upgrades_id: row?.upgrades_id ?? null,
  name: row?.name ?? '',
  quantity: row?.quantity ?? null,
  keys: '',
  vendor_id: row?.vendor_id ?? null,
  acquired_on: row?.acquired_on ?? null,
  expires_on: row?.expires_on ?? null,
  renewal: row?.renewal ?? null,
  renewal_months: row?.renewal_months ?? null,
  purchase_cost:
    row?.purchase_cost === undefined || row.purchase_cost === null
      ? null
      : Number(row.purchase_cost),
  order_id: row?.purchase_order_id ?? null,
  purchase_order_line_id: row?.purchase_order_line_id ?? null,
  cost_centre_id: row?.cost_centre_id ?? null,
  owner_id: row?.owner_id ?? null,
  department_id: row?.department_id ?? null,
  site_id: row?.site_id ?? null,
  org_wide: row?.org_wide ?? false,
  contract_id: row?.contract_id ?? null,
  description: row?.description ?? '',
});

/**
 * The software licences (WP-065 L2; REQ-SAM-010, -011), as the design target's page: the cards L2
 * fills truthfully (licences, renewals in 90 days; under-licensed and seats in use come with
 * L4/L5, never as zeros), and the table of software, vendor, owned, purchase order and end date.
 * Keys are write-only here; the audited reveal shows them once, in a dialog (REQ-SAM-011).
 */
export function LicencesTab() {
  const t = useLabel();
  const access = useAccess();
  const { formatDay } = useDateTime();
  const { intlLocale } = useAppearance();
  const typeName = useLicenceTypeName();
  // A link from a purchase order (lane B's receive dialog): `?order=<id>` lists that order's
  // licences, and `&licence=<id>` opens one for those who may change it.
  const [params, setParams] = useSearchParams();
  const order = params.get('order') ?? undefined;
  const linked = params.get('licence') ?? undefined;
  const [expiring, setExpiring] = useState<number>();
  // BID-046: the trash, for those who manage software (as each list keeps its own).
  const [trash, setTrash] = useState(false);
  const licences = useSoftwareLicences(
    trash ? { trash: true } : { purchaseOrderId: order, expiringWithin: expiring },
  );
  const restore = useSoftwareLicenceChange();
  const [restoreProblem, setRestoreProblem] = useState<string | null>(null);
  const renewals = useSoftwareLicences({ expiringWithin: RENEWAL_DAYS });
  const types = useSoftwareLicenceTypes();
  const [editing, setEditing] = useState<{ row: SoftwareLicenceRow | null; key: string }>();
  const [revealed, setRevealed] = useState<{ id: string; keys: string[] }>();
  const reveal = useRevealLicenceKeys();
  const canManage = access.can('software.manage');
  const canReveal = access.can('software.reveal_keys');
  const byType = new Map((types.data ?? []).map((k) => [k.id, k]));
  const rows = licences.data?.pages.flatMap((p) => p.items) ?? [];
  const opened = useRef<string>();
  const target = rows.find((row) => row.id === linked);
  useEffect(() => {
    if (target === undefined || opened.current === target.id) return;
    opened.current = target.id; // once per link, so closing the dialog keeps it closed
    setEditing({ row: target, key: crypto.randomUUID() });
  }, [target]);
  const clearOrder = () => {
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        next.delete('order');
        next.delete('licence');
        return next;
      },
      { replace: true },
    );
  };
  const total = licences.data?.pages[0]?.estimated_total;
  const soon = renewals.data?.pages[0]?.estimated_total;
  // L5 (REQ-SAM-015): titles under-licensed now, from the live compliance overview's first page.
  const under = useSoftwareCompliance({ status: 'under_licensed' });
  const firstUnder = under.data?.pages[0];
  const underCount =
    firstUnder === undefined
      ? '–'
      : `${String(firstUnder.items.length)}${firstUnder.after === null ? '' : '+'}`;
  return (
    <>
      <Flex gap={12} wrap style={{ marginBottom: 12 }}>
        <div style={{ flex: '1 1 200px' }}>
          <KpiTile
            label={t('software.licences.kpi.licences')}
            value={total ?? '–'}
            testId="licences-kpi-total"
          />
        </div>
        <div style={{ flex: '1 1 200px' }}>
          <KpiTile
            label={t('software.licences.kpi.under_licensed')}
            value={underCount}
            tone={under.data !== undefined && underCount !== '0' ? 'danger' : 'default'}
            testId="licences-kpi-under"
          />
        </div>
        <div style={{ flex: '1 1 200px' }}>
          <KpiTile
            label={t('software.licences.kpi.renewals', { days: RENEWAL_DAYS })}
            value={soon ?? '–'}
            tone={soon !== undefined && soon !== null && soon > 0 ? 'warning' : 'default'}
            testId="licences-kpi-renewals"
          />
        </div>
      </Flex>
      <Flex justify="space-between" gap={8} wrap style={{ marginBottom: 12 }}>
        <Flex gap={8} wrap>
          {canManage && (
            <Segmented<'live' | 'trash'>
              value={trash ? 'trash' : 'live'}
              onChange={(value) => {
                setTrash(value === 'trash');
                setRestoreProblem(null);
              }}
              options={[
                { value: 'live', label: t('software.licences.view.live') },
                { value: 'trash', label: t('software.licences.view.trash') },
              ]}
              data-testid="licences-view"
            />
          )}
          {/* L6 (REQ-SAM-019): the licences ending soon, as the renewals card counts them. */}
          {!trash && (
            <Select
              allowClear
              value={expiring}
              onChange={(value: number | undefined) => {
                setExpiring(value);
              }}
              placeholder={t('software.licences.expiring.any')}
              aria-label={t('software.licences.expiring.label')}
              style={{ minWidth: 200 }}
              options={EXPIRING_DAYS.map((days) => ({
                value: days,
                label: t('software.licences.expiring.within', { count: days }),
              }))}
              data-testid="licences-expiring"
            />
          )}
        </Flex>
        {canManage && !trash && (
          <WriteButton
            type="primary"
            onClick={() => {
              setEditing({ row: null, key: crypto.randomUUID() });
            }}
            data-testid="licence-add"
          >
            {t('software.licences.add')}
          </WriteButton>
        )}
      </Flex>
      {order !== undefined && (
        <Flex gap={8} align="center" style={{ marginBottom: 12 }}>
          <Tag data-testid="licences-order-filter">
            {t('software.licences.order_filter', {
              order: rows[0]?.purchase_order_display_id ?? '…',
            })}
          </Tag>
          <Button type="link" size="small" onClick={clearOrder} data-testid="licences-show-all">
            {t('software.licences.show_all')}
          </Button>
        </Flex>
      )}
      {trash && (
        <Alert
          type="info"
          showIcon
          message={t('software.licences.trash_notice')}
          style={{ marginBottom: 12 }}
          data-testid="licences-trash-notice"
        />
      )}
      {restoreProblem !== null && (
        <Alert
          type="error"
          showIcon
          message={restoreProblem}
          style={{ marginBottom: 12 }}
          data-testid="licences-restore-problem"
        />
      )}
      <Table<SoftwareLicenceRow>
        size="small"
        rowKey="id"
        pagination={false}
        loading={licences.isLoading}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <EmptyText>{t('software.licences.none')}</EmptyText> }}
        columns={[
          {
            key: 'software',
            title: t('software.licences.col.software'),
            render: (_: unknown, row: SoftwareLicenceRow) => {
              const name = [row.title_name, row.title_version].filter(Boolean).join(' ');
              // Everyone who may read software opens the licence: managers to change it, the
              // others read-only with its documents (QA-1221-5). In the trash: restore only.
              if (trash) return <CellText title={name}>{name}</CellText>;
              return (
                <Button
                  type="link"
                  style={{ padding: 0 }}
                  onClick={() => {
                    setEditing({ row, key: crypto.randomUUID() });
                  }}
                  data-testid={`licence-${row.id}`}
                >
                  <CellText title={name}>{name}</CellText>
                </Button>
              );
            },
          },
          {
            key: 'type',
            title: t('software.licences.col.type'),
            render: (_: unknown, row: SoftwareLicenceRow) => (
              <CellText>{typeName(byType.get(row.licence_type_id))}</CellText>
            ),
          },
          {
            key: 'vendor',
            title: t('software.licences.col.vendor'),
            render: (_: unknown, row: SoftwareLicenceRow) =>
              row.vendor_restricted ? (
                <Typography.Text type="secondary">
                  {t('software.licences.restricted')}
                </Typography.Text>
              ) : (
                <CellText>{row.vendor_name ?? ''}</CellText>
              ),
          },
          {
            key: 'owned',
            title: t('software.licences.col.owned'),
            align: 'end',
            render: (_: unknown, row: SoftwareLicenceRow) =>
              row.kind === 'upgrade' ? (
                <ToneTag tone="default">{t('software_licence_kind.upgrade')}</ToneTag>
              ) : row.quantity === null ? (
                t('software.licences.unlimited')
              ) : (
                <bdi>{row.quantity.toLocaleString(intlLocale)}</bdi>
              ),
          },
          {
            key: 'order',
            title: t('software.licences.col.purchase_order'),
            render: (_: unknown, row: SoftwareLicenceRow) =>
              row.purchase_order_restricted ? (
                <Typography.Text type="secondary">
                  {t('software.licences.restricted')}
                </Typography.Text>
              ) : (
                <bdi dir="ltr" data-testid={`licence-po-${row.id}`}>
                  {row.purchase_order_display_id ?? ''}
                </bdi>
              ),
          },
          {
            key: 'ends',
            title: t('software.licences.col.ends'),
            render: (_: unknown, row: SoftwareLicenceRow) =>
              row.expires_on === null
                ? t('software.licences.perpetual')
                : formatDay(row.expires_on),
          },
          ...(trash
            ? [
                {
                  key: 'restore',
                  title: '',
                  render: (_: unknown, row: SoftwareLicenceRow) => (
                    <WriteButton
                      size="small"
                      loading={
                        restore.isPending &&
                        restore.variables.kind === 'restore' &&
                        restore.variables.id === row.id
                      }
                      onClick={() => {
                        setRestoreProblem(null);
                        restore.mutate(
                          { kind: 'restore', id: row.id },
                          {
                            onError: (error) => {
                              setRestoreProblem(
                                problemText(t, error) ?? t('software.licences.restore_failed'),
                              );
                            },
                          },
                        );
                      }}
                      data-testid={`licence-restore-${row.id}`}
                    >
                      {t('software.licences.restore')}
                    </WriteButton>
                  ),
                },
              ]
            : []),
          {
            key: 'keys',
            title: t('software.licences.col.keys'),
            render: (_: unknown, row: SoftwareLicenceRow) =>
              row.key_count === 0 ? (
                ''
              ) : (
                <Flex gap={4} align="center">
                  <span data-testid={`licence-keys-${row.id}`}>
                    {t('software.licences.key_count', { count: row.key_count })}
                  </span>
                  {canReveal && (
                    <Button
                      type="link"
                      size="small"
                      loading={reveal.isPending && reveal.variables === row.id}
                      onClick={() => {
                        reveal.mutate(row.id, {
                          onSuccess: (found) => {
                            setRevealed({ id: row.id, keys: found.keys });
                          },
                          onError: reportError,
                        });
                      }}
                      data-testid={`licence-reveal-${row.id}`}
                    >
                      {t('software.licences.reveal')}
                    </Button>
                  )}
                </Flex>
              ),
          },
        ]}
      />
      {licences.hasNextPage && (
        <Flex justify="center" style={{ marginTop: 12 }}>
          <Button
            loading={licences.isFetchingNextPage}
            onClick={() => {
              void licences.fetchNextPage();
            }}
          >
            {t('assets.admin.load_more')}
          </Button>
        </Flex>
      )}
      {editing !== undefined && (
        <LicenceDialog
          row={editing.row}
          formKey={editing.key}
          readOnly={!canManage}
          onClose={() => {
            setEditing(undefined);
          }}
        />
      )}
      <Modal
        open={revealed !== undefined}
        title={t('software.licences.revealed_title')}
        onCancel={() => {
          setRevealed(undefined); // the keys leave memory with the dialog
        }}
        footer={null}
        destroyOnHidden
        data-testid="licence-revealed"
      >
        <Typography.Paragraph type="secondary">
          {t('software.licences.revealed_help')}
        </Typography.Paragraph>
        {revealed?.keys.map((key, index) => (
          // The position, never the secret itself, as React's key (the coordinator's #993 nit).
          <Typography.Paragraph key={`revealed-${String(index)}`} copyable code>
            <bdi dir="ltr">{key}</bdi>
          </Typography.Paragraph>
        ))}
      </Modal>
    </>
  );
}

function LicenceDialog({
  row,
  formKey,
  readOnly,
  onClose,
}: {
  row: SoftwareLicenceRow | null;
  formKey: string;
  /** A reader without software.manage: every field shown disabled, no save (QA-1221-5). */
  readOnly: boolean;
  onClose: () => void;
}) {
  const t = useLabel();
  const access = useAccess();
  const { dates } = useAppearance();
  const typeName = useLicenceTypeName();
  const [titleSearch, setTitleSearch] = useState('');
  const titles = useSoftwareTitles('all', titleSearch);
  const types = useSoftwareLicenceTypes();
  const vendors = useVendors(true, !readOnly || access.can('vendors.view'));
  const [orderSearch, setOrderSearch] = useState('');
  const orders = usePurchaseOrders(
    { view: 'all', search: orderSearch },
    access.can('purchase_orders.view'),
  );
  const [draft, setDraft] = useState<Draft>(() => draftOf(row));
  // A rights save bumps the licence's version; keep the one it returned, so a second rights
  // save or the form's Save in the same dialog isn't refused (lane B's #1049 review).
  const [version, setVersion] = useState(row?.version);
  const order = usePurchaseOrder(draft.order_id ?? undefined);
  const upgradable = useSoftwareLicences(
    { titleId: draft.title_id ?? undefined },
    draft.kind === 'upgrade' && draft.title_id !== null,
  );
  const change = useSoftwareLicenceChange();
  const { problems, show } = useAssetSaveProblems();
  const seesCost = access.can('assets.view_financials');
  // The cost is in the licence's currency, or the tenant's for a new one (as contracts and PO
  // prices are; the coordinator's #993 review).
  const base = useTenantSettings(seesCost && row === null).data?.base_currency;
  const currency = row?.currency ?? base ?? null;
  const set = (patch: Partial<Draft>) => {
    setDraft((current) => ({ ...current, ...patch }));
  };
  const lines = (order.data?.lines ?? []).filter(
    (line) => line.kind === 'software' && line.product_id === draft.title_id,
  );
  const save = () => {
    const keys = draft.keys
      .split('\n')
      .map((k) => k.trim())
      .filter((k) => k !== '');
    const blank = (v: string) => (v.trim() === '' ? null : v.trim());
    const all = {
      title_id: draft.title_id,
      licence_type_id: draft.licence_type_id,
      kind: draft.kind,
      upgrades_id: draft.kind === 'upgrade' ? draft.upgrades_id : null,
      name: blank(draft.name),
      quantity: draft.quantity,
      vendor_id: draft.vendor_id,
      acquired_on: draft.acquired_on,
      expires_on: draft.expires_on,
      renewal: draft.renewal,
      renewal_months: draft.renewal === 'custom' ? draft.renewal_months : null,
      purchase_order_line_id: draft.purchase_order_line_id,
      cost_centre_id: draft.cost_centre_id,
      owner_id: draft.owner_id,
      department_id: draft.department_id,
      org_wide: draft.org_wide,
      site_id: draft.org_wide ? null : draft.site_id,
      contract_id: draft.contract_id,
      description: blank(draft.description),
      ...(seesCost
        ? {
            purchase_cost: draft.purchase_cost === null ? null : draft.purchase_cost.toFixed(2),
            currency: draft.purchase_cost === null ? (row?.currency ?? null) : currency,
          }
        : {}),
      // Write-only: sent only when typed (an edit with nothing typed keeps the stored keys).
      ...(keys.length > 0 ? { keys } : {}),
    };
    if (row === null) {
      const body = Object.fromEntries(Object.entries(all).filter(([, v]) => v !== null));
      change.mutate(
        { kind: 'create', key: formKey, body: body as never },
        { onSuccess: onClose, onError: show },
      );
      return;
    }
    const before = draftOf(row);
    const changed = Object.fromEntries(
      Object.entries(all).filter(([field, value]) => {
        if (field === 'keys') return true;
        if (field === 'purchase_cost') return draft.purchase_cost !== before.purchase_cost;
        return value !== (before as unknown as Record<string, unknown>)[field];
      }),
    );
    change.mutate(
      { kind: 'update', id: row.id, version: version ?? row.version, body: changed },
      { onSuccess: onClose, onError: show },
    );
  };
  const day = (field: 'acquired_on' | 'expires_on') => (
    <Form.Item label={t(`software.licences.field.${field}`)} htmlFor={`licence-${field}`}>
      <DatePicker
        id={`licence-${field}`}
        value={draft[field] === null ? null : dayjs(draft[field])}
        format={pickerFormat(dates, false)}
        onChange={(value: Dayjs | null) => {
          set({ [field]: value?.format('YYYY-MM-DD') ?? null });
        }}
        data-testid={`licence-${field}`}
      />
    </Form.Item>
  );
  return (
    <Modal
      open
      width={720}
      title={
        row === null
          ? t('software.licences.add')
          : t('software.licences.edit', { id: row.display_id })
      }
      okText={t('actions.save')}
      cancelText={t('actions.cancel')}
      onOk={save}
      // A reader gets Close only. The Save button is not rendered: a `hidden` attribute loses
      // to .ant-btn's display in a browser (QA-1222-1).
      {...(readOnly
        ? {
            footer: [
              <Button key="close" onClick={onClose} data-testid="licence-close">
                {t('actions.close')}
              </Button>,
            ],
          }
        : row === null
          ? {}
          : {
              // BID-046: a licence can go to the trash (and come back from it, as it was).
              footer: (_: unknown, { OkBtn, CancelBtn }: { OkBtn: FC; CancelBtn: FC }) => (
                <Flex justify="space-between" gap={8} wrap>
                  <Popconfirm
                    title={t('software.licences.delete_confirm', { id: row.display_id })}
                    okText={t('software.licences.delete')}
                    cancelText={t('actions.cancel')}
                    onConfirm={() => {
                      change.mutate(
                        { kind: 'delete', id: row.id, version: version ?? row.version },
                        { onSuccess: onClose, onError: show },
                      );
                    }}
                  >
                    <Button danger data-testid="licence-delete">
                      {t('software.licences.delete')}
                    </Button>
                  </Popconfirm>
                  <Flex gap={8}>
                    <CancelBtn />
                    <OkBtn />
                  </Flex>
                </Flex>
              ),
            })}
      onCancel={onClose}
      confirmLoading={change.isPending}
      destroyOnHidden
      data-testid="licence-dialog"
    >
      <Form layout="vertical" disabled={readOnly}>
        <Problems problems={problems} testId="licence-problems" />
        <Form.Item label={t('software.licences.col.software')} htmlFor="licence-title" required>
          <Select
            id="licence-title"
            showSearch
            filterOption={false}
            onSearch={setTitleSearch}
            value={draft.title_id}
            options={(titles.data?.pages.flatMap((p) => p.items) ?? []).map((title) => ({
              value: title.id,
              label: [title.name, title.version_label].filter(Boolean).join(' '),
            }))}
            onChange={(value: string) => {
              set({ title_id: value, purchase_order_line_id: null, upgrades_id: null });
            }}
            data-testid="licence-title"
          />
        </Form.Item>
        <Flex gap={12} wrap>
          <Form.Item
            label={t('software.licences.col.type')}
            htmlFor="licence-type"
            required
            style={{ flex: '1 1 240px' }}
          >
            <Select
              id="licence-type"
              value={draft.licence_type_id}
              options={(types.data ?? []).map((k) => ({ value: k.id, label: typeName(k) }))}
              onChange={(value: string) => {
                set({ licence_type_id: value });
              }}
              data-testid="licence-type"
            />
          </Form.Item>
          <Form.Item
            label={t('software.licences.field.kind')}
            htmlFor="licence-kind"
            style={{ flex: '0 1 180px' }}
          >
            <Select
              id="licence-kind"
              value={draft.kind}
              options={(['standard', 'upgrade'] as const).map((k) => ({
                value: k,
                label: t(`software_licence_kind.${k}`),
              }))}
              onChange={(value: 'standard' | 'upgrade') => {
                set({ kind: value, upgrades_id: null });
              }}
            />
          </Form.Item>
          <Form.Item
            label={t('software.licences.col.owned')}
            htmlFor="licence-quantity"
            // The coordinator's #993 QA: an empty "Owned" reads "Unlimited" in the list.
            extra={t('software.licences.quantity_help')}
            style={{ flex: '0 1 160px' }}
          >
            <InputNumber
              id="licence-quantity"
              min={1}
              precision={0}
              style={{ width: '100%' }}
              value={draft.quantity}
              onChange={(value) => {
                set({ quantity: value });
              }}
              data-testid="licence-quantity"
            />
          </Form.Item>
        </Flex>
        {draft.kind === 'upgrade' && (
          <Form.Item
            label={t('software.licences.field.upgrades')}
            htmlFor="licence-upgrades"
            required
          >
            <Select
              id="licence-upgrades"
              value={draft.upgrades_id}
              options={(upgradable.data?.pages.flatMap((p) => p.items) ?? [])
                .filter((other) => other.id !== row?.id && other.kind === 'standard')
                .map((other) => ({ value: other.id, label: other.display_id }))}
              onChange={(value: string) => {
                set({ upgrades_id: value });
              }}
            />
          </Form.Item>
        )}
        <Form.Item
          label={t('software.licences.field.keys')}
          htmlFor="licence-keys"
          extra={
            row !== null && row.key_count > 0
              ? t('software.licences.keys_kept', { count: row.key_count })
              : readOnly
                ? t('software.licences.keys_none') // a reader enters none: no "how to" (lane C)
                : t('software.licences.keys_help')
          }
        >
          <Input.TextArea
            id="licence-keys"
            dir="ltr"
            rows={2}
            autoComplete="off"
            spellCheck={false}
            value={draft.keys}
            onChange={(event) => {
              set({ keys: event.target.value });
            }}
            data-testid="licence-keys"
          />
        </Form.Item>
        <Form.Item label={t('software.licences.col.vendor')} htmlFor="licence-vendor">
          <Select
            id="licence-vendor"
            allowClear
            showSearch
            optionFilterProp="label"
            value={draft.vendor_id}
            options={vendorOptions(vendors.data?.pages.flatMap((p) => p.items) ?? [], row)}
            onChange={(value: string | undefined) => {
              set({ vendor_id: value ?? null });
            }}
          />
        </Form.Item>
        {/* D-231: the bid's reports by cost centre include licences (organisation's port). */}
        <CostCentrePicker
          value={draft.cost_centre_id}
          onChange={(cost_centre_id) => {
            set({ cost_centre_id });
          }}
          id="licence-cost-centre"
          testId="licence-cost-centre"
        />
        <LicenceHolding draft={draft} set={set} row={row} />
        {access.can('purchase_orders.view') && (
          <Flex gap={12} wrap>
            <Form.Item
              label={t('software.licences.col.purchase_order')}
              htmlFor="licence-order"
              style={{ flex: '1 1 240px' }}
            >
              <Select
                id="licence-order"
                allowClear
                showSearch
                filterOption={false}
                onSearch={setOrderSearch}
                value={draft.order_id}
                options={(orders.data?.pages.flatMap((p) => p.items) ?? []).map((o) => ({
                  value: o.id,
                  label: `${o.display_id} ${o.title}`,
                }))}
                onChange={(value: string | undefined) => {
                  set({ order_id: value ?? null, purchase_order_line_id: null });
                }}
                data-testid="licence-order"
              />
            </Form.Item>
            <Form.Item
              label={t('software.licences.field.line')}
              htmlFor="licence-line"
              style={{ flex: '1 1 240px' }}
              extra={
                draft.order_id !== null && lines.length === 0 && !order.isLoading
                  ? t('software.licences.no_lines')
                  : undefined
              }
            >
              <Select
                id="licence-line"
                allowClear
                // An explicit `disabled` overrides the form's: a reader's stays off (QA-1222-2).
                disabled={readOnly || draft.order_id === null}
                value={draft.purchase_order_line_id}
                options={lines.map((line) => ({ value: line.id, label: line.item_text }))}
                onChange={(value: string | undefined) => {
                  set({ purchase_order_line_id: value ?? null });
                }}
                data-testid="licence-line"
              />
            </Form.Item>
          </Flex>
        )}
        <Flex gap={12} wrap>
          {day('acquired_on')}
          {day('expires_on')}
          <Form.Item label={t('software.licences.field.renewal')} htmlFor="licence-renewal">
            <Select
              id="licence-renewal"
              allowClear
              style={{ minWidth: 180 }}
              value={draft.renewal}
              options={RENEWALS.map((r) => ({
                value: r,
                label: t(`software_licence_renewal.${r}`),
              }))}
              onChange={(value: Renewal | undefined) => {
                set({ renewal: value ?? null });
              }}
            />
          </Form.Item>
          {draft.renewal === 'custom' && (
            <Form.Item label={t('software.licences.field.renewal_months')} htmlFor="licence-months">
              <InputNumber
                id="licence-months"
                min={1}
                max={120}
                precision={0}
                value={draft.renewal_months}
                onChange={(value) => {
                  set({ renewal_months: value });
                }}
              />
            </Form.Item>
          )}
        </Flex>
        {seesCost && (
          <Form.Item
            label={
              currency === null
                ? t('software.licences.field.purchase_cost')
                : t('software.licences.field.purchase_cost_in', { currency })
            }
            htmlFor="licence-cost"
          >
            <InputNumber
              id="licence-cost"
              min={0}
              precision={2}
              style={{ width: 200 }}
              value={draft.purchase_cost}
              onChange={(value) => {
                set({ purchase_cost: value });
              }}
            />
          </Form.Item>
        )}
        <Form.Item label={t('software.field.description')} htmlFor="licence-description">
          <Input.TextArea
            id="licence-description"
            dir="auto"
            rows={2}
            count={lengthLimit(4000)}
            value={draft.description}
            onChange={(event) => {
              set({ description: event.target.value });
            }}
          />
        </Form.Item>
      </Form>
      {row !== null && <LicenceSeats licenceId={row.id} />}
      {row !== null && (
        <LicenceRights
          licenceId={row.id}
          titleId={row.title_id}
          version={version ?? row.version}
          onSaved={setVersion}
        />
      )}
      {row !== null && (
        <LicenceRenewal row={row} version={version ?? row.version} onRenewed={onClose} />
      )}
      {row !== null && <LicenceDocuments licenceId={row.id} />}
    </Modal>
  );
}

/** "Allocated n of m" (WP-065 L4; REQ-SAM-013): the licence's live seats against its uses. */
function LicenceSeats({ licenceId }: { licenceId: string }) {
  const t = useLabel();
  const seats = useLicenceAllocations(licenceId);
  if (seats.data === undefined) return null;
  const used = seats.data.items.length;
  return (
    <Typography.Text type="secondary" data-testid="licence-seats">
      {seats.data.allowed === null
        ? t('software.installations.seats_unlimited', { used })
        : t('software.installations.seats', { used, allowed: seats.data.allowed })}
    </Typography.Text>
  );
}

/** The vendor picker's options; the licence's own vendor by name even when the list doesn't
 * hold it (a reader without vendors.view), so a raw ID never shows (rule 5d). */
function vendorOptions(
  listed: { id: string; name: string }[],
  row: SoftwareLicenceRow | null,
): { value: string; label: string }[] {
  const options = listed.map((v) => ({ value: v.id, label: v.name }));
  if (row?.vendor_id && row.vendor_name && !options.some((o) => o.value === row.vendor_id)) {
    options.push({ value: row.vendor_id, label: row.vendor_name });
  }
  return options;
}
