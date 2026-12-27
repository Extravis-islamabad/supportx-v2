import { InfoCircleOutlined, StarFilled, StarOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Card,
  Empty,
  Flex,
  Form,
  Input,
  Modal,
  Result,
  Segmented,
  Select,
  Space,
  Statistic,
  Table,
  Tooltip,
  Typography,
} from 'antd';
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router';

import {
  ApiError,
  isApiError,
  useCreateReport,
  useDeleteReport,
  useIncidentCatalogue,
  useReportEntity,
  useReportLibrary,
  useReportRun,
  useSavedReport,
  useStarReport,
  useUpdateReport,
  type ChartType,
  type DateBucket,
  type ReportCell,
  type ReportDefinition,
  type ReportField,
  type ReportResult,
  type ReportRow,
  type SavedReport,
} from '@supportx/api-client';
import { Chart, kitOption } from '@supportx/charts';
import {
  FilterBuilder,
  fromDsl,
  rowProblems,
  toDsl,
  type FilterFieldOption,
  type FilterModel,
  type FilterValueType,
} from '@supportx/forms';
import {
  useIsolate,
  useJoinParts,
  useLabels,
  useListFormat,
  type ListKind,
} from '@supportx/labels';
import {
  ConflictDialog,
  FilterBar,
  FiltersDrawer,
  PageHeader,
  SPACE,
  TYPE,
  reportError,
  FormProblem,
  describeError,
  lengthLimit,
  NoAccess,
  useAccess,
  useConflict,
  useConflictRetry,
  useFormProblem,
  useDateTime,
  WriteButton,
  usePageCrumbs,
} from '@supportx/ui';

import { useDebounced } from '../../useDebounced';

import { ColumnChooser, RecordsView } from './RecordsView';
import { DrillDrawer, type Drill } from './DrillDrawer';
import { ExportButton, MyExportsButton } from './exports';
import { useLiveReportRefresh } from './liveRefresh';
import { useLeaveGuard } from '../admin/useLeaveGuard';
import { AddToDashboardButton } from './addToDashboard';
import { EmailButton, ScheduleButton } from './schedules';
import { MatrixTable } from './matrix';
import { DataTableToggle } from './dataTable';
import { gaugeSeries } from './gauge';
import { sameDefinition } from './sameDefinition';
import { byPriority, byStatus, priorityColour, statusColour } from './priorityOrder';
import { type ShownRow, withSubtotals } from './withSubtotals';
import {
  drillable,
  percentOf,
  reportFieldOffered,
  useReportWords,
  type ReportWords,
} from './names';

const CHARTS: ChartType[] = [
  'bar',
  'stacked_bar',
  'line',
  'area',
  'doughnut',
  'gauge',
  'kpi',
  'table',
  'matrix',
];
/** The words saying why a report cannot be saved now, named by the save buttons. */
const SAVE_BLOCKED_ID = 'report-save-blocked';

/**
 * Rows that drill by their cell, never by a list filter: an hour or a weekday (S4b), a related
 * record's field (ADR-056). The server says so, so the screens never keep their own list.
 */
const cyclic = (result: ReportResult) => result.drill_by_cell;

/** A table or a matrix: drawn as a table, so there is no chart/table switch. */
const tabular = (chart: ChartType) => chart === 'table' || chart === 'matrix';
const BUCKETS: DateBucket[] = [
  'day',
  'week',
  'month',
  'quarter',
  'year',
  'age',
  'hour_of_day',
  'day_of_week',
];
/** Empty periods are filled as zero up to this many (backend analytics/service/fill.py). */
const FILLED_PERIODS_MAX = 400;
const RUN_DELAY_MS = 400;

interface Base {
  ref: string;
  name: string;
  description: string;
  definition: ReportDefinition;
  builtin: string | null;
  saved: { id: string; version: number; canEdit: boolean } | null;
}

function savedBase(report: SavedReport): Base {
  return {
    ref: report.id,
    name: report.name,
    description: report.description ?? '',
    definition: report.definition,
    builtin: null,
    saved: { id: report.id, version: report.version, canEdit: report.can_edit },
  };
}

// A saved report's definition by the names this screen gives its parts (QA WP-029 BUG-05).
const DEFINITION_PARTS: Record<string, string> = {
  chart: 'reports.chart',
  filter: 'reports.filters',
  group_by: 'reports.group_by',
  measures: 'reports.measures',
};

/** /reports/builtin/:code and /reports/:id: the report viewer (REQ-RPT-050). */
export function ReportPage() {
  const t = useLabels();
  const { code, id } = useParams();
  const { can } = useAccess();
  const allowed = can('reports.view');
  const library = useReportLibrary(allowed && code !== undefined);
  const saved = useSavedReport(allowed ? id : undefined);

  const base = useMemo<Base | null>(() => {
    if (code !== undefined) {
      const builtin = library.data?.builtin.find((r) => r.code === code);
      return builtin
        ? {
            ref: `builtin:${builtin.code}`,
            name: t(`report.${builtin.code}`),
            description: t(`report.${builtin.code}.description`),
            definition: builtin.definition,
            builtin: builtin.code,
            saved: null,
          }
        : null;
    }
    const report = saved.data;
    return report ? savedBase(report) : null;
  }, [code, library.data, saved.data, t]);
  usePageCrumbs(
    base === null ? null : [{ label: t('nav.reports'), path: '/reports' }, { label: base.name }],
  );

  if (!allowed) return <NoAccess titleKey="nav.reports" />;
  const loading = code !== undefined ? library.isPending : saved.isPending;
  if (base === null) {
    // A report the person could see that was deleted is named as such (DSH-010).
    const gone = isApiError(saved.error) && saved.error.code === 'report_deleted';
    return loading ? null : (
      <Result status="404" title={t(gone ? 'errors.report_deleted' : 'errors.report_not_found')} />
    );
  }
  // Keyed by report: another report starts from its definition; a newer save of this one is
  // taken by the view itself (kept edits meet it in the conflict dialog, QA WP-029 BUG-05).
  return <ReportView key={base.ref} latest={base} />;
}

