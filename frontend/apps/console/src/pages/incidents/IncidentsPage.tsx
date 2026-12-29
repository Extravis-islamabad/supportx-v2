import { StarFilled, StarOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import { Alert, App, Button, Flex, Segmented, Select, Space, Table, theme, Tooltip } from 'antd';
import { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router';

import { useListFormat } from '@supportx/labels';

import {
  allOf,
  queryKeys,
  useCustomFields,
  useIncidentCatalogue,
  useIncidents,
  useIncidentCounters,
  useIncidentListFields,
  useIncidentViewFilters,
  useIncidentViews,
  useListSetting,
  useRestoreIncident,
  useSavedViews,
  useSaveListSetting,
  useStarView,
  useIncidentListDisplay,
  useUnits,
  type BoardGroupBy,
  type BulkAction,
  type BulkJob,
  type FilterExpression,
  type IncidentListItem,
  type ListColumn,
  type ListLayout,
  type SavedView,
} from '@supportx/api-client';
import {
  refreshList,
  refreshRecord,
  useListChannel,
  usePersonalChannel,
  useTenantChannel,
} from '@supportx/realtime';
import {
  ConflictDialog,
  useConflictRetry,
  loadedEmpty,
  NoAccess,
  reportError,
  useAccess,
  useLicence,
  contrastRatio,
  useAppearance,
  useDateTime,
  useLabel,
  WriteButton,
  FilterBar,
  FiltersDrawer,
  ListNotice,
  ListPage,
  HeaderActions,
  PageHeader,
  ResizableHeader,
  useMinWidth,
} from '@supportx/ui';

import { QuickCreateDialog } from './QuickCreateDialog';
import { choiceName, fieldName } from '../customFields/values';
import { useReportWords } from '../reports/names';
import { useIncidentFieldName } from './conflict';
import { scaleLabel } from './labels';
import { COUNTERS } from './counters';
import { PersonalCounters } from './PersonalCounters';
import { MyExportsButton } from '../reports/exports';
import { BulkBar, BulkDialog, BulkJobsButton, BulkProgress } from './list/bulk';
import { ColumnChooser, SelectPageBox } from './list/ColumnChooser';
import { IncidentCalendar } from './IncidentCalendar';
import { IncidentBoard } from './list/IncidentBoard';
import { cardSpecs } from './list/cardModel';
import { IncidentCards } from './list/IncidentCards';
import {
  chosenColumns,
  columnCatalogue,
  GROUP_DEFAULT_MIN_WIDTH,
  sortOf,
  type ColumnContext,
} from './list/columns';
import { ListExport } from './list/ListExport';
import {
  chipsFilter,
  draftOf,
  exportFilter,
  hasWithheld,
  rangeFilter,
  readableMark,
  withoutWithheld,
  useBulkRefresh,
  type SearchChip,
  type Selection,
  type TimeRangeValue,
  type ViewDraft,
} from './list/model';
import { SearchChips } from './list/SearchChips';
import { PRIORITY_COLOURS } from './priorityColours';
import { ActiveRange, TimeRange } from './list/TimeRange';
import { ViewEditor } from './list/ViewEditor';
import { SEARCH_DELAY_MS, useDebounced } from '../../useDebounced';
import { searchOf } from './searchOf';
import { restoredStanding } from './slaWords';
import { useHiddenPersonLabel } from '../../maskedPeople';

// A-06 (Haider 12-17): the due time ascending puts the overdue first, then the soonest due; a
// record with no due time comes last (the server sorts NULLs last ascending). It is the default
// until the person picks another order.
const SORTS = [
  'resolution_due_at',
  '-updated_at',
  '-created_at',
  'priority',
  'display_number',
  'subject',
] as const;
const DEFAULT_SORT = 'resolution_due_at';
// The trash lists the most recently removed first (a removal is its last change): a due time
// means nothing there, and the due order put a just-removed incident last, below the fold
// (QA BUG-16 in #1061's run). Its own sort, kept on the screen, never saved to a view.
const TRASH_SORT = '-updated_at';
const PRIORITIES = ['p1', 'p2', 'p3', 'p4'] as const;
const DEFAULT_VIEW = 'open';
const PAGE_SIZES = [25, 50, 100] as const;
const CUSTOM = 'custom:';
const LISTS_CHANGED = 'work_items.lists_changed';
// Columns whose text may be cut with an ellipsis, and those that stay put when the table scrolls
// sideways (QA 2026-11-05 V1). Tags (status, priority, due) never shrink below their width.
const ELLIPSIS = new Set(['subject', 'requester_id', 'technician_id', 'group_id']);
const STICKY = new Set(['display_id', 'subject']);
const SELECT_WIDTH = 40;
// A-04 (Haider 12-17): the subject keeps at least about 40 characters at 1440.
const SUBJECT_MIN = 280;
// The trash's Restore column, counted in the table's least width.
const RESTORE_WIDTH = 130;
// A problem from at most this many chosen incidents (their IDs go in the new form's address).
const PROBLEM_FROM_MAX = 100;
const VIEWS_CHANGED = 'work_items.views_changed';
const SETTINGS_CHANGED = 'work_items.list_settings_changed';
// On my own channel, what changes only my counts (WP-020d QA BUG-01): a follow or a reply by
// someone else, a direct report gained or lost, a group joined or left. Someone who sees every
// incident follows only the shared list channel, which never hears about these.
const MY_COUNTS_CHANGED = new Set([LISTS_CHANGED, 'users.reports_changed', 'access.changed']);
/**
 * Incidents (REQ-INC-104 to 110, 119, 120): built-in and saved views with live counts, chosen
 * columns per view, a time range, search with chips, a page size, sorting across pages, selection
 * across pages with bulk changes, and the export; live (REQ-WI-005). A view never hides records
 * silently (REQ-INC-152): the page says which view is active and how many records it leaves out.
 */
export function IncidentsPage() {
  const t = useLabel();
  const hiddenPerson = useHiddenPersonLabel();
  const navigate = useNavigate();
  const dates = useDateTime();
  const { can } = useAccess();
  const { has } = useLicence();
  const allowed = can('incidents.view');
  const [mode, setMode] = useState<'current' | 'trash'>('current');
  const [panel, setPanel] = useState<'exports' | 'bulk' | null>(null);
  const [quick, setQuick] = useState(false);
  const wideWindow = useMinWidth(GROUP_DEFAULT_MIN_WIDTH);
  // A built-in view code, or `custom:<saved view id>`.
  const [view, setView] = useState<string>(DEFAULT_VIEW);
  // A filter tried without saving (REQ-INC-106 AC2): this screen only.
  const [trying, setTrying] = useState<FilterExpression | undefined>();
  const [editing, setEditing] = useState<ViewDraft | null>(null);
  const [search, setSearch] = useState('');
  const [trashSort, setTrashSort] = useState<string>(TRASH_SORT);
  const [chips, setChips] = useState<SearchChip[]>([]);
  const [range, setRange] = useState<TimeRangeValue>();
  const [priority, setPriority] = useState<string>();
  // One custom field filter (WP-026, REQ-INC-014 AC1): a pick list or yes/no field and a value.
  const [customKey, setCustomKey] = useState<string>();
  const [customValue, setCustomValue] = useState<string>();
  const [filtersOpen, setFiltersOpen] = useState(false);
  // Filters set in the drawer, counted on the bar's "Filters" button (D-124).
  const drawerCount = (customValue === undefined ? 0 : 1) + (range === undefined ? 0 : 1);
  // The selection belongs to one list: a new view, filter or trash starts empty ("all N" meant
  // the old list).
  const [picked, setPicked] = useState<Selection & { list: string }>({
    ids: [],
    all: false,
    list: '',
  });
  const [bulkAction, setBulkAction] = useState<BulkAction | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const text = useDebounced(search.trim(), SEARCH_DELAY_MS);
  const trash = mode === 'trash';
  const customFields = useCustomFields('incident', false, allowed);
  const savedViews = useSavedViews(allowed && !trash);
  const star = useStarView();
  const saved: SavedView | undefined = view.startsWith(CUSTOM)
    ? savedViews.data?.find((v) => v.id === view.slice(CUSTOM.length))
    : undefined;
  const builtIn = view.startsWith(CUSTOM) ? null : view;
  const settingKey = trash ? 'all' : view;
  const setting = useListSetting(settingKey, allowed);
  const saveSetting = useSaveListSetting();
  const listFields = useIncidentListFields(allowed);
  const viewFilters = useIncidentViewFilters(allowed && !trash);
  const words = useReportWords();
  const { locale, mode: themeMode } = useAppearance();
  const { token } = theme.useToken();
  const listFormat = useListFormat();
  const zone = dates.zone;
  const filterable = (customFields.data ?? []).filter(
    (f) =>
      f.field_type === 'choice' || f.field_type === 'multi_choice' || f.field_type === 'yes_no',
  );
  const customField = filterable.find((f) => f.key === customKey);
  const customCondition: FilterExpression | undefined =
    customField === undefined || customValue === undefined
      ? undefined
      : {
          field: `custom.${customField.key}`,
          op: 'eq',
          value: customField.field_type === 'yes_no' ? customValue === 'yes' : customValue,
        };
  // What narrows the view on this screen (search, chips, time range, quick filters).
  const narrowing = useMemo(
    () =>
      allOf(
        searchOf(text),
        chipsFilter(chips),
        rangeFilter(range, zone),
        priority === undefined ? undefined : { field: 'priority', op: 'eq', value: priority },
        customCondition,
      ),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the condition is derived from these
    [text, chips, range, zone, priority, customField?.key, customField?.field_type, customValue],
  );
  // A saved view's condition on a field they cannot see now is left out, and said so (lane C).
  const viewFilter = useMemo(
    () => trying ?? withoutWithheld(saved?.filter),
    [trying, saved?.filter],
  );
  const partlyWithheld = trying === undefined && hasWithheld(saved?.filter);
  const filter = useMemo(() => allOf(viewFilter, narrowing), [viewFilter, narrowing]);

  // Columns, sort and page size: yours for this view, else the saved view's, else the defaults.
  const catalogue = useIncidentCatalogue(allowed);
  // REQ-INC-115: their own colouring for this view, else the tenant's default.
  const listDisplay = useIncidentListDisplay(allowed);
  const fields = useMemo(() => listFields.data ?? [], [listFields.data]);
  const columnSpecs = useMemo(() => columnCatalogue(fields), [fields]);
  // What this reader may see among the list's fields (ADR-047): the board's cards show no other.
  const readableFields = useMemo(() => new Set(fields.map((f) => f.name)), [fields]);
  const stored = setting.data;
  // Yours once saved, or once changed here before the first save has answered (QA10-P1-10:
  // the cache holds your change at once, still without a version).
  const yours = stored !== undefined && (stored.version != null || stored.columns.length > 0);
  const columns = chosenColumns(
    yours ? stored.columns : (saved?.columns ?? []),
    columnSpecs,
    wideWindow,
  );
  // The table's least width: every column at its width, but the subject at its minimum, since it
  // takes whatever room is left (D-147 template C). The table fits its card at 1280 and 1440, and
  // scrolls sideways only below that, or when someone chooses many or wide columns.
  // The trash has no selection column but a Restore column pinned to the end: both count, or
  // the table outgrows its scrolling box and Restore leaves the screen at 1280 (QA BUG-16; the
  // coordinator's 12-23 measurement: the subject got 90 px there).
  const tableWidth =
    (trash ? RESTORE_WIDTH : SELECT_WIDTH) +
    columns.reduce(
      (sum, c) =>
        sum +
        (c.key === 'subject'
          ? // A subject someone widened keeps its width; otherwise only its minimum counts.
            Math.max(SUBJECT_MIN, c.width ?? 0)
          : (c.width ?? columnSpecs.get(c.key)?.width ?? 0)),
      0,
    );
  // A column being dragged shows its new width at once; the save follows on release.
  const [dragged, setDragged] = useState<{ key: string; width: number } | null>(null);
  const sort = trash ? trashSort : (stored?.sort ?? saved?.sort ?? DEFAULT_SORT);
  const pageSize = stored?.page_size ?? 50;
  const saveSettings = (change: {
    columns?: ListColumn[];
    sort?: string;
    page_size?: number;
    layout?: ListLayout | null;
    group_by?: BoardGroupBy | null;
  }) => {
    saveSetting.mutate(
      {
        viewKey: settingKey,
        // The whole setting is replaced: keep what this change does not touch, or a column
        // change would drop the person's row colouring and layout.
        setting: {
          columns: change.columns ?? columns,
          sort: change.sort ?? sort,
          page_size: change.page_size ?? pageSize,
          row_colour_by: setting.data?.row_colour_by ?? null,
          layout: change.layout === undefined ? (setting.data?.layout ?? null) : change.layout,
          group_by:
            change.group_by === undefined ? (setting.data?.group_by ?? null) : change.group_by,
        },
      },
      { onError: reportError },
    );
  };

  // A sort chosen in the trash stays with the trash (its columns are the "all" view's).
  const chooseSort = (next: string) => {
    if (trash) setTrashSort(next);
    else saveSettings({ sort: next });
  };

  const list = useIncidents(
    { view: builtIn ?? undefined, filter, sort, limit: pageSize, trash },
    // The calendar and the board ask for their own; the table's pages are not fetched behind.
    allowed &&
      (builtIn !== null || saved !== undefined || trash) &&
      (trash || (setting.data?.layout !== 'calendar' && setting.data?.layout !== 'board')),
  );
  const views = useIncidentViews(allowed && !trash);
  // A link to a view (`?view=open`, `?view=custom:<id>`, the D-176 notice's link): opened once
  // it is known to be theirs; an unknown or unusable one leaves the default, without an error.
  const [params] = useSearchParams();
  const linkedView = params.get('view');
  const [linkChecked, setLinkChecked] = useState(linkedView === null);
  if (!linkChecked && linkedView !== null) {
    const custom = linkedView.startsWith(CUSTOM);
    const known = custom ? savedViews.data : views.data;
    if (known !== undefined || savedViews.isError || views.isError) {
      const usable = custom
        ? (savedViews.data ?? []).some((v) => `${CUSTOM}${v.id}` === linkedView)
        : (views.data ?? []).some((v) => v.view === linkedView) ||
          (COUNTERS as readonly string[]).includes(linkedView);
      if (usable) setView(linkedView);
      setLinkChecked(true);
    }
  }
  // Counter views say what they leave out like the built-in ones (Area 15; QA BUG-06).
  const counters = useIncidentCounters(allowed && !trash);
  const groups = useUnits('groups', allowed);
  const groupNames = new Map((groups.data ?? []).map((g) => [g.id, g.name]));

  const queryClient = useQueryClient();
  // The lists, the views' counts and the counters: what `refreshLists` refetches.
  const listKeys = [
    [...queryKeys.incidents.all, 'list'],
    queryKeys.incidents.views,
    queryKeys.incidents.counters,
  ] as const;
  const refreshLists = () => {
    for (const key of listKeys) refreshList(queryClient, key);
  };
  useListChannel(
    allowed ? 'incidents' : null,
    (message) => {
      if (message.covered === true) return;
      refreshLists();
      for (const id of message.ids) {
        refreshRecord(queryClient, queryKeys.incidents.detail(id), message);
      }
    },
    { covers: listKeys },
  );
  // A bulk job's batch: one refresh for the whole batch (REQ-INC-120), not one per record.
  useBulkRefresh('incident', refreshLists);
  useTenantChannel(
    (message) => {
      if (message.covered !== true && message.type === VIEWS_CHANGED)
        refreshList(queryClient, queryKeys.incidents.savedViews);
    },
    { covers: [queryKeys.incidents.savedViews] },
  );
  usePersonalChannel(
    (message) => {
      if (message.covered === true) return;
      if (MY_COUNTS_CHANGED.has(message.type)) refreshLists();
      if (message.type === VIEWS_CHANGED) refreshList(queryClient, queryKeys.incidents.savedViews);
      if (message.type === SETTINGS_CHANGED && message.ids.includes(settingKey)) {
        refreshList(queryClient, queryKeys.incidents.listSetting(settingKey));
      }
    },
    {
      covers: [
        ...listKeys,
        queryKeys.incidents.savedViews,
        queryKeys.incidents.listSetting(settingKey),
      ],
    },
  );
  const listKey = JSON.stringify([view, filter ?? null, trash]);
  const selection: Selection = picked.list === listKey ? picked : { ids: [], all: false };
  const setSelection = (next: Selection) => {
    setPicked({ ...next, list: listKey });
  };

  const rows = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  // REQ-INC-115 AC2: rows changed by someone else since you opened them (the list refetches live).
  const unread = useMemo(
    () => new Set(list.data?.pages.flatMap((page) => page.unread ?? []) ?? []),
    [list.data],
  );
  const colourBy = setting.data?.row_colour_by ?? listDisplay.data?.row_colour_by ?? 'none';
  // REQ-INC-111/112 (S3b): the person's own layout for this view; the trash is always the table.
  const layout: ListLayout = trash ? 'table' : (setting.data?.layout ?? 'table');
  // AC1: the status's or priority's own colour as a mark at the row's start, darkened (lightened
  // in dark mode) until it reads against the row (3:1).
  const markOf = (row: IncidentListItem): string | undefined => {
    const stored =
      colourBy === 'status'
        ? catalogue.data?.statuses.find((s) => s.code === row.status)?.colour
        : colourBy === 'priority'
          ? (catalogue.data?.scales.find((v) => v.scale === 'priority' && v.code === row.priority)
              ?.colour ?? PRIORITY_COLOURS[row.priority])
          : undefined;
    return stored === undefined
      ? undefined
      : readableMark(stored, token.colorBgContainer, contrastRatio, themeMode !== 'light');
  };
  const people = useMemo(
    () =>
      Object.assign({}, ...(list.data?.pages.map((p) => p.people) ?? [])) as Record<
        string,
        { display_name: string; email: string }
      >,
    [list.data],
  );
  if (!allowed) return <NoAccess titleKey="nav.incidents" />;
  const counts = new Map(
    [...(views.data ?? []), ...(counters.data ?? []).map((c) => ({ ...c, view: c.counter }))].map(
      (v) => [v.view, { count: v.count, capped: v.capped }],
    ),
  );
  const total = list.data?.pages[0]?.estimated_total ?? null;
  const context: ColumnContext = {
    t,
    words,
    dates,
    catalogue: catalogue.data,
    people,
    groupNames,
    locale,
    list: listFormat,
    hiddenPerson,
  };
  const current = sortOf(sort);
  // REQ-INC-107 AC1: starred views first (yours only), then yours and those shared with you.
  const starred = (savedViews.data ?? []).filter((v) => v.favourite);
  const mine = (savedViews.data ?? []).filter((v) => v.mine && !v.favourite);
  const shared = (savedViews.data ?? []).filter((v) => !v.mine && !v.favourite);
  const viewName = saved?.name ?? t(`work_item_view.${view}`);
  const exported = exportFilter(builtIn, viewFilters.data, filter);
  // Cancel is the change list's own (REQ-CHG-101); moving to the trash is every list's (QA P2-08).
  const bulkAllowed = (action: BulkAction) =>
    action !== 'cancel' &&
    action !== 'assign_role' &&
    can(action === 'resolve' || action === 'close' ? 'incidents.edit' : `incidents.${action}`);

  // Rows selected: the selection bar takes the toolbar's place (Haider, 2026-11-10), so the
  // list keeps one control row; it goes once nothing is selected.
  const selected = !trash && (selection.all || selection.ids.length > 0);
  const bulkBar = selected ? (
    <BulkBar
      selection={selection}
      onSelection={setSelection}
      pageCount={rows.length}
      total={total}
      capped={total !== null && total >= 1000 && list.hasNextPage}
      onAction={setBulkAction}
      canEdit={bulkAllowed}
      extra={
        // One problem from the chosen incidents (REQ-PRB-011 AC1, WP-044c S1): the new-problem
        // form starts from them. Chosen rows only, as their IDs travel in the address.
        has('problem') && can('problems.create') ? (
          <Tooltip
            title={
              selection.all || selection.ids.length === 0
                ? t('incidents.bulk.select_first')
                : selection.ids.length > PROBLEM_FROM_MAX
                  ? t('incidents.bulk.too_many', { max: PROBLEM_FROM_MAX })
                  : undefined
            }
          >
            <span>
              <Button
                disabled={
                  selection.all ||
                  selection.ids.length === 0 ||
                  selection.ids.length > PROBLEM_FROM_MAX
                }
                onClick={() => void navigate(`/problems/new?incidents=${selection.ids.join(',')}`)}
                data-testid="inc-bulk-create-problem"
              >
                {t('problems.create_from_incident')}
              </Button>
            </span>
          </Tooltip>
        ) : undefined
      }
    />
  ) : undefined;
  return (
    <ListPage
      testId="inc-list"
      header={
        <PageHeader
          title={t(trash ? 'incidents.trash' : 'incidents.title')}
          // The way back from the trash is right there, not only in "More" (QA10-P1-18).
          back={
            trash
              ? {
                  label: t('incidents.title'),
                  onClick: () => {
                    setMode('current');
                  },
                }
              : undefined
          }
          extra={
            // D-147 template C: at most three header buttons, the rest in "More". The current
            // and trash switch moved to the toolbar row.
            <HeaderActions
              testId="inc-header-actions"
              buttons={
                trash
                  ? []
                  : [
                      // Quick create without leaving the list (REQ-INC-018): its own button
                      // before New, so the main action stays last (template C, lane C).
                      ...(can('incidents.create')
                        ? [
                            {
                              key: 'quick',
                              node: (
                                <WriteButton
                                  onClick={() => {
                                    setQuick(true);
                                  }}
                                  data-testid="inc-quick-open"
                                >
                                  {t('incidents.quick.open')}
                                </WriteButton>
                              ),
                              overflow: {
                                key: 'quick',
                                label: t('incidents.quick.open'),
                                onClick: () => {
                                  setQuick(true);
                                },
                                testId: 'inc-quick-open-menu',
                              },
                            },
                          ]
                        : []),
                      {
                        key: 'export',
                        node: (
                          <ListExport
                            title={viewName}
                            filter={exported}
                            columns={columns.map((c) => c.key)}
                            sort={sort}
                            myExports={false}
                          />
                        ),
                      },
                    ]
              }
              more={[
                // Current or trash (D-147: one toolbar row; the switch lives in "More").
                ...(can('incidents.delete')
                  ? [
                      {
                        key: 'mode',
                        label: t(trash ? 'incidents.current' : 'incidents.trash'),
                        onClick: () => {
                          setMode(trash ? 'current' : 'trash');
                        },
                        testId: 'inc-mode',
                      },
                    ]
                  : []),
                ...(trash
                  ? []
                  : [
                      ...(can('reports.export')
                        ? [
                            {
                              key: 'my-exports',
                              label: t('reports.my_exports'),
                              onClick: () => {
                                setPanel('exports');
                              },
                              testId: 'report-my-exports',
                            },
                          ]
                        : []),
                      {
                        key: 'bulk-jobs',
                        label: t('incidents.bulk.recent'),
                        onClick: () => {
                          setPanel('bulk');
                        },
                        testId: 'inc-bulk-jobs',
                      },
                    ]),
              ]}
              primary={
                // Nothing is made in the trash (QA10-P1-18).
                can('incidents.create') && !trash ? (
                  <WriteButton
                    type="primary"
                    onClick={() => void navigate('/incidents/new')}
                    data-testid="inc-new"
                  >
                    {t('incidents.new')}
                  </WriteButton>
                ) : undefined
              }
            />
          }
        />
      }
    >
      <QuickCreateDialog
        open={quick}
        onClose={() => {
          setQuick(false);
        }}
      />
      <MyExportsButton
        button={false}
        open={panel === 'exports'}
        onOpenChange={(open) => {
          if (!open) setPanel(null);
        }}
      />
      <BulkJobsButton
        onOpen={setJobId}
        button={false}
        open={panel === 'bulk'}
        onOpenChange={(open) => {
          if (!open) setPanel(null);
        }}
      />
      {!trash && (
        <PersonalCounters
          counters={counters.data}
          active={view}
          onOpen={(code) => {
            setTrying(undefined);
            setView(code);
          }}
        />
      )}
      <FilterBar
        testId="inc-filterbar"
        selection={bulkBar}
        view={
          <>
            {!trash && (
              // Straight in the bar, not a wrapping box of their own: Chrome sizes such a box to
              // its widest child, which pushed "New view" under the selector (WP-020d QA BUG-02).
              // The bar still wraps them on a phone.
              <>
                <Select
                  aria-label={t('incidents.view')}
                  // Many views: searchable by name.
                  showSearch
                  optionFilterProp="label"
                  prefix={`${t('incidents.view')}:`}
                  value={view}
                  onChange={(next: string) => {
                    setTrying(undefined);
                    setView(next);
                  }}
                  options={[
                    ...(starred.length > 0
                      ? [
                          {
                            label: t('incidents.views.starred'),
                            title: t('incidents.views.starred'),
                            options: starred.map((v) => ({
                              value: `${CUSTOM}${v.id}`,
                              label: v.name,
                            })),
                          },
                        ]
                      : []),
                    {
                      label: t('incidents.views.built_in'),
                      title: t('incidents.views.built_in'),
                      options: [
                        ...(views.data ?? [{ view: DEFAULT_VIEW, count: 0, capped: false }]).map(
                          (v) => ({
                            value: v.view,
                            label: `${t(`work_item_view.${v.view}`)} (${String(v.count)}${v.capped ? '+' : ''})`,
                          }),
                        ),
                        // A personal counter opened its view (REQ-INC-128 AC2): name it like the others.
                        ...((COUNTERS as readonly string[]).includes(view)
                          ? [{ value: view, label: t(`work_item_view.${view}`) }]
                          : []),
                      ],
                    },
                    ...(mine.length > 0
                      ? [
                          {
                            label: t('incidents.views.mine'),
                            title: t('incidents.views.mine'),
                            options: mine.map((v) => ({
                              value: `${CUSTOM}${v.id}`,
                              label: v.name,
                            })),
                          },
                        ]
                      : []),
                    ...(shared.length > 0
                      ? [
                          {
                            label: t('incidents.views.shared_with_me'),
                            title: t('incidents.views.shared_with_me'),
                            options: shared.map((v) => ({
                              value: `${CUSTOM}${v.id}`,
                              label: v.name,
                            })),
                          },
                        ]
                      : []),
                  ]}
                  style={{ width: 'min(240px, 100%)' }}
                  data-testid="inc-view"
                />
                {saved !== undefined && (
                  <Tooltip
                    title={t(saved.favourite ? 'incidents.views.unstar' : 'incidents.views.star')}
                  >
                    <Button
                      icon={saved.favourite ? <StarFilled /> : <StarOutlined />}
                      aria-label={t(
                        saved.favourite ? 'incidents.views.unstar' : 'incidents.views.star',
                      )}
                      aria-pressed={saved.favourite}
                      loading={star.isPending}
                      onClick={() => {
                        star.mutate(
                          { id: saved.id, starred: !saved.favourite },
                          { onError: reportError },
                        );
                      }}
                      data-testid="inc-view-star"
                    />
                  </Tooltip>
                )}
                {saved?.mine === true && (
                  <Button
                    onClick={() => {
                      setEditing(draftOf(saved));
                    }}
                    data-testid="inc-view-edit"
                  >
                    {t('incidents.views.edit')}
                  </Button>
                )}
                <Button
                  onClick={() => {
                    setEditing(draftOf(undefined));
                  }}
                  data-testid="inc-view-new"
                >
                  {t('incidents.views.new')}
                </Button>
              </>
            )}
          </>
        }
        search={
          <>
            <SearchChips
              text={search}
              onText={setSearch}
              chips={chips}
              onChips={setChips}
              fields={fields}
              words={words}
            />
            <ActiveRange
              value={range}
              onChange={setRange}
              words={words}
              testId="inc-time-active-list"
            />
          </>
        }
        quick={
          <>
            <Select
              aria-label={t('work_item.field.priority')}
              prefix={`${t('work_item.field.priority')}:`}
              value={priority ?? ''}
              onChange={(value) => {
                setPriority(value === '' ? undefined : value);
              }}
              options={[
                { value: '', label: t('users.any') },
                ...PRIORITIES.map((p) => ({
                  value: p,
                  label: scaleLabel(t, catalogue.data, 'priority', p, locale),
                })),
              ]}
              style={{ minWidth: 'min(160px, 100%)' }}
              data-testid="inc-filter-priority"
            />
          </>
        }
        filtersCount={drawerCount}
        onOpenFilters={() => {
          setFiltersOpen(true);
        }}
        extra={
          // The trash shows its fixed columns; choosing columns there would change the list's.
          trash ? undefined : (
            <>
              {/* Template B: a labelled switch in the toolbar row, not a header action (lane C). */}
              <Segmented<ListLayout>
                aria-label={t('incidents.layout')}
                value={layout}
                // Until the person's setting is read, a save would replace what it holds.
                disabled={setting.data === undefined}
                onChange={(next) => {
                  saveSettings({ layout: next === 'table' ? null : next });
                }}
                options={(['table', 'cards', 'board', 'calendar'] as const).map((value) => ({
                  value,
                  label: t(`list_layout.${value}`),
                }))}
                data-testid="inc-layout"
              />
              <ColumnChooser
                columns={columns}
                catalogue={columnSpecs}
                context={context}
                onChange={(next) => {
                  saveSettings({ columns: next });
                }}
              />
            </>
          )
        }
      />
      <FiltersDrawer
        open={filtersOpen}
        onClose={() => {
          setFiltersOpen(false);
        }}
        testId="inc-filters"
      >
        {filterable.length > 0 && (
          <Space.Compact>
            <Select
              aria-label={t('custom_fields.filter_field')}
              placeholder={t('custom_fields.filter_field')}
              allowClear
              value={customField?.key}
              onChange={(key: string | undefined) => {
                setCustomKey(key);
                setCustomValue(undefined);
              }}
              // Retired fields still find old records, under their own heading (D-091, O5).
              options={[
                ...filterable
                  .filter((f) => !f.retired)
                  .map((f) => ({ value: f.key, label: fieldName(f, locale) })),
                ...(filterable.some((f) => f.retired)
                  ? [
                      {
                        label: t('custom_fields.retired_fields'),
                        title: t('custom_fields.retired_fields'),
                        options: filterable
                          .filter((f) => f.retired)
                          .map((f) => ({ value: f.key, label: fieldName(f, locale) })),
                      },
                    ]
                  : []),
              ]}
              style={{ minWidth: 'min(180px, 100%)' }}
              data-testid="inc-filter-custom-field"
            />
            {customField !== undefined && (
              <Select
                aria-label={t('custom_fields.filter_value', {
                  field: fieldName(customField, locale),
                })}
                placeholder={t('users.any')}
                allowClear
                value={customValue}
                onChange={(value: string | undefined) => {
                  setCustomValue(value);
                }}
                options={
                  customField.field_type === 'yes_no'
                    ? [
                        { value: 'yes', label: t('custom_fields.yes') },
                        { value: 'no', label: t('custom_fields.no') },
                      ]
                    : customField.choices.map((c) => ({
                        value: c.code ?? '',
                        label: choiceName(t, customField, c.code ?? '', locale),
                      }))
                }
                style={{ minWidth: 'min(180px, 100%)' }}
                data-testid="inc-filter-custom-value"
              />
            )}
          </Space.Compact>
        )}
        <TimeRange value={range} onChange={setRange} words={words} />
        <Select
          aria-label={t('users.sort')}
          prefix={`${t('users.sort')}:`}
          value={sort}
          onChange={(next: string) => {
            chooseSort(next);
          }}
          options={[
            ...SORTS.map((s) => ({ value: s, label: t(`incidents.sort.${s}`) })),
            // A column's sort (any sortable field) names its column and direction.
            ...((SORTS as readonly string[]).includes(sort)
              ? []
              : [
                  {
                    value: sort,
                    label: t(current.descending ? 'incidents.sort.desc' : 'incidents.sort.asc', {
                      field: words.field(current.field),
                    }),
                  },
                ]),
          ]}
          style={{ minWidth: 'min(220px, 100%)' }}
          data-testid="inc-sort"
        />
        <Select<number>
          aria-label={t('incidents.page_size')}
          prefix={`${t('incidents.page_size')}:`}
          value={pageSize}
          onChange={(next) => {
            saveSettings({ page_size: next });
          }}
          options={PAGE_SIZES.map((n) => ({ value: n, label: String(n) }))}
          data-testid="inc-page-size"
        />
      </FiltersDrawer>
      {partlyWithheld && (
        <Alert
          type="info"
          showIcon
          data-testid="inc-view-withheld"
          message={t('incidents.views.withheld')}
        />
      )}
      {trying !== undefined && (
        <Alert
          type="warning"
          showIcon
          data-testid="inc-trying"
          message={t('incidents.views.trying')}
          action={
            <Button
              size="small"
              onClick={() => {
                setTrying(undefined);
              }}
            >
              {t('incidents.views.stop_trying')}
            </Button>
          }
        />
      )}
      {!trash && (
        <ViewNotice
          view={view}
          name={viewName}
          inView={builtIn !== null ? counts.get(view)?.count : (total ?? undefined)}
          everything={counts.get('all')}
          filtered={narrowing !== undefined}
          shown={total}
          onShowAll={() => {
            setTrying(undefined);
            setView('all');
          }}
        />
      )}
      {layout === 'calendar' ? (
        <IncidentCalendar view={builtIn ?? undefined} filter={filter} />
      ) : layout === 'board' ? (
        <IncidentBoard
          readable={readableFields}
          view={builtIn ?? undefined}
          filter={filter}
          groupBy={setting.data?.group_by ?? 'status'}
          onGroupBy={(next) => {
            saveSettings({ group_by: next === 'status' ? null : next });
          }}
        />
      ) : layout === 'cards' ? (
        <IncidentCards
          rows={rows}
          specs={cardSpecs(columnSpecs, fields)}
          context={context}
          unread={unread}
          markOf={markOf}
          selected={new Set(selection.all ? rows.map((r) => r.id) : selection.ids)}
          onSelect={(id, on) => {
            const ids = selection.all ? rows.map((r) => r.id) : selection.ids;
            setSelection({ ids: on ? [...ids, id] : ids.filter((x) => x !== id), all: false });
          }}
          empty={loadedEmpty(list.isPending, t('incidents.empty'))}
        />
      ) : (
        <Table<IncidentListItem>
          rowKey="id"
          data-testid="inc-table"
          loading={list.isPending && list.fetchStatus === 'fetching'}
          dataSource={rows}
          pagination={false}
          // At least the columns' own widths: wider boxes give the room to the subject, narrower
          // ones scroll with a visible scrollbar while the ID and subject stay put (QA 2026-11-05 V1).
          scroll={{ x: tableWidth }}
          components={{ header: { cell: ResizableHeader } }}
          rowSelection={
            trash
              ? undefined
              : {
                  fixed: true, // stays with the ID and subject when the table scrolls sideways
                  columnWidth: SELECT_WIDTH, // the width the table's least width counts
                  selectedRowKeys: selection.all ? rows.map((r) => r.id) : selection.ids,
                  columnTitle: (
                    <SelectPageBox
                      checked={
                        rows.length > 0 && (selection.all || selection.ids.length === rows.length)
                      }
                      indeterminate={
                        !selection.all &&
                        selection.ids.length > 0 &&
                        selection.ids.length < rows.length
                      }
                      onChange={(checked) => {
                        setSelection({ ids: checked ? rows.map((r) => r.id) : [], all: false });
                      }}
                      label={t('incidents.bulk.select_page')}
                    />
                  ),
                  onChange: (keys) => {
                    setSelection({ ids: keys.map(String), all: false });
                  },
                  getCheckboxProps: (row) => ({
                    title: t('incidents.bulk.select_row', { id: row.display_id }),
                  }),
                }
          }
          locale={{
            emptyText: loadedEmpty(
              list.isPending,
              t(trash ? 'incidents.trash_empty' : 'incidents.empty'),
            ),
          }}
          onChange={(_pagination, _filters, sorter) => {
            const one = Array.isArray(sorter) ? sorter[0] : sorter;
            const spec = columnSpecs.get(String(one?.columnKey ?? ''));
            if (spec?.sortField === undefined) return;
            const next =
              one?.order === 'ascend'
                ? spec.sortField
                : one?.order === 'descend'
                  ? `-${spec.sortField}`
                  : trash
                    ? TRASH_SORT
                    : DEFAULT_SORT;
            chooseSort(next);
          }}
          onRow={(row) =>
            trash
              ? { 'data-testid': `inc-row-${row.display_id}` }
              : {
                  onClick: () => void navigate(`/incidents/${row.id}`),
                  style: { cursor: 'pointer', fontWeight: unread.has(row.id) ? 600 : undefined },
                  'data-testid': `inc-row-${row.display_id}`,
                  'data-unread': unread.has(row.id) ? 'true' : undefined,
                }
          }
          columns={[
            ...columns.flatMap((column, index) => {
              const spec = columnSpecs.get(column.key);
              if (spec === undefined) return [];
              const own = column.width ?? spec.width;
              const width = dragged?.key === column.key ? dragged.width : own;
              return [
                {
                  key: spec.key,
                  title: spec.title(context),
                  // The subject takes what is left over; the others keep their width.
                  width: spec.key === 'subject' && dragged?.key !== 'subject' ? undefined : width,
                  // Text that does not fit ends in an ellipsis; the cell's own tooltip holds it all.
                  ellipsis: ELLIPSIS.has(spec.key) ? { showTitle: spec.key !== 'subject' } : false,
                  fixed: STICKY.has(spec.key) ? ('left' as const) : undefined,
                  // Server-side sort, across every page (REQ-INC-104 AC2).
                  sorter: spec.sortField !== undefined,
                  sortOrder:
                    spec.sortField !== undefined && current.field === spec.sortField
                      ? current.descending
                        ? ('descend' as const)
                        : ('ascend' as const)
                      : null,
                  render: (_: unknown, row: IncidentListItem) =>
                    // Unread is said in words too, not by bold alone (lane C): a dot for the eye,
                    // "Unread" for a screen reader, in the row's first cell.
                    // One row with the cell's own content, which may be a block (the channel
                    // icon): the dot no longer sits on a line of its own (QA 12-12 #12).
                    // The dot's place is kept on read rows too, so IDs line up and the column's
                    // width counts it (QA 12-14 R5-UX-9: "INC-88" was cut to "INC-8").
                    index === 0 ? (
                      <Flex align="center" gap={6} wrap={false}>
                        <span
                          aria-hidden="true"
                          data-testid={unread.has(row.id) ? 'inc-unread-dot' : undefined}
                          style={{
                            display: 'inline-block',
                            width: 8,
                            height: 8,
                            borderRadius: '50%',
                            background: unread.has(row.id) ? token.colorPrimary : 'transparent',
                            flex: 'none',
                          }}
                        />
                        {unread.has(row.id) && (
                          <span className="sx-visually-hidden">{t('incidents.unread')}</span>
                        )}
                        {spec.render(row, context)}
                      </Flex>
                    ) : (
                      spec.render(row, context)
                    ),
                  // The row's colour mark sits at the start of its first column (RTL follows).
                  ...(index === 0 && colourBy !== 'none'
                    ? {
                        onCell: (row: IncidentListItem) => {
                          const mark = markOf(row);
                          return mark === undefined
                            ? {}
                            : {
                                style: { borderInlineStart: `4px solid ${mark}` },
                                'data-row-mark': mark,
                              };
                        },
                      }
                    : {}),
                  onHeaderCell: () =>
                    ({
                      width: own,
                      defaultWidth: spec.width,
                      // The subject never gets too narrow to read (Haider, 2026-11-10).
                      minWidth: spec.key === 'subject' ? SUBJECT_MIN : undefined,
                      resizeLabel: t('incidents.columns.resize', { column: spec.title(context) }),
                      onPreview: (next: number | null) => {
                        setDragged(next === null ? null : { key: column.key, width: next });
                      },
                      onResize: (next: number) => {
                        saveSettings({
                          columns: columns.map((c) =>
                            c.key === column.key ? { ...c, width: next } : c,
                          ),
                        });
                      },
                    }) as React.HTMLAttributes<HTMLElement>,
                },
              ];
            }),
            ...(trash
              ? [
                  {
                    key: 'restore',
                    title: t('incidents.restore'),
                    fixed: 'right' as const, // always in view, however wide the table (QA BUG-16)
                    width: RESTORE_WIDTH,
                    render: (_: unknown, row: IncidentListItem) => <RestoreButton row={row} />,
                  },
                ]
              : []),
          ]}
        />
      )}
      {/* The table's and the cards' next page only: the board's columns and the calendar load
          their own (the table's pages stay cached behind them; matrix run 44751058148). */}
      {list.hasNextPage && (layout === 'table' || layout === 'cards') && (
        <Flex justify="center">
          <Button
            onClick={() => void list.fetchNextPage()}
            loading={list.isFetchingNextPage}
            data-testid="inc-more"
          >
            {t('incidents.more')}
          </Button>
        </Flex>
      )}
      <ViewEditor
        draft={editing}
        onClose={() => {
          setEditing(null);
        }}
        onApply={(tried) => {
          setTrying(tried);
          setEditing(null);
        }}
        onSaved={(view: SavedView | null) => {
          setEditing(null);
          setTrying(undefined);
          setView(view === null ? DEFAULT_VIEW : `${CUSTOM}${view.id}`);
        }}
        fields={fields}
        words={words}
        columns={columns}
        sort={sort}
      />
      <BulkDialog
        action={bulkAction}
        count={selection.all ? (total ?? 0) : selection.ids.length}
        request={
          selection.all
            ? { query: { view: builtIn ?? undefined, filter } }
            : { recordIds: selection.ids }
        }
        onClose={() => {
          setBulkAction(null);
        }}
        onStarted={(job: BulkJob) => {
          setBulkAction(null);
          setSelection({ ids: [], all: false });
          setJobId(job.id);
        }}
      />
      <BulkProgress
        jobId={jobId}
        onClose={() => {
          setJobId(null);
        }}
      />
    </ListPage>
  );
}

/**
 * Which view is active and what it leaves out (Area 15: no silent hiding). "Everything" counts
 * all incidents the user may see; the difference is what the view (plus search) does not show.
 */
function ViewNotice({
  view,
  name,
  inView,
  everything,
  filtered,
  shown,
  onShowAll,
}: {
  view: string;
  name: string;
  inView: number | undefined;
  everything: { count: number; capped: boolean } | undefined;
  filtered: boolean;
  shown: number | null;
  onShowAll: () => void;
}) {
  const t = useLabel();
  if (inView === undefined || everything === undefined) return null;
  const hidden = Math.max(0, everything.count - inView);
  const parts = [t('incidents.view_notice', { view: name, count: inView })];
  if (filtered && shown !== null) parts.push(t('incidents.filter_notice', { count: shown }));
  if (view !== 'all' && hidden > 0) {
    parts.push(
      t(everything.capped ? 'incidents.hidden_notice_capped' : 'incidents.hidden_notice', {
        count: hidden,
      }),
    );
  }
  // One small line under the toolbar, closable for the session (Haider, 2026-11-10).
  return (
    <ListNotice
      testId="inc-view-notice"
      dismissKey={`incidents.view.${view}`}
      action={
        view !== 'all' && hidden > 0 ? (
          <Button
            type="link"
            size="small"
            style={{ padding: 0, height: 'auto' }}
            onClick={onShowAll}
            data-testid="inc-show-all"
          >
            {t('incidents.show_all')}
          </Button>
        ) : undefined
      }
    >
      <span data-hidden={hidden}>{parts.join(' ')}</span>
    </ListNotice>
  );
}

function RestoreButton({ row }: { row: IncidentListItem }) {
  const t = useLabel();
  const listFormat = useListFormat();
  const { message } = App.useApp();
  const restore = useRestoreIncident();
  // Changed by someone after the list showed it (409): the shared dialog (QA WP-029 BUG-05).
  const conflict = useConflictRetry();
  const fieldName = useIncidentFieldName();
  const run = (version: number) => {
    restore.mutate(
      { id: row.id, version },
      {
        onSuccess: (saved) => {
          // The clock kept running in the trash (Haider, 2026-11-10): say where it stands.
          const standing = restoredStanding(t, saved, Date.now());
          if (standing.length === 0) {
            void message.success(t('incidents.restored'));
          } else {
            void message.warning(
              t('incidents.restored_sla_warning', { states: listFormat(standing, 'unit') }),
            );
          }
        },
        onError: (error) => {
          if (!conflict.take(error, run)) reportError(error);
        },
      },
    );
  };
  return (
    <>
      <WriteButton
        size="small"
        loading={restore.isPending}
        data-testid={`inc-restore-${row.display_id}`}
        onClick={() => {
          run(row.version);
        }}
      >
        {t('incidents.restore')}
      </WriteButton>
      <ConflictDialog {...conflict.dialog} fieldLabel={fieldName} />
    </>
  );
}
