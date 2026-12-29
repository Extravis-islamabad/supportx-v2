import { useQueryClient } from '@tanstack/react-query';
import { Button, Card, Flex, Modal, Result, Table, Tooltip, Typography } from 'antd';
import { useMemo, useState, type ReactNode } from 'react';
import { Link, useParams } from 'react-router';

import {
  queryKeys,
  useAssetRecords,
  useContracts,
  useRevealVendorIban,
  useVendor,
  useVendorCategories,
  type AssetRecord,
  type Contract,
} from '@supportx/api-client';
import { refreshList, useListChannel, useTenantChannel } from '@supportx/realtime';
import {
  NoAccess,
  PersonValue,
  PropertiesPanel,
  PropertyList,
  RecordHeader,
  RecordPage,
  reportError,
  ToneTag,
  useAccess,
  useAppearance,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { statusTone } from './look';
import { VendorContacts } from './VendorContacts';
import { VendorDocuments } from './VendorDocuments';
import { categoryName, categoryTone } from './vendorLook';

const UUID_LIKE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * A vendor's own page (REQ-PUR-001: vendors are first-class records, not only a setup list):
 * its details, and what it supplies, its contracts and its assets, each opening the record
 * (AC1). Each section shows only to a reader who may see that kind of record; live.
 */
export function VendorPage() {
  const { id = '' } = useParams();
  const t = useLabel();
  const { locale } = useAppearance();
  const { can } = useAccess();
  const valid = UUID_LIKE.test(id);
  const allowed = can('vendors.view');
  const vendor = useVendor(valid && allowed ? id : undefined);
  const categories = useVendorCategories(valid && allowed);
  const queryClient = useQueryClient();
  usePageCrumbs([
    { label: t('assets.record.vendors'), path: '/assets/vendors' },
    { label: vendor.data?.name ?? '' },
  ]);
  useTenantChannel(
    (event) => {
      if (event.covered === true) return; // a refresh: `covers` refetched it
      if (event.type === 'procurement.vendors_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.all });
      }
      if (event.type === 'procurement.vendor_categories_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.categories });
      }
    },
    { covers: [queryKeys.vendors.all, queryKeys.vendors.categories] },
  );
  if (!allowed) return <NoAccess titleKey="assets.record.vendors" />;
  if (!valid || vendor.isError) {
    return (
      <div data-testid="vendor-not-found">
        <Result status="404" title={t('errors.vendor_not_found')} />
      </div>
    );
  }
  if (vendor.isPending) return null;
  const v = vendor.data;
  const categoryById = new Map((categories.data ?? []).map((c) => [c.id, c]));
  const vendorCategories = v.category_ids ?? [];
  return (
    <RecordPage
      testId="vendor-record"
      header={
        <RecordHeader
          // A vendor has no human ID: its kind stands in, never copied.
          displayId={t('vendor.kind')}
          copyable={false}
          title={v.name}
          tags={
            v.is_active ? undefined : (
              <ToneTag tone="default" testId="vendor-inactive">
                {t('assets.record.inactive')}
              </ToneTag>
            )
          }
        />
      }
      panel={
        <PropertiesPanel
          testId="vendor-panel"
          sections={[
            {
              // Item 34 (VMQA-84 S1): in-house or outside, who manages it, its categories.
              key: 'details',
              title: t('vendor.section.details'),
              children: (
                <PropertyList
                  items={[
                    {
                      key: 'kind',
                      label: t('vendor.kind_field'),
                      content: (
                        <span data-testid="vendor-kind-value">{t(`vendor_kind.${v.kind}`)}</span>
                      ),
                      filled: true,
                    },
                    {
                      key: 'owner',
                      label: t('vendor.owner'),
                      content: (
                        <PersonValue
                          name={v.owner_id === null ? null : (v.owner_name ?? '')}
                          nobody={t('vendor.no_owner')}
                          testId="vendor-owner-value"
                        />
                      ),
                      filled: v.owner_id !== null,
                    },
                    {
                      key: 'categories',
                      label: t('vendor.categories'),
                      content: (
                        <Flex gap={4} wrap data-testid="vendor-categories-value">
                          {vendorCategories.map((cid) => (
                            <ToneTag key={cid} tone={categoryTone(categoryById.get(cid))}>
                              {categoryName(t, locale, categoryById.get(cid))}
                            </ToneTag>
                          ))}
                        </Flex>
                      ),
                      filled: vendorCategories.length > 0,
                    },
                  ]}
                />
              ),
            },
            {
              key: 'contact',
              title: t('vendor.section.contact'),
              children: (
                <PropertyList
                  items={(
                    [
                      ['contact_person', v.contact_person],
                      ['email', v.email],
                      ['phone', v.phone],
                      ['website', v.website],
                      ['currency', v.currency],
                    ] as const
                  ).map(([key, value]) => ({
                    key,
                    label: t(`assets.record.${key}`),
                    content: value === null ? null : <bdi dir="auto">{value}</bdi>,
                    filled: value !== null && value !== '',
                  }))}
                />
              ),
            },
            {
              // Item 34 S3 (D-256): tax numbers and payment terms.
              key: 'tax',
              title: t('vendor.section.tax_payment'),
              children: (
                <PropertyList
                  items={[
                    ltrItem(
                      'ntn',
                      acronym(t('vendor.field.ntn'), t('vendor.field.ntn_meaning')),
                      v.ntn,
                    ),
                    ltrItem(
                      'sales_tax_number',
                      t('vendor.field.sales_tax_number'),
                      v.sales_tax_number,
                    ),
                    {
                      key: 'payment_terms',
                      label: t('vendor.field.payment_terms_days'),
                      content:
                        v.payment_terms_days === null ||
                        v.payment_terms_days === undefined ? null : (
                          <span data-testid="vendor-terms-value">
                            {v.payment_terms_days === 0
                              ? t('vendor.terms.on_receipt')
                              : t('vendor.terms.days', { count: v.payment_terms_days })}
                            {v.payment_terms_note ? (
                              <>
                                {' · '}
                                <bdi dir="auto">{v.payment_terms_note}</bdi>
                              </>
                            ) : null}
                          </span>
                        ),
                      filled: v.payment_terms_days !== null && v.payment_terms_days !== undefined,
                    },
                  ]}
                />
              ),
            },
            {
              key: 'address',
              title: t('vendor.section.address'),
              children: <VendorAddress vendor={v} />,
            },
            ...(v.bank_details_allowed
              ? [
                  {
                    key: 'bank',
                    title: t('vendor.section.bank'),
                    children: <VendorBank vendor={v} />,
                  },
                ]
              : []),
          ]}
        />
      }
    >
      <Flex vertical gap={16}>
        {v.description !== null && v.description !== '' && (
          <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>
            <bdi>{v.description}</bdi>
          </Typography.Paragraph>
        )}
        <VendorContacts vendorId={v.id} canManage={can('vendors.manage')} />
        <VendorDocuments vendorId={v.id} />
        {can('contracts.view') && <VendorContracts vendorId={v.id} />}
        {can('assets.view') && <VendorAssets vendorId={v.id} />}
      </Flex>
    </RecordPage>
  );
}

function VendorContracts({ vendorId }: { vendorId: string }) {
  const t = useLabel();
  const queryClient = useQueryClient();
  const list = useContracts({ view: 'with_renewed', vendorId });
  useListChannel(
    'contracts',
    (message) => {
      if (message.covered === true) return;
      refreshList(queryClient, [...queryKeys.contracts.all, 'list']);
    },
    { covers: [[...queryKeys.contracts.all, 'list']] },
  );
  const rows = useMemo(() => list.data?.pages.flatMap((p) => p.items) ?? [], [list.data]);
  return (
    <Card size="small" title={t('nav.contracts')} data-testid="vendor-contracts">
      <Table<Contract>
        rowKey="id"
        size="small"
        pagination={false}
        loading={list.isPending}
        dataSource={rows}
        locale={{ emptyText: t('vendor.no_contracts') }}
        columns={[
          {
            key: 'id',
            title: t('contract.field.display_id'),
            render: (_, row) => (
              <Link to={`/assets/contracts/${row.id}`}>
                <strong dir="ltr">{row.display_id}</strong>
              </Link>
            ),
          },
          {
            key: 'name',
            title: t('contract.field.name'),
            render: (_, row) => <bdi>{row.name}</bdi>,
          },
          {
            key: 'status',
            title: t('contract.field.status'),
            render: (_, row) => (
              <ToneTag tone={statusTone(row.status)}>{t(`contract_status.${row.status}`)}</ToneTag>
            ),
          },
        ]}
      />
      {list.hasNextPage && (
        <Flex justify="center">
          <Button onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {t('contract.more')}
          </Button>
        </Flex>
      )}
    </Card>
  );
}

function VendorAssets({ vendorId }: { vendorId: string }) {
  const t = useLabel();
  const list = useAssetRecords({
    filter: JSON.stringify({ field: 'vendor_id', op: 'eq', value: vendorId }),
  });
  const rows = useMemo(() => list.data?.pages.flatMap((p) => p.items) ?? [], [list.data]);
  return (
    <Card size="small" title={t('nav.assets')} data-testid="vendor-assets">
      <Table<AssetRecord>
        rowKey="id"
        size="small"
        pagination={false}
        loading={list.isPending}
        dataSource={rows}
        locale={{ emptyText: t('vendor.no_assets') }}
        columns={[
          {
            key: 'tag',
            title: t('assets.record.tag'),
            render: (_, row) => (
              <Link to={`/assets/${row.id}`}>
                <bdi dir="ltr">{row.tag ?? row.name}</bdi>
              </Link>
            ),
          },
          {
            key: 'name',
            title: t('contract.field.name'),
            render: (_, row) => <bdi>{row.name}</bdi>,
          },
        ]}
      />
      {list.hasNextPage && (
        <Flex justify="center">
          <Button onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {t('contract.more')}
          </Button>
        </Flex>
      )}
    </Card>
  );
}

type VendorData = NonNullable<ReturnType<typeof useVendor>['data']>;

/**
 * An acronym kept as is (IBAN, NTN; Haider 12-14: Urdu keeps industry acronyms in Latin letters)
 * with its full meaning in a tooltip, reachable by keyboard too.
 */
const acronym = (label: string, meaning: string) => (
  <Tooltip title={meaning} trigger={['hover', 'focus']}>
    <abbr tabIndex={0} style={{ cursor: 'help' }}>
      {label}
    </abbr>
  </Tooltip>
);

const ltrItem = (key: string, label: ReactNode, value: string | null | undefined) => ({
  key,
  label,
  content: value ? (
    <bdi dir="ltr" data-testid={`vendor-${key}-value`}>
      {value}
    </bdi>
  ) : null,
  filled: Boolean(value),
});

/** The structured address (item 34 S3); the old free text only when none is entered yet. */
function VendorAddress({ vendor: v }: { vendor: VendorData }) {
  const t = useLabel();
  const lines = [
    v.address_line1,
    v.address_line2,
    [v.postal_code, v.city].filter(Boolean).join(' '),
    v.region,
  ].filter((line): line is string => Boolean(line));
  const structured = lines.length > 0 || Boolean(v.country);
  return (
    <PropertyList
      items={[
        {
          key: 'address',
          label: structured ? t('vendor.field.address') : t('vendor.field.address_before'),
          content: structured ? (
            <Flex vertical data-testid="vendor-address-value">
              {lines.map((line) => (
                <bdi key={line} dir="auto">
                  {line}
                </bdi>
              ))}
            </Flex>
          ) : v.address ? (
            <bdi dir="auto" data-testid="vendor-address-before">
              {v.address}
            </bdi>
          ) : null,
          filled: structured || Boolean(v.address),
        },
        ltrItem('country', t('vendor.field.country'), v.country),
      ]}
    />
  );
}

/**
 * Bank details (D-256): shown only to the bank right (the server leaves them out otherwise),
 * the IBAN by its last four; Reveal shows it once in a dialog, audited, never cached.
 */
function VendorBank({ vendor: v }: { vendor: VendorData }) {
  const t = useLabel();
  const reveal = useRevealVendorIban();
  const [shown, setShown] = useState<string | null>();
  const last4 = v.bank_iban_last4 ?? null;
  return (
    <>
      <PropertyList
        items={[
          {
            key: 'bank_name',
            label: t('vendor.field.bank_name'),
            content: v.bank_name ? <bdi dir="auto">{v.bank_name}</bdi> : null,
            filled: Boolean(v.bank_name),
          },
          {
            key: 'bank_account_title',
            label: t('vendor.field.bank_account_title'),
            content: v.bank_account_title ? <bdi dir="auto">{v.bank_account_title}</bdi> : null,
            filled: Boolean(v.bank_account_title),
          },
          {
            key: 'bank_iban',
            label: acronym(t('vendor.field.bank_iban'), t('vendor.field.bank_iban_meaning')),
            content:
              last4 === null ? null : (
                <Flex gap={8} align="center" wrap>
                  <bdi dir="ltr" data-testid="vendor-iban-masked">
                    {`•••• ${last4}`}
                  </bdi>
                  {/* D-256: the reveal is its own right on top of seeing the mask (the server's word). */}
                  {v.bank_reveal_allowed && (
                    <Button
                      type="link"
                      size="small"
                      loading={reveal.isPending}
                      onClick={() => {
                        reveal.mutate(v.id, {
                          onSuccess: (found) => {
                            setShown(found.iban);
                          },
                          onError: reportError,
                        });
                      }}
                      data-testid="vendor-iban-reveal"
                    >
                      {t('vendor.iban.reveal')}
                    </Button>
                  )}
                </Flex>
              ),
            filled: last4 !== null,
          },
        ]}
      />
      <Modal
        open={shown !== undefined}
        title={t('vendor.iban.revealed_title')}
        onCancel={() => {
          setShown(undefined); // the IBAN leaves memory with the dialog
        }}
        footer={null}
        destroyOnHidden
        data-testid="vendor-iban-revealed"
      >
        <Typography.Paragraph type="secondary">
          {t('vendor.iban.revealed_help')}
        </Typography.Paragraph>
        {shown && (
          <Typography.Paragraph copyable code>
            <bdi dir="ltr" data-testid="vendor-iban-clear">
              {shown}
            </bdi>
          </Typography.Paragraph>
        )}
      </Modal>
    </>
  );
}