function fieldType(type: string): FilterValueType {
  return (
    (['string', 'enum', 'uuid', 'datetime', 'integer', 'boolean', 'decimal', 'date'] as const).find(
      (known) => known === type,
    ) ?? 'string'
  );
}

function ReportView({ latest }: { latest: Base }) {
  const t = useLabels();
  const isolate = useIsolate();
  // The report as this view opened it: its definition is what "changed" compares with.
  const [base, setBase] = useState(latest);
  const navigate = useNavigate();
  const { can } = useAccess();
  const dates = useDateTime();
  const entity = useReportEntity(base.definition.entity);
  const [draft, setDraft] = useState<ReportDefinition>(base.definition);
  const parsed = fromDsl(base.definition.filter);
  const [model, setModel] = useState<FilterModel>(parsed ?? { join: 'and', rows: [] });
  const complexFilter = parsed === null;
  const problems = rowProblems(model);
  const [view, setView] = useState<'chart' | 'table'>(
    tabular(base.definition.chart) ? 'table' : 'chart',
  );
  const [drill, setDrill] = useState<Drill | null>(null);
  const [copying, setCopying] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  // The summary (groups and measures) or the records behind it (REQ-RPT-032).
  const [shape, setShape] = useState<'summary' | 'records'>('summary');
  const [columnsOpen, setColumnsOpen] = useState(false);
  // The columns the records view shows now: the chosen ones, else the server's standard set.
  const [shownColumns, setShownColumns] = useState<string[]>([]);

  const definition = useMemo<ReportDefinition>(
    () => ({
      ...draft,
      filter: complexFilter ? base.definition.filter : (toDsl(model) as ReportDefinition['filter']),
    }),
    [draft, model, complexFilter, base.definition.filter],
  );
  // Their newer save (or this view's own) becomes the report on screen; edits are dropped.
  const load = (next: Base) => {
    setBase(next);
    setDraft(next.definition);
    setModel(fromDsl(next.definition.filter) ?? { join: 'and', rows: [] });
    setView(tabular(next.definition.chart) ? 'table' : 'chart');
  };
  const edited = !sameDefinition(definition, base.definition);
  // REQ-RPT-040 AC2: leaving a report with unsaved changes asks first. The page's own moves
  // (to the copy just saved, back to the list after deleting) go without asking.
  const ownMove = useRef(false);
  useLeaveGuard(edited, () => ownMove.current);
  const goOwn = (to: string) => {
    ownMove.current = true;
    void navigate(to);
  };
  // The same page may show the next report: guard its own edits again.
  const { pathname } = useLocation();
  useEffect(() => {
    ownMove.current = false;
  }, [pathname]);
  // A newer save made elsewhere is taken while nothing is edited here; with edits, saving
  // meets it in the conflict dialog.
  if (latest.saved?.version !== base.saved?.version && !edited) load(latest);
  // Back to the report as it was opened: its grouping, filter, measures and chart (BUG-08).
  const reset = () => {
    load(base);
  };
  const toRun = useDebounced(definition, RUN_DELAY_MS);
  const run = useReportRun(toRun, problems.size === 0);
  const result = run.data;
  const words = useReportWords(result, base.definition.entity);
  // A run the server refused (time limit, queue full) is a notice here; a failure (an outage, a
  // server error) is the app's error toast with its reference, once (D-105).
  const refused = run.error instanceof ApiError && run.error.isRefusal;
  // Why this definition cannot be saved, in words, or undefined when it can (REQ-RPT-039 AC3,
  // reports S5): the right, a filter left half done, or the server's own reason for refusing
  // the definition (a matrix with one grouping, a field the viewer may not see ...). A busy
  // queue or a slow run says nothing about the definition and never blocks saving.
  const invalid =
    run.error instanceof ApiError && run.error.code === 'invalid_report'
      ? run.error.fieldErrors[0]
      : undefined;
  const saveBlock = !can('reports.create')
    ? t('reports.cannot_save_permission')
    : problems.size > 0
      ? t('reports.cannot_save_filter')
      : run.error instanceof ApiError && run.error.code === 'invalid_report'
        ? t('reports.cannot_save_refused', {
            reason:
              invalid === undefined
                ? t(run.error.messageKey, run.error.params)
                : t(invalid.message_key, invalid.params ?? {}),
          })
        : undefined;
  useEffect(() => {
    if (run.error && !refused) reportError(run.error);
  }, [run.error, refused]);

  // Live (rule c): the numbers follow the list they count (REQ-RPT-008 AC2).
  useLiveReportRefresh(result?.list_path ?? null);

  const fields = entity.data?.fields ?? [];
  const offered = fields.filter((f) => reportFieldOffered(base.definition.entity, f.name));
  const filterFields: FilterFieldOption[] = offered
    .filter((f) => !(f.dimension?.reference === 'user'))
    .map((f) => ({
      name: f.name,
      type: fieldType(f.type),
      label: words.field(f.name),
      choices: words.choices(f),
    }));
  const groupable = offered.filter((f) => f.dimension !== null && !f.multiple);
  const isDate = (name: string | undefined) =>
    fields.find((f) => f.name === name)?.dimension?.kind === 'datetime';
  const group = draft.group_by?.[0];
  const second = draft.group_by?.[1];

  const setGroup = (index: 0 | 1, field: string | undefined) => {
    const groups = [...(draft.group_by ?? [])];
    if (field === undefined) groups.splice(index, 1);
    else if (!isDate(field)) groups[index] = { field, bucket: null };
    else if (index === 1 && field === groups[0]?.field) {
      // The same time twice is the busy-hours heatmap (S4b): its other repeating bucket.
      const first = groups[0].bucket;
      groups[index] = { field, bucket: first === 'hour_of_day' ? 'day_of_week' : 'hour_of_day' };
    } else groups[index] = { field, bucket: 'day' };
    setDraft({ ...draft, group_by: groups.slice(0, index === 0 && field === undefined ? 0 : 2) });
  };

  const joinParts = useJoinParts();
  const rowTitle = (row: ReportRow) =>
    joinParts((result?.groups ?? []).map((g, i) => words.key(g, row.keys[i])));

  return (
    <div data-testid="report-page">
      <Header
        base={base}
        definition={definition}
        result={result}
        actions={
          <>
            <ExportButton title={base.name} definition={definition} canRun={problems.size === 0} />
            <ScheduleButton
              reportRef={base.ref}
              title={base.name}
              changed={JSON.stringify(definition) !== JSON.stringify(base.definition)}
            />
            <EmailButton
              reportRef={base.ref}
              title={base.name}
              changed={JSON.stringify(definition) !== JSON.stringify(base.definition)}
            />
            <AddToDashboardButton
              reportRef={base.ref}
              title={base.name}
              changed={JSON.stringify(definition) !== JSON.stringify(base.definition)}
            />
            <MyExportsButton />
            <Actions
              copying={copying}
              onCopying={setCopying}
              base={base}
              latest={latest}
              onLoad={load}
              definition={definition}
              saveBlock={saveBlock}
              onSaved={(id) => {
                goOwn(`/reports/${id}`);
              }}
              onDeleted={() => {
                goOwn('/reports');
              }}
            />
          </>
        }
      />
      {base.builtin !== null && edited && (
        // A changed built-in report says so: it is no longer the shipped one (QA WP-035 BUG-08).
        <Alert
          type="info"
          showIcon
          data-testid="report-modified"
          message={t('reports.changed_from', { name: isolate(base.name) })}
          description={t('reports.changed_from_hint')}
          action={
            <Space wrap>
              <Button onClick={reset} data-testid="report-reset">
                {t('reports.reset')}
              </Button>
              {/* The header holds the page's one primary Save (QA10-P4-26): this one is secondary. */}
              <WriteButton
                disabled={saveBlock !== undefined}
                aria-describedby={saveBlock === undefined ? undefined : SAVE_BLOCKED_ID}
                onClick={() => {
                  setCopying(true);
                }}
              >
                {t('reports.save_copy')}
              </WriteButton>
            </Space>
          }
        />
      )}
      {/* What to show on the bar, the filter in the drawer (D-124): the result stays in view. */}
      <FilterBar
        testId="report-bar"
        quick={
          <>
            <Segmented
              aria-label={t('reports.show')}
              value={shape}
              onChange={(value) => {
                setShape(value as 'summary' | 'records');
              }}
              options={[
                { value: 'summary', label: t('reports.show_summary') },
                { value: 'records', label: t('reports.show_records') },
              ]}
              data-testid="report-shape"
            />
            {shape === 'records' && (
              <Button
                onClick={() => {
                  setColumnsOpen(true);
                }}
                data-testid="report-columns-open"
              >
                {t('reports.columns')}
              </Button>
            )}
            <Select
              aria-label={t('reports.group_by')}
              prefix={`${t('reports.group_by')}:`}
              allowClear
              placeholder={t('reports.no_grouping')}
              value={group?.field}
              onChange={(value?: string) => {
                setGroup(0, value);
              }}
              options={groupable.map((f) => ({ value: f.name, label: words.field(f.name) }))}
              // VMQA-76: a grouping not among the options (a saved report's, or still loading)
              // reads as its name, never as its code.
              labelRender={({ value }) => words.field(String(value))}
              style={{ minWidth: 220 }}
              data-testid="report-group"
            />
            {group && isDate(group.field) && (
              <Select
                aria-label={t('reports.bucket')}
                value={group.bucket ?? 'day'}
                onChange={(bucket: DateBucket) => {
                  setDraft({
                    ...draft,
                    group_by: [{ field: group.field, bucket }, ...(draft.group_by ?? []).slice(1)],
                  });
                }}
                options={BUCKETS.map((b) => ({ value: b, label: t(`report_bucket.${b}`) }))}
                data-testid="report-bucket"
              />
            )}
            {group && (
              <Select
                aria-label={t('reports.then_by')}
                prefix={`${t('reports.then_by')}:`}
                allowClear
                placeholder={t('reports.no_grouping')}
                value={second?.field}
                onChange={(value?: string) => {
                  setGroup(1, value);
                }}
                labelRender={({ value }) => words.field(String(value))}
                options={groupable
                  // A date may come twice, with two buckets (a weekday by hour, S4b).
                  .filter((f) => f.name !== group.field || isDate(f.name))
                  .map((f) => ({ value: f.name, label: words.field(f.name) }))}
                style={{ minWidth: 200 }}
                data-testid="report-group-2"
              />
            )}
            {group && second && isDate(second.field) && (
              <Select
                aria-label={t('reports.bucket')}
                value={second.bucket ?? 'day'}
                onChange={(bucket: DateBucket) => {
                  setDraft({ ...draft, group_by: [group, { field: second.field, bucket }] });
                }}
                options={BUCKETS.filter(
                  (b) => second.field !== group.field || b !== (group.bucket ?? 'day'),
                ).map((b) => ({ value: b, label: t(`report_bucket.${b}`) }))}
                data-testid="report-bucket-2"
              />
            )}
            <Select
              mode="multiple"
              aria-label={t('reports.measures')}
              maxCount={4}
              value={draft.measures ?? ['count']}
              onChange={(measures: string[]) => {
                setDraft({ ...draft, measures: measures.length > 0 ? measures : ['count'] });
              }}
              options={(entity.data?.measures ?? []).map((m) => ({
                value: m.code,
                label: words.measure(base.definition.entity, m.code).name,
              }))}
              style={{ minWidth: 260 }}
              data-testid="report-measures"
            />
            <Select
              aria-label={t('reports.chart')}
              prefix={`${t('reports.chart')}:`}
              value={draft.chart}
              onChange={(chart: ChartType) => {
                setDraft({ ...draft, chart });
                setView(tabular(chart) ? 'table' : 'chart');
              }}
              options={CHARTS.map((c) => ({ value: c, label: t(`report_chart.${c}`) }))}
              data-testid="report-chart-type"
            />
            {!tabular(draft.chart) && draft.chart !== 'kpi' && (
              <Segmented
                aria-label={t('reports.view')}
                value={view}
                onChange={(value) => {
                  setView(value as 'chart' | 'table');
                }}
                options={[
                  { value: 'chart', label: t('reports.view_chart') },
                  { value: 'table', label: t('reports.view_table') },
                ]}
                data-testid="report-view"
              />
            )}
          </>
        }
        filtersCount={complexFilter ? 0 : model.rows.length}
        onOpenFilters={() => {
          setFiltersOpen(true);
        }}
      />
      <FiltersDrawer
        open={filtersOpen}
        onClose={() => {
          setFiltersOpen(false);
        }}
        testId="report-filters"
      >
        {complexFilter ? (
          <Alert type="info" showIcon message={t('reports.filter_read_only')} />
        ) : (
          <FilterBuilder
            fields={filterFields}
            value={model}
            onChange={setModel}
            testId="report-filter"
          />
        )}
      </FiltersDrawer>
      {problems.size > 0 && (
        <Alert
          type="error"
          showIcon
          role="alert"
          data-testid="report-cannot-run"
          message={t('reports.fix_filter_to_run')}
          action={
            <Button
              size="small"
              onClick={() => {
                setFiltersOpen(true);
              }}
            >
              {t('layout.filters')}
            </Button>
          }
          style={{ marginBottom: SPACE.xs }}
        />
      )}
      {refused && run.error && (
        <Alert
          type="warning"
          showIcon
          message={describeError(run.error, t).title}
          description={describeError(run.error, t).detail}
          data-testid="report-error"
        />
      )}
      <ColumnChooser
        open={columnsOpen}
        onClose={() => {
          setColumnsOpen(false);
        }}
        fields={offered}
        chosen={draft.columns ?? shownColumns}
        words={words}
        onChange={(columns) => {
          setDraft({ ...draft, columns });
        }}
      />
      {shape === 'records' && problems.size === 0 && (
        <Card size="small" style={{ marginTop: SPACE.xs }}>
          <RecordsView
            key={JSON.stringify(toRun)}
            definition={toRun}
            fields={fields}
            onColumns={setShownColumns}
          />
        </Card>
      )}
      {shape === 'summary' && result && (
        <Card
          size="small"
          title={
            <Space wrap>
              <span>{t('reports.as_of', { time: isolate(dates.format(result.as_of)) })}</span>
              <Typography.Text type="secondary">
                {t('reports.times_in', { zone: isolate(result.time_zone) })}
              </Typography.Text>
            </Space>
          }
          loading={run.isPending}
          style={{ marginTop: SPACE.xs }}
          data-testid="report-result"
        >
          {result.periods_capped && (
            <Alert
              type="info"
              showIcon
              message={t('reports.periods_capped', {
                periods: isolate(String(FILLED_PERIODS_MAX)),
              })}
              style={{ marginBottom: SPACE.xs }}
              data-testid="report-periods-capped"
            />
          )}
          {/* D-253: never a silent zero: assets with no price are counted out loud. */}
          {result.unpriced != null && result.unpriced > 0 && (
            <Alert
              type="warning"
              showIcon
              message={t('reports.unpriced', { count: result.unpriced })}
              style={{ marginBottom: SPACE.xs }}
              data-testid="report-unpriced"
            />
          )}
          {(result.withheld_groups > 0 || result.totals_withheld) && (
            <Alert
              type="info"
              showIcon
              message={t('reports.small_groups_withheld', {
                minimum: isolate(String(result.minimum_group ?? '')),
              })}
              style={{ marginBottom: SPACE.xs }}
              data-testid="report-withheld"
            />
          )}
          <Results
            result={result}
            definition={toRun}
            words={words}
            view={view}
            onDrill={
              !drillable(result.list_path)
                ? undefined
                : (row, title) => {
                    const count = typeof row.values[0] === 'number' ? row.values[0] : null;
                    if (cyclic(result)) {
                      // S4b: the cell's own records; a total spans cells and opens nothing.
                      if (row.keys.length !== result.groups.length) return;
                      setDrill({
                        title: title ?? rowTitle(row),
                        filter: null,
                        count,
                        listPath: result.list_path,
                        cell: { definition: toRun, keys: row.keys as ReportCell, fields },
                      });
                      return;
                    }
                    setDrill({
                      title: title ?? rowTitle(row),
                      filter: row.drill,
                      count,
                      listPath: result.list_path,
                    });
                  }
            }
            onDrillAll={
              !drillable(result.list_path)
                ? undefined
                : () => {
                    setDrill({
                      title: t('reports.all_records'),
                      filter: result.drill_all,
                      count: null,
                      listPath: result.list_path,
                    });
                  }
            }
          />
          <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
            {t('reports.scope_note')}
          </Typography.Paragraph>
        </Card>
      )}
      <DrillDrawer
        drill={drill}
        onClose={() => {
          setDrill(null);
        }}
      />
    </div>
  );
}

