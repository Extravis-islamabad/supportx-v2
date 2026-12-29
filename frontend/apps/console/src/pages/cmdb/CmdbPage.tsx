import { useQueryClient } from '@tanstack/react-query';
import { App, Button, Flex, Input, Segmented, Table, TreeSelect } from 'antd';
import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  ApiError,
  queryKeys,
  useCiStates,
  useCiTypes,
  useCis,
  useRestoreCi,
  type CiListItem,
} from '@supportx/api-client';
import { refreshList, refreshRecord, useListChannel, useTenantChannel } from '@supportx/realtime';
import {
  Acronym,
  FilterBar,
  ListPage,
  NoAccess,
  NotInPlan,
  PageHeader,
  ToneTag,
  WriteButton,
  loadedEmpty,
  reportError,
  useAccess,
  useLicence,
  useAppearance,
  useDateTime,
  useLabel,
} from '@supportx/ui';

import { SEARCH_DELAY_MS, useDebounced } from '../../useDebounced';
import { nameOf, typeTree } from './names';
import { CiImportDrawer } from './CiImportDrawer';
import { CiTypeIcon } from './CiTypeIcon';
import { impactTone, stateTone } from './look';
import { useCmdbRight } from './rights';
import { useLiveCiHealth } from './health/useLiveCiHealth';

/**
 * The CMDB home (template C, D-147): the type tree as the first filter, a search by name, the
 * CI list or the trash; live (rule c) through the cmdb list channels.
 */
