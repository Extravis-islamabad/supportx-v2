import { Table, Tag } from 'antd';

import { useSoftwareInstallations, type SoftwareInstallation } from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

/**
 * The asset's software (WP-065 L4; REQ-SAM-005): each title installed on it, its version, how it
 * was recorded and its licence, or "Unlicensed". Live: it sits under the software root, which
 * every software event refetches.
 */
export function AssetSoftware({ assetId }: { assetId: string }) {
  const t = useLabel();
  const installations = useSoftwareInstallations({ assetId });
  const rows = installations.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Table<SoftwareInstallation>
      rowKey="id"
      size="small"
      loading={installations.isLoading}
      dataSource={rows}
      pagination={false}
      locale={{ emptyText: t('software.installations.none_on_asset') }}
      data-testid="asset-software"
      columns={[
        {
          key: 'title',
          title: t('software.licences.col.software'),
          render: (_: unknown, row) => <bdi>{row.title_name ?? ''}</bdi>,
        },
        {
          key: 'version',
          title: t('software.installations.col.version'),
          render: (_: unknown, row) => <bdi>{row.title_version ?? ''}</bdi>,
        },
        {
          key: 'source',
          title: t('software.installations.col.source'),
          render: (_: unknown, row) => t(`software_installation_source.${row.source}`),
        },
        {
          key: 'licence',
          title: t('software.installations.col.licence'),
          render: (_: unknown, row) =>
            row.licence_display_id === null || row.licence_display_id === undefined ? (
              <Tag color="warning">{t('software.installations.unlicensed')}</Tag>
            ) : (
              <bdi>{row.licence_display_id}</bdi>
            ),
        },
      ]}
    />
  );
}
