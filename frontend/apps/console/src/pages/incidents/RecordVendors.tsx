import { CloseOutlined, FileTextOutlined, PlusOutlined, ShopOutlined } from '@ant-design/icons';
import { Button, Flex, Popconfirm, Select, Tooltip, Typography } from 'antd';
import { useMemo, useState } from 'react';

import {
  useContracts,
  useLinkContracts,
  useLinkVendors,
  useRecordContracts,
  useRecordVendors,
  useUnlinkVendorOrContract,
  useVendors,
  type RecordContract,
  type RecordVendor,
  type VendorLinkBase,
} from '@supportx/api-client';
import { EmptyText, WriteButton, reportError, useAccess, useLabel } from '@supportx/ui';

import { useDebounced, SEARCH_DELAY_MS } from '../../useDebounced';

type Translate = ReturnType<typeof useLabel>;

/**
 * BID-035: the vendors and contracts a ticket concerns, in the record's side column after its
 * assets and CIs (lane C's conventions). Live through the record channel (the queries sit
 * under its detail key). A removed vendor or contract reads as removed, a contract the reader
 * may not see as one they can't see; never an ID. The pickers list only what the person may
 * see: vendors with vendors.view, contracts with contracts.view (the coordinator's condition 1);
 * without either right the panel only reads.
 */
export function RecordVendors({
  base,
  recordId,
  canEdit,
}: {
  base: VendorLinkBase;
  recordId: string;
  canEdit: boolean;
}) {
  const t = useLabel();
  const access = useAccess();
  const vendors = useRecordVendors(base, recordId);
  const contracts = useRecordContracts(base, recordId);
  const unlink = useUnlinkVendorOrContract(base, recordId);
  const vendorRows = vendors.data?.items ?? [];
  const contractRows = contracts.data?.items ?? [];
  const mayVendors = canEdit && access.can('vendors.view');
  const mayContracts = canEdit && access.can('contracts.view');
  const loaded = !vendors.isPending && !contracts.isPending;
  return (
    <Flex vertical gap={8} data-testid={`${base}-vendors`}>
      {loaded && vendorRows.length === 0 && contractRows.length === 0 && (
        <EmptyText>{t('vendor_links.empty')}</EmptyText>
      )}
      {vendorRows.map((row) => (
        <LinkRow
          key={row.id}
          icon={<ShopOutlined aria-hidden />}
          text={vendorText(t, row)}
          muted={row.gone}
          testId={`record-vendor-${row.vendor_id}`}
          state={row.gone ? 'gone' : 'shown'}
          canRemove={canEdit}
          removing={unlink.isPending && unlink.variables.link.id === row.id}
          onRemove={() => {
            unlink.mutate({ kind: 'vendors', link: row }, { onError: reportError });
          }}
        />
      ))}
      {contractRows.map((row) => (
        <LinkRow
          key={row.id}
          icon={<FileTextOutlined aria-hidden />}
          text={contractText(t, row)}
          muted={row.gone || row.restricted}
          testId={`record-contract-${row.contract_id}`}
          state={row.gone ? 'gone' : row.restricted ? 'restricted' : 'shown'}
          canRemove={canEdit}
          removing={unlink.isPending && unlink.variables.link.id === row.id}
          onRemove={() => {
            unlink.mutate({ kind: 'contracts', link: row }, { onError: reportError });
          }}
        />
      ))}
      {mayVendors && (
        <VendorAdder base={base} recordId={recordId} linked={vendorRows.map((r) => r.vendor_id)} />
      )}
      {mayContracts && (
        <ContractAdder
          base={base}
          recordId={recordId}
          linked={contractRows.map((r) => r.contract_id)}
        />
      )}
    </Flex>
  );
}

function vendorText(t: Translate, row: RecordVendor): string {
  if (row.gone || row.name === null) return t('vendor_links.vendor_gone');
  return row.active ? row.name : t('vendor_links.inactive', { name: row.name });
}

function contractText(t: Translate, row: RecordContract): string {
  if (row.gone) return t('vendor_links.contract_gone');
  if (row.restricted || row.display_id === null) return t('vendor_links.contract_hidden');
  return [row.display_id, row.name].filter(Boolean).join(' · ');
}

function LinkRow({
  icon,
  text,
  muted,
  testId,
  state,
  canRemove,
  removing,
  onRemove,
}: {
  icon: React.ReactNode;
  text: string;
  muted: boolean;
  testId: string;
  state: string;
  canRemove: boolean;
  removing: boolean;
  onRemove: () => void;
}) {
  const t = useLabel();
  return (
    <Flex align="center" gap={8} data-testid={testId} data-state={state}>
      {icon}
      <Typography.Text
        type={muted ? 'secondary' : undefined}
        ellipsis={{ tooltip: text }}
        style={{ flex: 1, minWidth: 0 }}
      >
        <bdi>{text}</bdi>
      </Typography.Text>
      {canRemove && (
        <Popconfirm
          title={t('vendor_links.remove_confirm', { name: text })}
          okText={t('vendor_links.remove')}
          cancelText={t('actions.cancel')}
          onConfirm={onRemove}
        >
          <Tooltip title={t('vendor_links.remove_named', { name: text })}>
            <Button
              type="text"
              size="small"
              icon={<CloseOutlined aria-hidden />}
              aria-label={t('vendor_links.remove_named', { name: text })}
              loading={removing}
              data-testid={`${testId}-remove`}
            />
          </Tooltip>
        </Popconfirm>
      )}
    </Flex>
  );
}