export function CmdbPage() {
  const t = useLabel();
  const navigate = useNavigate();
  const { locale } = useAppearance();
  // The person's date format and zone, as everywhere else (QA P5-14: it read "Nov 24, 2026").
  const dates = useDateTime();
  const { can } = useAccess();
  const may = useCmdbRight();
  const { has, isAdmin } = useLicence();
  const allowed = can('cmdb.view');
  const [view, setView] = useState<'current' | 'trash'>('current');
  const [importing, setImporting] = useState(false);
  const [search, setSearch] = useState('');
  const [typeId, setTypeId] = useState<string>();
  const text = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const trash = view === 'trash';
  const filter = useMemo(
    () => (text === '' ? undefined : { field: 'name', op: 'contains' as const, value: text }),
    [text],
  );
  const list = useCis({ filter, typeTree: trash ? undefined : typeId, trash }, allowed);
  const types = useCiTypes(allowed);
  const states = useCiStates(allowed);
  const queryClient = useQueryClient();
  const refresh = () => {
    refreshList(queryClient, [...queryKeys.cmdb.all, 'list']);
  };
  useListChannel(
    allowed ? 'cmdb' : null,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched the list and counts
      refresh();
      void queryClient.invalidateQueries({ queryKey: queryKeys.cmdb.types }); // the counts
      for (const id of message.ids) refreshRecord(queryClient, queryKeys.cmdb.detail(id), message);
    },
    { covers: [[...queryKeys.cmdb.all, 'list'], queryKeys.cmdb.types, queryKeys.cmdb.states] },
  );
  useTenantChannel(
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      if (message.type === 'cmdb.config_changed') {
        void queryClient.invalidateQueries({ queryKey: queryKeys.cmdb.all });
      }
    },
    { covers: [queryKeys.cmdb.all] },
  );

  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  // REQ-CMDB-014: a CI MonetX's last import missed says so here too, before it retires (lane C's
  // MonetX QA, 12-15). Read in batches, live; the trash asks nothing.
  const shownIds = useMemo(() => (trash ? [] : rows.map((row) => row.id)), [rows, trash]);
  const health = useLiveCiHealth(shownIds);
  const typeName = useMemo(() => {
    const found = new Map(
      (types.data?.items ?? []).map((x) => [x.id, nameOf(t, locale, x, 'cmdb_ci_type')]),
    );
    return (id: string) => found.get(id) ?? '';
  }, [types.data, t, locale]);
  const stateName = useMemo(() => {
    const found = new Map(
      (states.data?.items ?? []).map((x) => [x.id, nameOf(t, locale, x, 'cmdb_ci_state')]),
    );
    return (id: string) => found.get(id) ?? '';
  }, [states.data, t, locale]);
  const stateOf = useMemo(() => {
    const found = new Map((states.data?.items ?? []).map((x) => [x.id, x]));
    return (id: string) => found.get(id);
  }, [states.data]);
  // The server's count when it gives one, else the rows once all are loaded (as Assets).
  const total =
    list.data === undefined
      ? undefined
      : (list.data.pages[0]?.estimated_total ?? (list.hasNextPage ? undefined : rows.length));
  const tree = useMemo(
    () => typeTree(types.data?.items ?? [], (x) => nameOf(t, locale, x, 'cmdb_ci_type')),
    [types.data, t, locale],
  );
  if (!has('cmdb')) return <NotInPlan titleKey="nav.cmdb" isAdmin={isAdmin} />;
  if (!allowed) return <NoAccess titleKey="nav.cmdb" />;

  return (
    <ListPage
      testId="cmdb-list"
      header={
        <PageHeader
          title={
            <Acronym meaning={t('term.cmdb')} focusable>
              {t('cmdb.title')}
            </Acronym>
          }
          count={total == null ? undefined : String(total)}
          testId="cmdb-header"
          extra={
            <Flex gap={8} wrap>
              <Button onClick={() => void navigate('/cmdb/views')} data-testid="cmdb-views-link">
                {t('cmdb.views.title')}
              </Button>
              {may('configure') && (
                <Button onClick={() => void navigate('/admin/cmdb')} data-testid="cmdb-types">
                  {t('cmdb.title.types')}
                </Button>
              )}
              {(may('add') || may('edit')) && (
                <WriteButton
                  onClick={() => {
                    setImporting(true);
                  }}
                  data-testid="cmdb-import"
                >
                  {t('cmdb.action.import')}
                </WriteButton>
              )}
              {may('add') && (
                <WriteButton
                  type="primary"
                  onClick={() => void navigate('/cmdb/new')}
                  data-testid="cmdb-new"
                >
                  {t('cmdb.action.new_ci')}
                </WriteButton>
              )}
            </Flex>
          }
        />
      }
      filters={
        <FilterBar
          testId="cmdb-filters"
          view={
            <Segmented<'current' | 'trash'>
              value={view}
              onChange={setView}
              options={[
                { value: 'current', label: t('cmdb.view.current') },
                { value: 'trash', label: t('cmdb.view.trash') },
              ]}
              data-testid="cmdb-view"
            />
          }
          search={
            <Input.Search
              allowClear
              aria-label={t('cmdb.field.name')}
              placeholder={t('cmdb.field.name')}
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
              }}
              data-testid="cmdb-search"
            />
          }
          quick={
            !trash && (
              <TreeSelect
                aria-label={t('cmdb.field.type_id')}
                allowClear
                treeDefaultExpandAll
                placeholder={t('cmdb.all_types')}
                value={typeId}
                onChange={(value: string | undefined) => {
                  setTypeId(value);
                }}
                treeData={tree}
                style={{ minWidth: 240 }}
                data-testid="cmdb-type-tree"
              />
            )
          }
        />
      }
    >
      <div role="region" aria-label={t('cmdb.title')} tabIndex={0} style={{ overflowX: 'auto' }}>
        <Table<CiListItem>
          rowKey="id"
          data-testid="cmdb-table"
          loading={list.isPending && list.fetchStatus === 'fetching'}
          dataSource={rows}
          pagination={false}
          locale={{ emptyText: loadedEmpty(list.isPending, t('cmdb.empty')) }}
          // The whole row opens the CI, as on every other list; the trash opens nothing.
          onRow={(row) => ({
            onClick: () => {
              if (!trash) void navigate(`/cmdb/${row.id}`);
            },
            style: { cursor: trash ? undefined : 'pointer' },
          })}
          columns={[
            {
              key: 'id',
              title: t('cmdb.field.display_id'),
              width: 1,
              // Bold, in the text colour, as the IDs on every other list (R5-UX-30).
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
                    to={`/cmdb/${row.id}`}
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
              title: t('cmdb.field.name'),
              render: (_, row) => {
                const since = health.byId.get(row.id)?.not_seen_since ?? null;
                return since === null ? (
                  <bdi>{row.name}</bdi>
                ) : (
                  <Flex gap={6} wrap align="center">
                    <bdi>{row.name}</bdi>
                    <ToneTag tone="warning" testId={`cmdb-not-seen-${row.display_id}`}>
                      {t('cmdb.health.not_seen_since', { at: dates.format(since) })}
                    </ToneTag>
                  </Flex>
                );
              },
            },
            {
              key: 'type',
              title: t('cmdb.field.type_id'),
              render: (_, row) => (
                <Flex align="center" gap={6}>
                  <CiTypeIcon types={types.data?.items ?? []} typeId={row.type_id} />
                  <bdi>{typeName(row.type_id)}</bdi>
                </Flex>
              ),
            },
            {
              key: 'state',
              title: t('cmdb.field.state_id'),
              render: (_, row) => {
                const state = stateOf(row.state_id);
                // No tag until the states load: never a grey one that turns green (lane C, #937).
                return state === undefined ? null : (
                  <ToneTag tone={stateTone(state)}>{stateName(row.state_id)}</ToneTag>
                );
              },
            },
            {
              key: 'impact',
              title: t('cmdb.field.business_impact'),
              render: (_, row) =>
                row.business_impact === null ? null : (
                  <ToneTag tone={impactTone(row.business_impact)}>
                    {t(`cmdb_impact.${row.business_impact}`)}
                  </ToneTag>
                ),
            },
            {
              key: 'updated',
              title: t('cmdb.field.updated_at'),
              width: 1,
              render: (_, row) => (
                <span style={{ whiteSpace: 'nowrap' }}>{dates.format(row.updated_at)}</span>
              ),
            },
            ...(trash && may('delete')
              ? [
                  {
                    key: 'restore',
                    title: t('cmdb.field.restore'),
                    render: (_: unknown, row: CiListItem) => <RestoreButton row={row} />,
                  },
                ]
              : []),
          ]}
        />
      </div>
      {list.hasNextPage && (
        <Flex justify="center">
          <Button onClick={() => void list.fetchNextPage()} loading={list.isFetchingNextPage}>
            {t('cmdb.more')}
          </Button>
        </Flex>
      )}
      <CiImportDrawer
        open={importing}
        onClose={() => {
          setImporting(false);
        }}
      />
    </ListPage>
  );
}

