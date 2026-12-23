import { App, Button, Flex, Select, Table, Typography } from 'antd';
import { useMemo, useState } from 'react';
import { Link } from 'react-router';

import {
  useAssetPicker,
  useChangeCoveredItems,
  useCiPicker,
  useCoveredItems,
  type Contract,
  type CoveredItemsPage,
  type CoveredKind,
} from '@supportx/api-client';
import { ToneTag, WriteButton, reportError, useAccess, useDateTime, useLabel } from '@supportx/ui';

import { SEARCH_DELAY_MS, useDebounced } from '../../useDebounced';

type Item = CoveredItemsPage['items'][number];

const CLOSED = new Set(['canceled', 'renewed']);

/**
 * A contract's covered assets or CIs (REQ-CON-004): paged, never all at once (AC2); added by
 * picker and removed one by one. The owning module names each item as the reader may see it: a
 * hidden one says so, a removed one says it no longer exists (rule d), never its ID.
 */
export function CoveredItems({ contract, kind }: { contract: Contract; kind: CoveredKind }) {
  const t = useLabel();
  const { message } = App.useApp();
  const dates = useDateTime();
  const { can } = useAccess();
  const items = useCoveredItems(contract.id, kind);
  const change = useChangeCoveredItems(contract.id);
  const [search, setSearch] = useState('');
  const typed = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const [picked, setPicked] = useState<string[]>([]);
  const editable = can('contracts.edit') && !CLOSED.has(contract.status);
  const assets = useAssetPicker(typed, null, editable && kind === 'asset');
  const cis = useCiPicker(typed, undefined, editable && kind === 'ci');
  const rows = useMemo(() => items.data?.pages.flatMap((p) => p.items) ?? [], [items.data]);
  const covered = useMemo(() => new Set(rows.map((r) => r.id)), [rows]);
  const options =
    kind === 'asset'
      ? (assets.data ?? []).map((a) => ({
          value: a.id,
          label: <bdi dir="auto">{a.tag === null ? a.name : `${a.tag} · ${a.name}`}</bdi>,
          disabled: covered.has(a.id),
        }))
      : (cis.data?.items ?? []).map((c) => ({
          value: c.id,
          label: <bdi dir="auto">{`${c.display_id} · ${c.name}`}</bdi>,
          disabled: covered.has(c.id),
        }));
  const send = (add: string[], remove: string[]) =>
    change
      .mutateAsync({ kind, add, remove, version: contract.version })
      .then(() => {
        void message.success(
          t(add.length > 0 ? 'contract.items_added' : 'contract.items_removed', {
            count: add.length + remove.length,
          }),
        );
        setPicked([]);
      })
      .catch(reportError);
  const link = (item: Item) => (kind === 'asset' ? `/assets/${item.id}` : `/cmdb/${item.id}`);
  return (
    <Flex vertical gap={12} data-testid={`contract-items-${kind}`}>
      {editable && (
        <Flex gap={8} wrap>
          <Select
            mode="multiple"
            showSearch
            filterOption={false}
            onSearch={setSearch}
            value={picked}
            onChange={setPicked}
            options={options}
            loading={kind === 'asset' ? assets.isFetching : cis.isFetching}
            placeholder={t(`contract.items_pick_${kind}`)}
            aria-label={t(`contract.items_pick_${kind}`)}
            style={{ flex: '1 1 320px' }}
            data-testid={`contract-items-pick-${kind}`}
          />
          <WriteButton
            disabled={picked.length === 0}
            loading={change.isPending}
            onClick={() => void send(picked, [])}
            data-testid={`contract-items-add-${kind}`}
          >
            {t('contract.items_add')}
          </WriteButton>
        </Flex>
      )}
      <Table<Item>
        rowKey="id"
        size="small"
        pagination={false}
        loading={items.isPending}
        dataSource={rows}
        locale={{ emptyText: t(`contract.items_none_${kind}`) }}
        columns={[
          {
            key: 'item',
            title: t(`contract_item_kind.${kind}`),
            render: (_, item) =>
              item.hidden ? (
                <ToneTag tone="default">{t('layout.restricted_hidden')}</ToneTag>
              ) : item.gone ? (
                <Typography.Text type="secondary">{t('contract.ref_gone')}</Typography.Text>
              ) : (
                <Link to={link(item)}>
                  <bdi dir="auto">
                    {item.label === null ? item.name : `${item.label} · ${item.name ?? ''}`}
                  </bdi>
                </Link>
              ),
          },
          {
            key: 'added',
            title: t('contract.items_added_at'),
            render: (_, item) => dates.format(item.added_at),
          },
          ...(editable
            ? [
                {
                  key: 'remove',
                  title: t('contract.items_actions'),
                  render: (_: unknown, item: Item) =>
                    // A hidden item can't be removed by someone who can't see it (the server
                    // refuses too): no button.
                    item.hidden ? null : (
                      <Button
                        size="small"
                        danger
                        onClick={() => void send([], [item.id])}
                        data-testid={`contract-items-remove-${item.id}`}
                      >
                        {t('contract.items_remove')}
                      </Button>
                    ),
                },
              ]
            : []),
        ]}
      />
      {items.hasNextPage && (
        <Flex justify="center">
          <Button onClick={() => void items.fetchNextPage()} loading={items.isFetchingNextPage}>
            {t('contract.more')}
          </Button>
        </Flex>
      )}
    </Flex>
  );
}
