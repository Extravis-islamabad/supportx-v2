import { useQueryClient } from '@tanstack/react-query';
import { Button, Card, Flex, Result, Table, Typography } from 'antd';
import { useMemo } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';

import {
  queryKeys,
  useAssetRecords,
  useContracts,
  useVendor,
  type AssetRecord,
  type Contract,
} from '@supportx/api-client';
import { refreshList, useListChannel, useTenantChannel } from '@supportx/realtime';
import {
  NoAccess,
  PropertiesPanel,
  PropertyList,
  RecordHeader,
  RecordPage,
  Tabs,
  ToneTag,
  useAccess,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { VendorScorecardTab } from '../purchasing/VendorScorecardTab';
import { statusTone } from './look';

const UUID_LIKE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/**
 * A vendor's own page (REQ-PUR-001: vendors are first-class records, not only a setup list):
 * its details, and what it supplies, its contracts and its assets, each opening the record
 * (AC1). Each section shows only to a reader who may see that kind of record; live. WP-065 B8:
 * its Scorecard tab (`?tab=scorecard`, linked from the scorecards list).
 */
export function VendorPage() {
  const { id = '' } = useParams();
  const t = useLabel();
  const { can } = useAccess();
  const valid = UUID_LIKE.test(id);
  const allowed = can('vendors.view');
  const vendor = useVendor(valid && allowed ? id : undefined);
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') === 'scorecard' ? 'scorecard' : 'overview';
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
    },
    { covers: [queryKeys.vendors.all] },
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
                      ['address', v.address],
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
          ]}
        />
      }
    >
      <Tabs
        activeKey={tab}
        onChange={(key) => {
          setParams(key === 'scorecard' ? { tab: key } : {}, { replace: true });
        }}
        data-testid="vendor-tabs"
        items={[
          {
            key: 'overview',
            label: t('vendor_scorecard.tab_overview'),
            children: (
              <Flex vertical gap={16}>
                {v.description !== null && v.description !== '' && (
                  <Typography.Paragraph style={{ whiteSpace: 'pre-wrap' }}>
                    <bdi>{v.description}</bdi>
                  </Typography.Paragraph>
                )}
                {can('contracts.view') && <VendorContracts vendorId={v.id} />}
                {can('assets.view') && <VendorAssets vendorId={v.id} />}
              </Flex>
            ),
          },
          {
            key: 'scorecard',
            label: t('vendor_scorecard.tab'),
            children: <VendorScorecardTab vendorId={v.id} />,
          },
        ]}
      />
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
