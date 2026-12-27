import { Button, Flex, Table } from 'antd';
import { useMemo } from 'react';
import { Link } from 'react-router';

import { useContracts, type Contract, type CoveredKind } from '@supportx/api-client';
import { ToneTag, useDateTime, useLabel } from '@supportx/ui';

import { statusTone } from './look';

/**
 * The contracts covering one asset or CI (WP-054 S1; REQ-CON-004): procurement answers through
 * its own API (rule e); the asset and the CI records render it as their Contracts tab. Renewed
 * ones included, so the history of cover shows; each opens its contract.
 */
export function CoveringContracts({ kind, id }: { kind: CoveredKind; id: string }) {
  const t = useLabel();
  const dates = useDateTime();
  const list = useContracts({ view: 'with_renewed', covers: { kind, id } });
  const rows = useMemo(() => list.data?.pages.flatMap((p) => p.items) ?? [], [list.data]);
  return (
    <Flex vertical gap={8} data-testid={`covering-contracts-${kind}`}>
      <Table<Contract>
        rowKey="id"
        size="small"
        pagination={false}
        loading={list.isPending}
        dataSource={rows}
        locale={{ emptyText: t(`contract.covering_none_${kind}`) }}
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
            key: 'vendor',
            title: t('contract.field.vendor_id'),
            render: (_, row) => <bdi>{row.names?.[row.vendor_id]?.label ?? ''}</bdi>,
          },
          {
            key: 'status',
            title: t('contract.field.status'),
            render: (_, row) => (
              <ToneTag tone={statusTone(row.status)}>{t(`contract_status.${row.status}`)}</ToneTag>
            ),
          },
          {
            key: 'ends',
            title: t('contract.field.ends_on'),
            render: (_, row) =>
              row.ends_on === null ? t('contract.open_ended') : dates.formatDay(row.ends_on),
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
    </Flex>
  );
}