function Header({
  base,
  definition,
  result,
  actions,
}: {
  base: Base;
  definition: ReportDefinition;
  result: ReportResult | undefined;
  actions: ReactNode;
}) {
  const t = useLabels();
  const isolate = useIsolate();
  const navigate = useNavigate();
  const words = useReportWords(result, base.definition.entity);
  const star = useStarReport();
  const library = useReportLibrary();
  const starred = library.data?.favourites.includes(base.ref) ?? false;
  const entity = useReportEntity(definition.entity);
  const list = useListFormat();
  const joinParts = useJoinParts();
  // In words once the entity's fields are known: before, a group or person filter was read as a
  // code and looked up as a label (`group_id.<id>`), a raw key for a moment (rule d).
  const summary =
    entity.data === undefined
      ? ''
      : filterInWords(definition.filter, words, entity.data.fields, t, list, joinParts);
  return (
    <>
      <PageHeader
        title={
          <Space size={SPACE.xxs} align="center">
            <span data-testid="report-title">{base.name}</span>
            <Button
              type="text"
              size="small"
              aria-label={t(starred ? 'reports.unstar' : 'reports.star')}
              aria-pressed={starred}
              icon={starred ? <StarFilled /> : <StarOutlined />}
              onClick={() => {
                star.mutate({ ref: base.ref, starred: !starred });
              }}
              data-testid="report-star"
            />
          </Space>
        }
        back={{
          label: t('reports.title'),
          onClick: () => void navigate('/reports'),
        }}
        description={base.description || undefined}
        extra={actions}
      />
      {/* One meta line: what the numbers count, and their total (REQ-RPT-050). */}
      <Flex
        wrap
        gap={SPACE.md}
        style={{ marginBottom: SPACE.sm, fontSize: TYPE.data }}
        data-testid="report-meta"
      >
        <Typography.Text style={{ fontSize: TYPE.data }}>
          <Typography.Text type="secondary" style={{ fontSize: TYPE.data }}>
            {t('reports.applied_filters')}:{' '}
          </Typography.Text>
          <span data-testid="report-filter-words">{summary}</span>
        </Typography.Text>
        {result && (
          <Typography.Text style={{ fontSize: TYPE.data }}>
            <Typography.Text type="secondary" style={{ fontSize: TYPE.data }}>
              {t('reports.total')}:{' '}
            </Typography.Text>
            <span data-testid="report-total">
              {joinParts(
                result.measures.map((m, i) =>
                  t('reports.measure_value', {
                    name: isolate(words.measure(result.entity, m.code).name),
                    value: isolate(words.value(m, result.totals[i])),
                  }),
                ),
              )}
            </span>
          </Typography.Text>
        )}
      </Flex>
    </>
  );
}

