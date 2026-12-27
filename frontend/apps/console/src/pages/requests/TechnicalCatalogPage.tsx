import { Card, Empty, List, Space, Table, Tag, Typography } from 'antd';
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';

import {
  catalogKeys,
  useBusinessServiceCis,
  useTechnicalCatalog,
  type CatalogCi,
  type TechnicalItem,
} from '@supportx/api-client';
import { refreshList, useListChannel } from '@supportx/realtime';
import {
  ListPage,
  PageHeader,
  reportError,
  textIn,
  useAccess,
  useAppearance,
  useLabel,
} from '@supportx/ui';

/** A CI's name as the reader may see it (a hidden or removed one says so, never named). */
function ciWords(t: ReturnType<typeof useLabel>, ci: CatalogCi): string {
  if (ci.hidden) return t('catalog_tech.ci_hidden');
  if (ci.gone) return t('catalog_tech.ci_gone');
  return [ci.display_id, ci.name].filter(Boolean).join(' · ');
}

/** The service's CIs, one level, as the reader may see them (cmdb's, through the catalogue). */
function ServiceCis({ serviceId }: { serviceId: string }) {
  const t = useLabel();
  const found = useBusinessServiceCis(serviceId);
  if (found.error) reportError(found.error);
  const data = found.data;
  return (
    <List
      size="small"
      loading={found.isPending}
      dataSource={data?.cis ?? []}
      locale={{ emptyText: t('catalog_tech.no_cis') }}
      data-testid={`tech-cis-${serviceId}`}
      renderItem={(ci) => (
        <List.Item>
          <bdi dir="auto">{ciWords(t, ci)}</bdi>
        </List.Item>
      )}
      footer={
        data !== undefined && (data.hidden > 0 || data.more > 0) ? (
          <Typography.Text type="secondary">
            {[
              data.hidden > 0 ? t('catalog_tech.cis_hidden', { count: data.hidden }) : null,
              data.more > 0 ? t('catalog_tech.cis_more', { count: data.more }) : null,
            ]
              .filter(Boolean)
              .join(' · ')}
          </Typography.Text>
        ) : undefined
      }
    />
  );
}

/**
 * The technical catalogue view (WP-047b S3; REQ-CAT-029): every published item, technician-only
 * ones too, with the business service it belongs to and, on expand, the service's CIs. The
 * portal is the business view and never shows these.
 */
export function TechnicalCatalogPage() {
  const t = useLabel();
  const { locale } = useAppearance();
  // Live: the console refreshes every `catalog` query on the tenant's catalogue broadcast
  // (ConsoleLayout, `service_catalog.changed`), this view's included.
  const found = useTechnicalCatalog();
  // A CI renamed, removed, or linked to or unlinked from a service (cmdb's list audiences carry
  // relationship changes too): the services' names and their CI lists refetch (rule 5c; lane C,
  // #936). Only for readers of the CMDB; the server checks the subscription again.
  const { can } = useAccess();
  const queryClient = useQueryClient();
  useListChannel(
    can('cmdb.view') ? 'cmdb' : null,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched them
      refreshList(queryClient, catalogKeys.technical);
      refreshList(queryClient, catalogKeys.serviceCisAll);
    },
    { covers: [catalogKeys.technical, catalogKeys.serviceCisAll] },
  );
  const [open, setOpen] = useState<string[]>([]);
  if (found.error) reportError(found.error);
  const rows = found.data ?? [];
  return (
    <ListPage
      testId="tech-catalog"
      header={<PageHeader title={t('catalog_tech.title')} description={t('catalog_tech.intro')} />}
    >
      <Card size="small">
        <Table<TechnicalItem>
          rowKey={(row) => row.item.id}
          loading={found.isPending}
          dataSource={rows}
          pagination={false}
          locale={{ emptyText: <Empty description={t('catalog_tech.empty')} /> }}
          expandable={{
            expandedRowKeys: open,
            onExpandedRowsChange: (keys) => {
              setOpen(keys.map(String));
            },
            rowExpandable: (row) =>
              row.business_service !== null &&
              !row.business_service.hidden &&
              !row.business_service.gone,
            expandedRowRender: (row) =>
              row.business_service ? <ServiceCis serviceId={row.business_service.id} /> : null,
          }}
          data-testid="tech-catalog-table"
          columns={[
            {
              key: 'name',
              title: t('catalog_tech.col.item'),
              render: (_, row) => (
                <Space size={6} wrap>
                  <bdi dir="auto">{textIn(row.item.names, locale)}</bdi>
                  {row.item.audience === 'technicians' && (
                    <Tag data-testid={`tech-only-${row.item.id}`}>
                      {t('catalog_item_audience.technicians')}
                    </Tag>
                  )}
                </Space>
              ),
            },
            {
              key: 'service',
              title: t('catalog_tech.col.service'),
              render: (_, row) =>
                row.business_service === null ? (
                  <Typography.Text type="secondary">{t('catalog_tech.no_service')}</Typography.Text>
                ) : (
                  <bdi dir="auto" data-testid={`tech-service-${row.item.id}`}>
                    {ciWords(t, row.business_service)}
                  </bdi>
                ),
            },
          ]}
        />
      </Card>
    </ListPage>
  );
}
