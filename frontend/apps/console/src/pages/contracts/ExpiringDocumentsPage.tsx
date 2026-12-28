import { useQueryClient } from '@tanstack/react-query';
import { Table } from 'antd';
import { Link } from 'react-router';

import {
  queryKeys,
  useExpiringVendorDocuments,
  type ExpiringVendorDocument,
} from '@supportx/api-client';
import { useTenantChannel } from '@supportx/realtime';
import {
  EmptyText,
  ListPage,
  NoAccess,
  PageHeader,
  ToneTag,
  useAccess,
  useDateTime,
  useLabel,
  usePageCrumbs,
} from '@supportx/ui';

import { expiryState } from './vendorLook';

/**
 * Documents expiring (item 34 S2, Haider Q2): every vendor's documents that have expired or
 * expire within 30 days, the soonest first, each opening its vendor. Live: a document change on
 * any vendor refetches the list.
 */
export function ExpiringDocumentsPage() {
  const t = useLabel();
  const dates = useDateTime();
  const { can } = useAccess();
  const allowed = can('vendors.view');
  const list = useExpiringVendorDocuments(allowed);
  const queryClient = useQueryClient();
  usePageCrumbs([
    { label: t('assets.record.vendors'), path: '/assets/vendors' },
    { label: t('vendor.expiring.title') },
  ]);
  useTenantChannel(
    (event) => {
      if (event.covered === true) return;
      if (event.type === 'procurement.vendors_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.vendors.expiring });
      }
    },
    { covers: [queryKeys.vendors.expiring] },
  );
  if (!allowed) return <NoAccess titleKey="vendor.expiring.title" />;
  const rows = list.data?.items ?? [];
  return (
    <ListPage
      testId="vendor-documents-expiring"
      header={<PageHeader title={t('vendor.expiring.title')} />}
    >
      <Table<ExpiringVendorDocument>
        rowKey="id"
        size="small"
        pagination={false}
        loading={list.isPending}
        dataSource={rows}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: <EmptyText>{t('vendor.expiring.none')}</EmptyText> }}
        columns={[
          {
            key: 'vendor',
            title: t('vendor.expiring.vendor'),
            render: (_, row) => (
              <Link to={`/assets/vendors/${row.vendor_id}`}>
                <bdi>{row.vendor_name}</bdi>
              </Link>
            ),
          },
          {
            key: 'type',
            title: t('vendor.document.type'),
            render: (_, row) => t(`vendor_document_type.${row.document_type}`),
          },
          {
            key: 'reference',
            title: t('vendor.document.reference'),
            render: (_, row) => <bdi dir="auto">{row.reference ?? ''}</bdi>,
          },
          {
            key: 'expires',
            title: t('vendor.document.expires_on'),
            render: (_, row) => {
              const state = expiryState(row.expires_on);
              if (state === null || row.expires_on === null) return null;
              return (
                <ToneTag tone={state.tone} testId={`expiring-${row.id}`}>
                  {t(`vendor.document.${state.key}`, { date: dates.formatDay(row.expires_on) })}
                </ToneTag>
              );
            },
          },
        ]}
      />
    </ListPage>
  );
}