/** The applied filter in words (REQ-RPT-050 AC1): "Priority is one of P1, P2 · Created in the last 30 days". */
function filterInWords(
  filter: unknown,
  words: ReportWords,
  fields: ReportField[],
  t: (key: string, p?: Record<string, string | number>) => string,
  list: (items: readonly string[], kind?: ListKind) => string,
  joinParts: (parts: readonly string[]) => string,
): string {
  const model = fromDsl(filter);
  if (model === null) return t('reports.filter_custom');
  if (model.rows.length === 0) return t('reports.filter_none');
  const parts = model.rows.map((row) => {
    const field = words.field(row.field);
    const op = t(`filter_op.${row.op}`);
    const value = row.value;
    if (row.op === 'last_n_days' || row.op === 'next_n_days') {
      return t('reports.filter_days', { field, days: Number(value) });
    }
    if (value === null) return `${field} ${op}`;
    // Every value by its name: codes by their label, groups, sites and people by name, never an
    // id (rule d); lists joined the UI language's way (QA WP-035 BUG-05).
    const group = fields.find((f) => f.name === row.field)?.dimension ?? {
      field: row.field,
      kind: 'code',
      label_prefix: row.field,
      reference: null,
      bucket: null,
    };
    const name = (v: unknown) =>
      typeof v === 'string' && row.op !== 'between' ? words.key(group, v) : String(v);
    const values = (Array.isArray(value) ? value : [value]).filter((v) => v !== null).map(name);
    const named =
      row.op === 'between'
        ? list(values, 'unit')
        : list(values, row.op === 'in' ? 'disjunction' : 'unit');
    return `${field} ${op} ${named}`;
  });
  return model.join === 'and' ? joinParts(parts) : list(parts, 'disjunction');
}

