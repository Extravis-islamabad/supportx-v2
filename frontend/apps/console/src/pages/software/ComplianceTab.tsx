import { Button, Flex, Select, Table, Tag } from 'antd';
import { useState } from 'react';

import {
  useSoftwareCompliance,
  useUnits,
  type ComplianceStatus,
  type TitleCompliance,
} from '@supportx/api-client';
import { useLabel } from '@supportx/ui';

const STATUSES: ComplianceStatus[] = ['under_licensed', 'over_licensed', 'compliant'];
const TONE: Record<ComplianceStatus, string> = {
  compliant: 'success',
  under_licensed: 'error',
  over_licensed: 'warning',
};

/**
 * Every managed title's licence compliance (WP-065 L5; REQ-SAM-015, BETTER: ServiceDesk Plus
 * shows it only per title). Computed live by the server, one query a page; it sits under the
 * software root, so installations, allocations and licences changing anywhere refetch it. For
 * one site: its own licences plus the organisation's (AC3).
 */
export function ComplianceTab() {
  const t = useLabel();
  const [status, setStatus] = useState<ComplianceStatus>();
  const [siteId, setSiteId] = useState<string>();
  const sites = useUnits('sites');
  const compliance = useSoftwareCompliance({ status, siteId });
  const rows = compliance.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Flex vertical gap={12}>
      <Flex gap={8} wrap>
        <Select
          allowClear
          value={status}
          onChange={(value: ComplianceStatus | undefined) => {
            setStatus(value);
          }}
          placeholder={t('software.compliance.all_statuses')}
          aria-label={t('software.compliance.status')}
          style={{ minWidth: 200 }}
          options={STATUSES.map((s) => ({ value: s, label: t(`software_compliance.${s}`) }))}
          data-testid="compliance-status"
        />
        <Select
          allowClear
          showSearch
          optionFilterProp="label"
          value={siteId}
          onChange={(value: string | undefined) => {
            setSiteId(value);
          }}
          placeholder={t('software.compliance.whole_organisation')}
          aria-label={t('software.compliance.site')}
          style={{ minWidth: 220 }}
          options={(sites.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
          data-testid="compliance-site"
        />
      </Flex>
      <Table<TitleCompliance>
        rowKey="title_id"
        size="small"
        loading={compliance.isLoading}
        dataSource={rows}
        pagination={false}
        locale={{ emptyText: t('software.compliance.empty') }}
        data-testid="compliance-table"
        columns={[
          {
            key: 'software',
            title: t('software.licences.col.software'),
            render: (_: unknown, row) => <bdi>{row.name}</bdi>,
          },
          {
            key: 'status',
            title: t('software.compliance.status'),
            render: (_: unknown, row) => (
              <Tag color={TONE[row.status]} data-testid={`compliance-status-${row.title_id}`}>
                {t(`software_compliance.${row.status}`)}
              </Tag>
            ),
          },
          {
            key: 'installed',
            title: t('software.compliance.installed'),
            render: (_: unknown, row) => row.installed,
          },
          {
            key: 'allowed',
            title: t('software.compliance.allowed'),
            render: (_: unknown, row) => row.allowed ?? t('software.compliance.unlimited'),
          },
          {
            key: 'gap',
            title: t('software.compliance.gap'),
            render: (_: unknown, row) => (
              <span data-testid={`compliance-gap-${row.title_id}`}>
                {row.gap === 0 ? '' : row.gap}
              </span>
            ),
          },
        ]}
      />
      {compliance.hasNextPage && (
        <Button
          onClick={() => void compliance.fetchNextPage()}
          loading={compliance.isFetchingNextPage}
          data-testid="compliance-more"
        >
          {t('software.compliance.more')}
        </Button>
      )}
    </Flex>
  );
}