/** Active vendors only (an inactive one cannot be newly linked, as the server checks). */
function VendorAdder({
  base,
  recordId,
  linked,
}: {
  base: VendorLinkBase;
  recordId: string;
  linked: string[];
}) {
  const t = useLabel();
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const list = useVendors(true, open);
  const link = useLinkVendors(base, recordId);
  const options = useMemo(
    () =>
      (list.data?.pages ?? [])
        .flatMap((p) => p.items)
        .filter((v) => !linked.includes(v.id))
        .map((v) => ({ value: v.id, label: v.name })),
    [list.data, linked],
  );
  if (!open) {
    return (
      <OpenButton
        label={t('vendor_links.vendor_open')}
        onClick={() => {
          setOpen(true);
        }}
        testId={`${base}-vendors-open`}
      />
    );
  }
  return (
    <Flex gap={8} align="start">
      <Select
        mode="multiple"
        aria-label={t('vendor_links.vendor_open')}
        style={{ flex: 1, minWidth: 0 }}
        placeholder={t('vendor_links.vendor_placeholder')}
        optionFilterProp="label"
        loading={list.isPending}
        options={options}
        value={chosen}
        onChange={setChosen}
        notFoundContent={t('vendor_links.none_found')}
        data-testid={`${base}-vendors-add`}
      />
      <WriteButton
        onClick={() => {
          link.mutate(
            { vendorIds: chosen, key: crypto.randomUUID() },
            {
              onSuccess: () => {
                setChosen([]);
              },
              onError: reportError,
            },
          );
        }}
        loading={link.isPending}
        disabled={chosen.length === 0}
        whyDisabled={t('vendor_links.choose_first')}
        data-testid={`${base}-vendors-link`}
      >
        {t('vendor_links.add')}
      </WriteButton>
    </Flex>
  );
}

/** Contracts the reader may see, searched by number or name; shown as CON-n · name. */
function ContractAdder({
  base,
  recordId,
  linked,
}: {
  base: VendorLinkBase;
  recordId: string;
  linked: string[];
}) {
  const t = useLabel();
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const [search, setSearch] = useState('');
  const q = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const list = useContracts({ view: 'all', search: q || undefined, limit: 50 }, open);
  const link = useLinkContracts(base, recordId);
  const options = useMemo(
    () =>
      (list.data?.pages ?? [])
        .flatMap((p) => p.items)
        .filter((c) => !linked.includes(c.id))
        .map((c) => ({ value: c.id, label: [c.display_id, c.name].filter(Boolean).join(' · ') })),
    [list.data, linked],
  );
  if (!open) {
    return (
      <OpenButton
        label={t('vendor_links.contract_open')}
        onClick={() => {
          setOpen(true);
        }}
        testId={`${base}-contracts-open`}
      />
    );
  }
  return (
    <Flex gap={8} align="start">
      <Select
        mode="multiple"
        aria-label={t('vendor_links.contract_open')}
        style={{ flex: 1, minWidth: 0 }}
        placeholder={t('vendor_links.contract_placeholder')}
        showSearch
        filterOption={false}
        onSearch={setSearch}
        loading={list.isFetching}
        options={options}
        value={chosen}
        onChange={setChosen}
        notFoundContent={t('vendor_links.none_found')}
        data-testid={`${base}-contracts-add`}
      />
      <WriteButton
        onClick={() => {
          link.mutate(
            { contractIds: chosen, key: crypto.randomUUID() },
            {
              onSuccess: () => {
                setChosen([]);
              },
              onError: reportError,
            },
          );
        }}
        loading={link.isPending}
        disabled={chosen.length === 0}
        whyDisabled={t('vendor_links.choose_first')}
        data-testid={`${base}-contracts-link`}
      >
        {t('vendor_links.add')}
      </WriteButton>
    </Flex>
  );
}

function OpenButton({
  label,
  onClick,
  testId,
}: {
  label: string;
  onClick: () => void;
  testId: string;
}) {
  return (
    <Button
      type="link"
      size="small"
      icon={<PlusOutlined aria-hidden />}
      style={{ paddingInline: 0, alignSelf: 'flex-start' }}
      onClick={onClick}
      data-testid={testId}
    >
      {label}
    </Button>
  );
}