export function Results({
  result,
  definition,
  words,
  view,
  onDrill,
  onDrillAll,
  chartHeight,
  compact = false,
}: {
  result: ReportResult;
  definition: ReportDefinition;
  words: ReportWords;
  /** Both (a dashboard viewer's choice, DSH-015): the chart with its table open below. */
  view: 'chart' | 'table' | 'both';
  /** Absent when the source has no list to open (survey results): nothing is clickable. A
   * matrix names what it opens itself (a column total is no first-grouping value). */
  onDrill?: (row: ReportRow, title?: string) => void;
  onDrillAll?: () => void;
  /** Dashboard widgets draw smaller charts than the report viewer. */
  chartHeight?: number;
  /** A narrow widget: names in the legend, not on the chart (QA WP-036 C1). */
  compact?: boolean;
}) {
  const t = useLabels();
  const joinParts = useJoinParts();
  const catalogue = useIncidentCatalogue();
  const chart = definition.chart;
  const measures = result.measures;
  const first = result.groups[0];
  if (chart === 'kpi' || first === undefined) {
    return (
      <Flex wrap gap={24}>
        {measures.map((m, i) => (
          <Statistic
            key={m.code}
            title={
              <Space size={4}>
                {words.measure(result.entity, m.code).name}
                <Tooltip title={words.measure(result.entity, m.code).help}>
                  <InfoCircleOutlined aria-label={words.measure(result.entity, m.code).help} />
                </Tooltip>
              </Space>
            }
            valueRender={() =>
              onDrillAll === undefined ? (
                <span data-testid={`report-kpi-${m.code}`}>{words.value(m, result.totals[i])}</span>
              ) : (
                <Typography.Link onClick={onDrillAll} data-testid={`report-kpi-${m.code}`}>
                  {words.value(m, result.totals[i])}
                </Typography.Link>
              )
            }
          />
        ))}
      </Flex>
    );
  }
  if (chart === 'matrix') {
    return (
      <MatrixTable
        result={result}
        definition={definition}
        words={words}
        onDrill={onDrill}
        onDrillAll={onDrillAll}
      />
    );
  }
  const categoryOf = (row: ReportRow) => words.key(first, row.keys[0]);
  const shownRows = withSubtotals(result.rows, result.subtotals ?? []);
  const others = result.others ?? null;
  const table = (
    <Table<ShownRow>
      size="small"
      rowKey={(row) => JSON.stringify([row.subtotal === true, row.keys])}
      dataSource={shownRows}
      pagination={{ pageSize: 50, hideOnSinglePage: true }}
      onRow={(row) =>
        onDrill === undefined || (cyclic(result) && row.keys.length !== result.groups.length)
          ? {}
          : {
              onClick: () => {
                onDrill(row);
              },
              onKeyDown: (event) => {
                if (event.key === 'Enter') onDrill(row);
              },
              tabIndex: 0,
              style: { cursor: 'pointer' },
            }
      }
      columns={[
        ...result.groups.map((g, gi) => ({
          key: `k${String(gi)}`,
          title: words.field(g.field),
          render: (_: unknown, row: ShownRow) =>
            row.subtotal === true ? (
              gi === 0 ? (
                <Typography.Text strong>{words.key(g, row.keys[0])}</Typography.Text>
              ) : (
                <Typography.Text strong>{t('reports.subtotal')}</Typography.Text>
              )
            ) : (
              // dir="auto": a name (TEXT) reads in its own direction in either layout.
              <bdi dir="auto">{words.key(g, row.keys[gi])}</bdi>
            ),
        })),
        ...measures.map((m, mi) => ({
          key: `m${String(mi)}`,
          title: (
            <Tooltip title={words.measure(result.entity, m.code).help}>
              {words.measure(result.entity, m.code).name}
            </Tooltip>
          ),
          align: 'end' as const,
          render: (_: unknown, row: ShownRow) => {
            const shown =
              definition.percent && m.unit === 'count'
                ? percentOf(row.values[mi], result.totals[mi])
                : words.value(m, row.values[mi]);
            return row.subtotal === true ? (
              <Typography.Text strong>{shown}</Typography.Text>
            ) : (
              shown
            );
          },
        })),
      ]}
      summary={() => (
        <>
          {others !== null && (
            <Table.Summary.Row data-testid="report-others">
              {result.groups.map((g, gi) => (
                <Table.Summary.Cell key={g.field} index={gi}>
                  {gi === 0 ? t('reports.others') : ''}
                </Table.Summary.Cell>
              ))}
              {measures.map((m, mi) => (
                <Table.Summary.Cell key={m.code} index={result.groups.length + mi} align="end">
                  {words.value(m, others[mi] ?? null)}
                </Table.Summary.Cell>
              ))}
            </Table.Summary.Row>
          )}
          <Table.Summary.Row>
            {result.groups.map((g, gi) => (
              <Table.Summary.Cell key={g.field} index={gi}>
                {gi === 0 ? t('reports.total') : ''}
              </Table.Summary.Cell>
            ))}
            {measures.map((m, mi) => (
              <Table.Summary.Cell key={m.code} index={result.groups.length + mi} align="end">
                {words.value(m, result.totals[mi])}
              </Table.Summary.Cell>
            ))}
          </Table.Summary.Row>
        </>
      )}
      data-testid="report-table"
    />
  );
  if (view === 'table' || chart === 'table') return table;

  const second = result.groups[1];
  // Priority reads in priority order and in the colours every list and tag uses, as the axis,
  // the slices or the series (QA 12-13 C-06, lane C's R3-1; REQ-RPT-044 AC2).
  const scales = catalogue.data?.scales ?? [];
  const firstIsPriority = first.field === 'priority';
  const secondIsPriority = second?.field === 'priority';
  // VMQA-55: an incident status reads in the life cycle's order and its status colour, as the
  // status tags show it and as the PDF does (the server reads the same catalogue).
  const statuses = result.entity === 'incident' ? (catalogue.data?.statuses ?? []) : [];
  const firstIsStatus = first.field === 'status' && statuses.length > 0;
  const rows = firstIsPriority
    ? byPriority(result.rows, (r) => r.keys[0], scales)
    : firstIsStatus
      ? byStatus(result.rows, (r) => r.keys[0], statuses)
      : result.rows;
  let categories: string[];
  let series: {
    name: string;
    values: (number | null)[];
    color?: string;
    format?: (value: number) => string;
    secondary?: boolean;
  }[];
  let rowsByCategory: ReportRow[][];
  if (second) {
    // Two groupings: the first along the axis, one series per value of the second.
    const keys = [...new Map(rows.map((r) => [JSON.stringify(r.keys[0]), r.keys[0]])).values()];
    const allSeconds = [
      ...new Map(rows.map((r) => [JSON.stringify(r.keys[1]), r.keys[1]])).values(),
    ];
    const seconds = secondIsPriority ? byPriority(allSeconds, (k) => k, scales) : allSeconds;
    categories = keys.map((k) => words.key(first, k));
    rowsByCategory = keys.map((k) =>
      rows.filter((r) => JSON.stringify(r.keys[0]) === JSON.stringify(k)),
    );
    series = seconds.map((s) => ({
      name: words.key(second, s),
      color: secondIsPriority ? priorityColour(s, scales) : undefined,
      values: keys.map((k) => {
        const row = rows.find(
          (r) =>
            JSON.stringify(r.keys[0]) === JSON.stringify(k) &&
            JSON.stringify(r.keys[1]) === JSON.stringify(s),
        );
        return row?.values[0] ?? null;
      }),
    }));
  } else {
    categories = rows.map(categoryOf);
    rowsByCategory = rows.map((r) => [r]);
    // VMQA-56: a measure in another unit than the first (a count beside a percentage) goes on
    // a second axis with its own format, never on the first's 0–100% scale.
    // Two axes at most: a measure in a third unit stays in the table, never drawn on an axis in
    // another unit's format (lane C's #1091 note).
    const firstUnit = measures[0]?.unit ?? 'count';
    const secondUnit = measures.find((m) => m.unit !== firstUnit)?.unit;
    series = measures.flatMap((m, mi) =>
      m.unit === firstUnit || m.unit === secondUnit
        ? [
            {
              name: words.measure(result.entity, m.code).name,
              values: rows.map((r) => r.values[mi] as number | null),
              format: (value: number) => words.value({ unit: m.unit }, value),
              secondary: m.unit !== firstUnit,
            },
          ]
        : [],
    );
  }
  const unit = measures[0]?.unit ?? 'count';
  const option = kitOption({
    type: chart === 'gauge' ? 'gauge' : chart,
    categories,
    series:
      chart === 'gauge'
        ? gaugeSeries(
            result.totals,
            measures[0] ? words.measure(result.entity, measures[0].code).name : '',
          )
        : series,
    categoryColors: second
      ? undefined
      : firstIsPriority
        ? rows.map((r) => priorityColour(r.keys[0], scales))
        : firstIsStatus
          ? rows.map((r) => statusColour(r.keys[0], statuses))
          : undefined,
    format: (value) => words.value({ unit }, value),
    max: unit === 'percent' ? 100 : undefined,
    compact,
  });
  const summary = t('reports.chart_summary', {
    count: result.rows.length,
    field: words.field(first.field),
  });
  // What each point says by keyboard (REQ-DSH-047): its name, then each series' value, listed
  // in the language's own way (never a hand join).
  const said = (value: number | null, format?: (value: number) => string) =>
    value === null
      ? t('reports.no_value')
      : (format ?? ((v: number) => words.value({ unit }, v)))(value);
  const points =
    chart === 'gauge'
      ? undefined
      : categories.map((name, i) =>
          series.length === 1
            ? `${name}: ${said(series[0]?.values[i] ?? null)}`
            : `${name}: ${joinParts(series.map((s) => `${s.name} ${said(s.values[i] ?? null, s.format)}`))}`,
        );
  // Every point without a value (a rate with nothing to measure yet): no chart at all, rather
  // than an empty one on a made-up 0–1 axis (QA 12-14 R4-20). The table still lists the groups.
  const blank =
    chart !== 'gauge' &&
    series.length > 0 &&
    series.every((s) => s.values.every((value) => value === null));
  if (blank) {
    return (
      <Space direction="vertical" style={{ width: '100%' }}>
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={t('reports.chart_no_values')}
          data-testid="report-chart-empty"
        />
        {view === 'both' ? table : <DataTableToggle>{table}</DataTableToggle>}
      </Space>
    );
  }
  return (
    <Space direction="vertical" style={{ width: '100%' }}>
      <Chart
        option={option}
        ariaLabel={summary}
        points={points}
        roleDescription={t('reports.chart_role')}
        height={chartHeight}
        onSelect={(index) => {
          const rows = rowsByCategory[index];
          if (onDrill !== undefined && rows?.length === 1 && rows[0]) onDrill(rows[0]);
        }}
      />
      {view === 'both' ? table : <DataTableToggle>{table}</DataTableToggle>}
    </Space>
  );
}