function RestoreButton({ row }: { row: CiListItem }) {
  const t = useLabel();
  const { message, modal } = App.useApp();
  const restore = useRestoreCi();
  const restored = () => void message.success(t('cmdb.restored', { id: row.display_id }));
  return (
    <WriteButton
      size="small"
      loading={restore.isPending}
      onClick={() => {
        restore.mutate(
          { id: row.id, version: row.version },
          {
            onSuccess: restored,
            onError: (error) => {
              // A CI merged into another: say so, then bring it back on its own (S4b).
              if (!(error instanceof ApiError) || error.code !== 'cmdb_ci_restore_merged') {
                reportError(error);
                return;
              }
              modal.confirm({
                title: t('cmdb.restore_merged.title'),
                content: t('errors.cmdb_ci_restore_merged', {
                  display_id: String(error.params.display_id ?? t('layout.restricted_hidden')),
                }),
                okText: t('cmdb.action.restore'),
                okButtonProps: { 'data-testid': 'cmdb-restore-merged-ok' },
                cancelText: t('actions.cancel'),
                onOk: () =>
                  restore
                    .mutateAsync({ id: row.id, version: row.version, confirmMerged: true })
                    .then(restored, reportError),
              });
            },
          },
        );
      }}
      data-testid={`cmdb-restore-${row.display_id}`}
    >
      {t('cmdb.action.restore')}
    </WriteButton>
  );
}
