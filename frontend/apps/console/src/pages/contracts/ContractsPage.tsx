import { useQueryClient } from '@tanstack/react-query';
import { Button, Flex, Input, Select, Table } from 'antd';
import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  queryKeys,
  useContracts,
  useContractTypes,
  type Contract,
  type ContractView,
} from '@supportx/api-client';
import { refreshList, refreshRecord, useListChannel } from '@supportx/realtime';
import {
  FilterBar,
  ListPage,
  NoAccess,
  NotInPlan,
  PageHeader,
  ToneTag,
  WriteButton,
  loadedEmpty,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  useLicence,
} from '@supportx/ui';

import { SEARCH_DELAY_MS, useDebounced } from '../../useDebounced';
import { statusTone, typeName, typeTone } from './look';

const VIEWS: readonly ContractView[] = [
  'active',
  'expiring_soon',
  'expired',
  'expired_recently',
  'all',
  'with_renewed',
  'trash',
];

/**
 * Contracts (WP-054 S1; REQ-CON-001, 012): the built-in views, a search by name, live through
 * the `contracts` list channel (rule c). The trash needs contracts.delete (the server says so).
 */
export function ContractsPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { locale } = useAppearance();
  const dates = useDateTime();
  const { can } = useAccess();
  const { has, isAdmin } = useLicence();
  const allowed = can('contracts.view');
  const [view, setView] = useState<ContractView>('active');
  const [search, setSearch] = useState('');
  const text = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const trash = view === 'trash';
  const list = useContracts({ view, search: text }, allowed);
  const types = useContractTypes(allowed);
  const queryClient = useQueryClient();
  useListChannel(
    allowed ? 'contracts' : null,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched the list
      refreshList(queryClient, [...queryKeys.contracts.all, 'list']);
      for (const id of message.ids) {
        refreshRecord(queryClient, queryKeys.contracts.detail(id, false), message);
      }
    },
    { covers: [[...queryKeys.contracts.all, 'list']] },
  );
  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const total =
    list.data === undefined
      ? undefined
      : (list.data.pages[0]?.estimated_total ?? (list.hasNextPage ? undefined : rows.length));
  const typeOf = (id: string) => types.data?.find((x) => x.id === id);
  // The server names each row's vendor as the reader may see it (rule d): never an ID.
  const vendorName = (row: Contract) => row.names?.[row.vendor_id]?.label ?? '';

  if (!has('procurement')) return <NotInPlan titleKey="nav.contracts" isAdmin={isAdmin} />;
  if (!allowed) return <NoAccess titleKey="nav.contracts" />;
  return (
    <ListPage
      testId="contracts-list"
      header={
        <PageHeader
          title={t('nav.contracts')}
          count={total == null ? undefined : String(total)}
          testId="contracts-header"
          extra={
            <Flex gap={8} wrap>
              {can('contracts.configure') && (
                <Button
                  onClick={() => void navigate('/assets/contracts/types')}
                  data-testid="contracts-types"
                >
                  {t('contract.types.title')}
                </Button>
              )}
              {can('contracts.create') && (
                <WriteButton
                  type="primary"
                  onClick={() => void navigate('/assets/contracts/new')}
                  data-testid="contracts-new"
                >
                  {t('contract.action.new')}
                </WriteButton>
              )}
            </Flex>
          }
        />
      }
      filters={
        <FilterBar
          testId="contracts-filters"
          view={
            <Select<ContractView>
              aria-label={t('contract.view')}
              value={view}
              onChange={setView}
              style={{ minWidth: 220 }}
              options={VIEWS.filter((v) => v !== 'trash' || can('contracts.delete')).map((v) => ({
                value: v,
                label: t(`contract_view.${v}`),
              }))}
              data-testid="contracts-view"
            />
          }
          search={
            <Input.Search
              allowClear
              aria-label={t('contract.field.name')}
              placeholder={t('contract.field.name')}
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
              }}
              data-testid="contracts-search"
            />
          }
        />
      }
    >
      <div role="region" aria-label={t('nav.contracts')} tabIndex={0} style={{ overflowX: 'auto' }}>
        <Table<Contract>
          rowKey="id"
          data-testid="contracts-table"
          loading={list.isPending && list.fetchStatus === 'fetching'}
          dataSource={rows}
          pagination={false}
          locale={{ emptyText: loadedEmpty(list.isPending, t('contract.empty')) }}
          onRow={(row) => ({
            onClick: () => {
              if (!trash) void navigate(`/assets/contracts/${row.id}`);
            },
            style: { cursor: trash ? undefined : 'pointer' },
          })}
          columns={[
            {
              key: 'id',
              title: t('contract.field.display_id'),
              width: 1,
              render: (_, row) => {
                const id = (
                  <strong dir="ltr" style={{ whiteSpace: 'nowrap' }}>
                    {row.display_id}
                  </strong>
                );
                return trash ? (
                  id
                ) : (
                  <Link
                    to={`/assets/contracts/${row.id}`}
                    style={{ color: 'inherit' }}
                    onClick={(event) => {
                      event.stopPropagation(); // the row's own click would navigate again
                    }}
                  >
                    {id}
                  </Link>
                );
              },
            },
            {
              key: 'name',
              title: t('contract.field.name'),
              render: (_, row) => <bdi>{row.name}</bdi>,
            },
            {
              key: 'type',
              title: t('contract.field.type_id'),
              // Its colour and label (REQ-CON-002 AC1).
              render: (_, row) => (
                <ToneTag tone={typeTone(typeOf(row.type_id))}>
                  {typeName(t, locale, typeOf(row.type_id))}
                </ToneTag>
              ),
            },
            {
              key: 'vendor',
              title: t('contract.field.vendor_id'),
              render: (_, row) => <bdi>{vendorName(row)}</bdi>,
            },
            {
              key: 'status',
              title: t('contract.field.status'),
              render: (_, row) => (
                <ToneTag tone={statusTone(row.status)}>
                  {t(`contract_status.${row.status}`)}
                </ToneTag>
              ),
            },
            {
              key: 'period',
              title: t('contract.field.period'),
              render: (_, row) => (
                <span style={{ whiteSpace: 'nowrap' }}>
                  {row.ends_on === null
                    ? t('contract.period_open', { start: dates.formatDay(row.starts_on) })
                    : t('contract.period', {
                        start: dates.formatDay(row.starts_on),
                        end: dates.formatDay(row.ends_on),
                      })}
                </span>
              ),
            },
          ]}
        />
      </div>
      {list.hasNextPage && (
        <Flex justify="center">
          <Button onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {t('contract.more')}
          </Button>
        </Flex>
      )}
    </ListPage>
  );
}