function Actions({
  copying,
  onCopying,
  base,
  latest,
  onLoad,
  definition,
  saveBlock,
  onSaved,
  onDeleted,
}: {
  /** The "save as my report" dialog is open (also opened from the "changed" notice). */
  copying: boolean;
  onCopying: (open: boolean) => void;
  /** The report as the view opened it (its version goes with the save). */
  base: Base;
  /** The same report as it is now (live), for the conflict dialog. */
  latest: Base;
  /** Show a saved version (theirs, or this save's), edits dropped. */
  onLoad: (next: Base) => void;
  definition: ReportDefinition;
  /** Why saving is not possible now, in words (shown, and named by the buttons); undefined: it is. */
  saveBlock: string | undefined;
  onSaved: (id: string) => void;
  onDeleted: () => void;
}) {
  const t = useLabels();
  const isolate = useIsolate();
  const library = useReportLibrary();
  const create = useCreateReport();
  const update = useUpdateReport(base.saved?.id ?? '');
  const remove = useDeleteReport(base.saved?.id ?? '');
  const [name, setName] = useState(t('reports.copy_of', { name: base.name }));
  const [folder, setFolder] = useState<string>('mine');
  const [key] = useState(() => crypto.randomUUID());
  const changed = !sameDefinition(definition, base.definition);
  // A save someone else beat (409): who, when and what, in the shared dialog (BUG-05).
  const conflict = useConflict();
  const removeConflict = useConflictRetry();
  // Refusals at the page or dialog that saved; failures as the app's toast (D-105).
  const problem = useFormProblem();
  const copyProblem = useFormProblem();
  const removeIt = (version: number): Promise<void> =>
    remove
      .mutateAsync(version)
      .then(onDeleted)
      .catch((error: unknown) => {
        if (!removeConflict.take(error, (at) => void removeIt(at))) problem.show(error);
      });
  const saveChanges = (version: number) => {
    update.mutate(
      { changes: { definition }, version },
      {
        onSuccess: (report) => {
          onLoad(savedBase(report));
        },
        onError: (error) => {
          if (!conflict.take(error)) problem.show(error);
        },
      },
    );
  };
  const canSave = saveBlock === undefined;
  const describedBy = canSave ? undefined : SAVE_BLOCKED_ID;

  return (
    <>
      <WriteButton
        type={base.saved?.canEdit ? 'default' : 'primary'}
        disabled={!canSave}
        aria-describedby={describedBy}
        onClick={() => {
          onCopying(true);
        }}
        data-testid="report-save-copy"
      >
        {t('reports.save_copy')}
      </WriteButton>
      {base.saved?.canEdit && (
        <>
          <WriteButton
            type="primary"
            disabled={!canSave || !changed}
            aria-describedby={describedBy}
            loading={update.isPending}
            onClick={() => {
              saveChanges(base.saved?.version ?? 0);
            }}
            data-testid="report-save"
          >
            {t('reports.save_changes')}
          </WriteButton>
          <WriteButton
            danger
            onClick={() =>
              Modal.confirm({
                title: t('reports.delete_confirm', { name: isolate(base.name) }),
                okText: t('reports.delete'),
                okButtonProps: { danger: true },
                cancelText: t('reports.cancel'),
                onOk: () => removeIt(base.saved?.version ?? 0),
              })
            }
            data-testid="report-delete"
          >
            {t('reports.delete')}
          </WriteButton>
        </>
      )}
      {base.saved !== null && !base.saved.canEdit && (
        <Typography.Text type="secondary">{t('reports.not_editable_hint')}</Typography.Text>
      )}
      {/* Seen, not only a tooltip: a disabled button takes no focus, so a keyboard or screen
          reader user would never reach a tooltip on it (REQ-RPT-039 AC3). */}
      {saveBlock !== undefined && (
        <Typography.Text type="secondary" id={SAVE_BLOCKED_ID} data-testid="report-save-blocked">
          {saveBlock}
        </Typography.Text>
      )}
      {problem.error !== null && (
        <div style={{ flexBasis: '100%' }}>
          <FormProblem problem={problem} />
        </div>
      )}
      <ConflictDialog
        {...removeConflict.dialog}
        fieldLabel={(field) => t(DEFINITION_PARTS[field] ?? 'reports.layout')}
      />
      <ConflictDialog
        open={conflict.open}
        error={conflict.error}
        fieldLabel={(field) => t(DEFINITION_PARTS[field] ?? 'reports.layout')}
        opened={base.definition}
        latest={latest.definition}
        onReload={() => {
          conflict.clear();
          update.reset();
          onLoad(latest);
        }}
        onKeepMine={() => {
          conflict.clear();
          update.reset();
          saveChanges(conflict.latestVersion ?? latest.saved?.version ?? 0);
        }}
      />
      <Modal
        open={copying}
        title={t('reports.save_copy')}
        okText={t('reports.save')}
        cancelText={t('reports.cancel')}
        okButtonProps={{ disabled: name.trim() === '', loading: create.isPending }}
        onCancel={() => {
          onCopying(false);
          copyProblem.clear();
        }}
        onOk={() => {
          copyProblem.clear();
          create.mutate(
            {
              key,
              body: {
                name: name.trim(),
                folder_id: folder === 'mine' ? null : folder,
                definition,
                copied_from: base.builtin,
              },
            },
            {
              onSuccess: (report) => {
                onSaved(report.id);
              },
              onError: (error) => {
                copyProblem.show(error);
              },
            },
          );
        }}
      >
        {/* Each field with its visible label above it (QA10-P4-26), not only an aria-label. */}
        <Form layout="vertical" component="div">
          <Form.Item label={t('reports.name')} htmlFor="report-save-name" required>
            <Input
              id="report-save-name"
              aria-label={t('reports.name')}
              count={lengthLimit(200)}
              value={name}
              onChange={(event) => {
                setName(event.target.value);
              }}
              data-testid="report-save-name"
            />
          </Form.Item>
          <Form.Item label={t('reports.folder')} htmlFor="report-save-folder">
            <Select
              id="report-save-folder"
              aria-label={t('reports.folder')}
              value={folder}
              onChange={setFolder}
              style={{ width: '100%' }}
              options={[
                { value: 'mine', label: t('reports.my_reports_private') },
                ...(library.data?.folders ?? []).map((f) => ({
                  value: f.id,
                  label: t('reports.shared_folder_named', { name: isolate(f.name) }),
                })),
              ]}
              data-testid="report-save-folder"
            />
          </Form.Item>
          {folder !== 'mine' && (
            <Alert type="info" showIcon message={t('reports.shared_save_hint')} />
          )}
          <FormProblem problem={copyProblem} />
        </Form>
      </Modal>
    </>
  );
}
