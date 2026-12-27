import {
  AreaChartOutlined,
  AppstoreOutlined,
  ArrowDownOutlined,
  ArrowUpOutlined,
  BarChartOutlined,
  DashboardOutlined,
  ExpandOutlined,
  LineChartOutlined,
  NumberOutlined,
  PieChartOutlined,
  ReloadOutlined,
  TableOutlined,
} from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';
import {
  Button,
  Card,
  Flex,
  Modal,
  Select,
  Space,
  Spin,
  Tag,
  theme,
  Tooltip,
  Typography,
} from 'antd';
import { useMemo, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router';

import {
  isApiError,
  queryKeys,
  useReportEntity,
  useReportRun,
  type ChartType,
  type DashboardWidget,
  type ReportCell,
  type ReportDefinition,
  type ReportResult,
  type ReportRow,
} from '@supportx/api-client';
import { useIsolate, useJoinParts, useLabels } from '@supportx/labels';
import { TYPE, useDateTime } from '@supportx/ui';

import type { Drill } from '../reports/DrillDrawer';
import { ExportButton } from '../reports/exports';
import { useReportWords, type ReportWords } from '../reports/names';
import { Results } from '../reports/ReportPage';
import { BusyHoursHeatmap } from './BusyHours';
import { isBusyHours } from './heatmapData';
import { useWidgetFreshness } from './freshness';
import { useHeight } from './useHeight';
import { kpiPeriod, previousPeriod, sparkline, trend, visibleTrend } from './kpi';
import { ROW_PX, widgetTitle } from './layout';

const CHART_ICONS: Record<ChartType, typeof BarChartOutlined> = {
  bar: BarChartOutlined,
  stacked_bar: BarChartOutlined,
  line: LineChartOutlined,
  area: AreaChartOutlined,
  doughnut: PieChartOutlined,
  gauge: DashboardOutlined,
  kpi: NumberOutlined,
  table: TableOutlined,
  matrix: AppstoreOutlined, // reports S4a (RPT-033): a grid of cells
};

// Chart types a viewer may switch a widget to (REQ-DSH-015): for that viewer only. "Both" is a
// way of showing, not a chart type: the chart with its table below (DSH-015), never saved.
const SWITCHABLE: ChartType[] = ['bar', 'stacked_bar', 'line', 'area', 'doughnut', 'table'];
const BOTH = 'both';
type Shown = ChartType | typeof BOTH;

export interface WidgetProps {
  widget: DashboardWidget;
  /** The definition to run for this viewer (filters and "me" applied); null: not available. */
  definition: ReportDefinition | null;
  /** The saved report behind it is still being read (a null definition is not an answer yet). */
  loading?: boolean;
  /** The saved report behind it was deleted (DSH-010): said so, not "not available". */
  deleted?: boolean;
  /** Filters of the bar this widget cannot use ("not filtered by site", REQ-DSH-022 AC2). */
  unfiltered: string[];
  /** An open-now widget: the number of this moment, whatever the time filter (D-119). */
  now?: boolean;
  /** Filters of the bar this widget does use ("filtered by site"): it always says which. */
  filtered?: string[];
  onDrill: (drill: Drill) => void;
  /** Edit mode: the controls to move, resize and remove (REQ-DSH-019). */
  toolbar?: ReactNode;
  /** Free-form edit mode: the title is where a widget is grabbed to drag it. */
  dragHandle?: boolean;
}

// What a chart's region holds besides the chart: its padding (2 × 12) and the "Show the numbers"
// disclosure below it (about 40). A line of notes above it is `NOTE_LINE`.
const CHART_CHROME = 64;
const NOTE_LINE = 26;

/** One widget: a KPI tile or a chart, live, in the viewer's scope (REQ-DSH-007..016, 024). */
// A field or figure the viewer's roles withhold (ADR-047 §5): said as such, never blank or zero.
// A per-person figure (REQ-DSH-040) is the same: "not available to you".
const NOT_PERMITTED = new Set([
  'field_not_permitted',
  'measure_not_permitted',
  'people_measures_not_permitted',
]);

// Read by screen readers, never seen.
const HIDDEN = {
  position: 'absolute',
  width: 1,
  height: 1,
  overflow: 'hidden',
  clip: 'rect(0 0 0 0)',
  whiteSpace: 'nowrap',
} as const;

function notPermitted(error: unknown): boolean {
  return isApiError(error) && NOT_PERMITTED.has(error.code);
}

/**
 * Why the server refuses the widget's report, in its own words, or undefined. A saved widget built
 * before a rule (D-210: one grouping and survey or date filters on anonymous survey results) stops
 * with that rule's reason, never a bare "could not load" (lane C, rule 8 told to lane A). "Not
 * available to you" keeps its precedence; filled values are isolated by `t` (Arabic).
 */
function refusedFor(error: unknown, t: ReturnType<typeof useLabels>): string | undefined {
  if (!isApiError(error) || error.code !== 'invalid_report') return undefined;
  const first = error.fieldErrors[0];
  return first === undefined ? undefined : t(first.message_key, first.params ?? {});
}

export function Widget({
  widget,
  definition,
  loading = false,
  deleted = false,
  unfiltered,
  now = false,
  filtered = [],
  onDrill,
  toolbar,
  dragHandle = false,
}: WidgetProps) {
  const t = useLabels();
  const joinParts = useJoinParts();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [type, setType] = useState<Shown | null>(null);
  const [expanded, setExpanded] = useState(false);
  const both = type === BOTH && definition?.chart !== 'matrix'; // a stale choice yields to a matrix
  const shown = useMemo(() => {
    // A matrix is never switched (lane A, #789): a choice made before the report became one goes.
    if (!definition || type === null || definition.chart === 'matrix') return definition;
    // Both: the report's own chart above its table; a table report draws bars above.
    const chart = type === BOTH ? (definition.chart === 'table' ? 'bar' : definition.chart) : type;
    return { ...definition, chart };
  }, [definition, type]);
  const run = useReportRun(shown ?? undefined, shown !== null);
  const result = run.data;
  const dates = useDateTime();
  const isolateTime = useIsolate();
  // REQ-RPT-008 AC1: the time the figures are from, visible (lane A): the time alone today, the
  // date too otherwise; the full date, time and zone on hover. It follows every live refresh.
  // Formatted whole, never split: separators differ by language (lane A and the coordinator).
  const asOf = result?.as_of
    ? {
        short: dates.isToday(result.as_of)
          ? dates.formatTime(result.as_of)
          : dates.format(result.as_of),
        title: `${dates.formatExact(result.as_of)} (${result.time_zone})`,
      }
    : null;
  // A live update is announced politely, never by moving focus (REQ-DSH-047): when the figures
  // change after the first load, not on every refetch that brings the same ones. Worked out while
  // rendering (React's "previous value" pattern), never set from an effect.
  const figures = result === undefined ? null : JSON.stringify([result.totals, result.rows]);
  const [seen, setSeen] = useState<string | null>(null);
  const [updates, setUpdates] = useState(0);
  if (figures !== null && figures !== seen) {
    setSeen(figures);
    if (seen !== null) setUpdates((n) => n + 1);
  }
  // A matrix is its own shape (RPT-033): never switched to a chart, nor a chart to it, and
  // never shown with a table below it (lane A, S4a).
  const matrix = definition?.chart === 'matrix';
  const words = useReportWords(result);
  const title = widgetTitle(widget, t);
  const [regionRef, region] = useHeight();
  // On a dashboard its time is said once for all (R5-UX-1); its own shows only when it is behind.
  const freshness = useWidgetFreshness(widget.id, result?.as_of ?? null, result?.time_zone ?? null);
  // A cell of an hour, a weekday or a related field drills by the cell, as on the report page (S4b): its row has
  // no list filter of its own. The drawer keeps the report's columns, so it needs their fields.
  const fields = useReportEntity(shown?.entity).data?.fields ?? [];
  // An hour, a weekday or a related record's field (ADR-056), as the server says (lane A's #803
  // review: one source for every screen).
  const cyclic = result?.drill_by_cell ?? false;
  const drillRow = (row: ReportRow, rowTitle: string): Drill | null => {
    if (result === undefined || shown === null) return null;
    const count = typeof row.values[0] === 'number' ? row.values[0] : null;
    if (cyclic) {
      // A total spans cells and opens nothing.
      if (row.keys.length !== result.groups.length) return null;
      return {
        title: `${title}: ${rowTitle}`,
        filter: null,
        count,
        listPath: result.list_path,
        cell: { definition: shown, keys: row.keys as ReportCell, fields },
      };
    }
    return { title: `${title}: ${rowTitle}`, filter: row.drill, count, listPath: result.list_path };
  };
  const rowName = (row: ReportRow) =>
    result === undefined
      ? ''
      : joinParts(row.keys.map((k, i) => (result.groups[i] ? words.key(result.groups[i], k) : '')));
  // One time by weekday and by hour: a heatmap, whoever built the report (lane A, DSH-044).
  const heatmap = matrix && result !== undefined && isBusyHours(result);
  // The same words twice in a row are not read again by some screen readers: every other update
  // ends with an invisible mark, so each one is a change (lane C's #726 note).
  const announced =
    updates === 0
      ? ''
      : t('dashboards.widget_updated', { title }) + (updates % 2 === 0 ? '\u200b' : '');
  // No groupings means one number, except a created-vs-resolved report (its own buckets).
  // A line of notes (the time, "Now", filters) above the chart takes its height from the chart.
  const noteRoom =
    (asOf !== null && freshness.showOwn) ||
    (now && (!freshness.onDashboard || unfiltered.length > 0)) ||
    filtered.length > 0 ||
    unfiltered.length > 0
      ? NOTE_LINE
      : 0;
  const kpi =
    shown?.chart === 'kpi' || (shown !== null && shown.group_by?.length === 0 && !shown.flow);
  const ref = widget.report_ref;
  const report = ref?.startsWith('builtin:')
    ? `/reports/builtin/${ref.slice('builtin:'.length)}`
    : ref
      ? `/reports/${ref}`
      : null;

  const body =
    shown === null ? (
      loading ? (
        <Spin aria-label={t('shell.loading')} />
      ) : (
        <Typography.Text type="secondary" data-testid={`widget-missing-${widget.id}`}>
          {t(deleted ? 'dashboards.widget_report_deleted' : 'dashboards.widget_unavailable')}
        </Typography.Text>
      )
    ) : result === undefined ? (
      run.isError ? (
        <Typography.Text type="secondary" data-testid={`widget-error-${widget.id}`}>
          {notPermitted(run.error)
            ? t('dashboards.widget_not_permitted')
            : (refusedFor(run.error, t) ?? t('dashboards.widget_failed'))}
        </Typography.Text>
      ) : (
        <Spin />
      )
    ) : kpi ? (
      <KpiTile
        title={title}
        narrowed={widget.report?.filter != null}
        definition={shown}
        result={result}
        words={words}
        onDrill={() => {
          onDrill({ title, filter: result.drill_all, count: null, listPath: result.list_path });
        }}
      />
    ) : heatmap ? (
      <BusyHoursHeatmap
        result={result}
        words={words}
        height={Math.max(140, widget.place.h * ROW_PX - 130)}
        onCell={(row, cellTitle) => {
          const drill = drillRow(row, cellTitle);
          if (drill !== null) onDrill(drill);
        }}
      />
    ) : (
      <Results
        result={result}
        definition={shown}
        words={words}
        view={both ? 'both' : shown.chart === 'table' ? 'table' : 'chart'}
        // The room the card really has (R5-UX-2: a card stretched to its row's height kept a
        // small chart over ~60 px of nothing); the planned height until it is measured.
        chartHeight={Math.max(
          140,
          region === null ? widget.place.h * ROW_PX - 110 : region - CHART_CHROME - noteRoom,
        )}
        compact={widget.place.w <= 4}
        onDrill={(row, rowTitle) => {
          const drill = drillRow(row, rowTitle ?? rowName(row));
          if (drill !== null) onDrill(drill);
        }}
        onDrillAll={() => {
          onDrill({ title, filter: result.drill_all, count: null, listPath: result.list_path });
        }}
      />
    );

  return (
    <Card
      size="small"
      title={
        <span
          className={dragHandle ? 'dashboard-drag-handle' : undefined}
          style={dragHandle ? { cursor: 'move' } : undefined}
          data-testid={`widget-title-${widget.id}`}
        >
          {title}
        </span>
      }
      style={{ height: '100%', overflow: 'hidden' }}
      styles={{ body: { overflow: 'hidden', height: 'calc(100% - 40px)', padding: 0 } }}
      data-testid={`widget-${widget.id}`}
      extra={
        toolbar ?? (
          <Space size={2}>
            {run.isError && result !== undefined && (
              // A refresh failed: the numbers shown may be old (REQ-DSH-017).
              <Tag color="warning">{t('dashboards.stale')}</Tag>
            )}
            {!kpi && !matrix && shown !== null && (
              <Select
                size="small"
                variant="borderless"
                aria-label={t('dashboards.switch_type')}
                value={both ? BOTH : shown.chart}
                onChange={(next: Shown) => {
                  setType(next);
                }}
                options={[
                  ...SWITCHABLE.map((c) => ({ value: c, label: t(`report_chart.${c}`) })),
                  { value: BOTH, label: t('dashboards.view_both') },
                ]}
                // An icon of the current type, named for readers, so the title keeps its room
                // (QA WP-036 C2); the list still says each type in words.
                labelRender={({ value }) => {
                  if (value === BOTH) {
                    return <AppstoreOutlined role="img" aria-label={t('dashboards.view_both')} />;
                  }
                  const Icon = CHART_ICONS[value as ChartType];
                  return <Icon role="img" aria-label={t(`report_chart.${String(value)}`)} />;
                }}
                popupMatchSelectWidth={false}
                data-testid={`widget-type-${widget.id}`}
              />
            )}
            <Tooltip title={t('dashboards.refresh')}>
              <Button
                size="small"
                type="text"
                icon={<ReloadOutlined />}
                aria-label={t('dashboards.refresh')}
                onClick={() => {
                  void queryClient.invalidateQueries({
                    queryKey: queryKeys.reports.run(shown ?? undefined),
                  });
                }}
              />
            </Tooltip>
            <Tooltip title={t('dashboards.expand')}>
              <Button
                size="small"
                type="text"
                icon={<ExpandOutlined />}
                aria-label={t('dashboards.expand')}
                onClick={() => {
                  setExpanded(true);
                }}
                data-testid={`widget-expand-${widget.id}`}
              />
            </Tooltip>
          </Space>
        )
      }
    >
      {/* The content scrolls in a region named by the widget, so a keyboard can reach and
          scroll it (QA WP-036 BUG-05, axe scrollable-region-focusable). */}
      <div
        ref={regionRef}
        role="region"
        aria-label={title}
        tabIndex={0}
        style={{ height: '100%', overflow: 'auto', padding: 12 }}
      >
        {asOf && freshness.showOwn && (
          <Typography.Text
            type="secondary"
            style={{ fontSize: 12, marginInlineEnd: 8 }}
            title={asOf.title}
            data-testid={`widget-as-of-${widget.id}`}
          >
            {t('reports.as_of', { time: isolateTime(asOf.short) })}
          </Typography.Text>
        )}
        {/* D-253: assets with no price are counted out loud, never a silent zero. */}
        {result?.unpriced != null && result.unpriced > 0 && (
          <Typography.Text
            type="warning"
            style={{ fontSize: 12, marginInlineEnd: 8 }}
            data-testid={`widget-unpriced-${widget.id}`}
          >
            {t('reports.unpriced', { count: result.unpriced })}
          </Typography.Text>
        )}
        {/* "Now" matters beside a filter it ignores (D-119); on a dashboard with none set, every
            open count is of now and the tag only repeated (R5-UX-1). */}
        {now && (!freshness.onDashboard || unfiltered.length > 0) && (
          <Tag data-testid={`widget-now-${widget.id}`}>{t('dashboards.now')}</Tag>
        )}
        {filtered.length > 0 && (
          <Tag data-testid={`widget-filtered-${widget.id}`}>
            {t('dashboards.filtered_by', {
              filters: filtered.map((f) => t(`dashboards.filter_${f}`)).join(' · '),
            })}
          </Tag>
        )}
        {unfiltered.length > 0 && (
          <Tag data-testid={`widget-unfiltered-${widget.id}`}>
            {t('dashboards.not_filtered_by', {
              filters: unfiltered.map((f) => t(`dashboards.filter_${f}`)).join(' · '),
            })}
          </Tag>
        )}
        {body}
        <span aria-live="polite" style={HIDDEN} data-testid={`widget-announce-${widget.id}`}>
          {announced}
        </span>
      </div>
      <Modal
        open={expanded}
        title={title}
        width="min(1100px, 96vw)"
        footer={
          shown !== null && (
            <Flex gap={8} justify="end" wrap>
              {report && (
                <Button
                  onClick={() => {
                    void navigate(report);
                  }}
                >
                  {t('dashboards.open_as_report')}
                </Button>
              )}
              <ExportButton title={title} definition={shown} canRun />
            </Flex>
          )
        }
        onCancel={() => {
          setExpanded(false);
        }}
      >
        {/* Expanded: the same filters and drill-down (REQ-DSH-015 AC2), bigger. */}
        {shown !== null && result !== undefined && heatmap ? (
          <BusyHoursHeatmap
            result={result}
            words={words}
            height={420}
            onCell={(row, cellTitle) => {
              const drill = drillRow(row, cellTitle);
              if (drill === null) return;
              setExpanded(false);
              onDrill(drill);
            }}
          />
        ) : shown !== null && result !== undefined && !kpi ? (
          <Results
            result={result}
            definition={shown}
            words={words}
            view="chart"
            chartHeight={420}
            onDrill={(row, rowTitle) => {
              const drill = drillRow(row, rowTitle ?? rowName(row));
              if (drill === null) return;
              setExpanded(false);
              onDrill(drill);
            }}
            onDrillAll={() => {
              setExpanded(false);
              onDrill({ title, filter: result.drill_all, count: null, listPath: result.list_path });
            }}
          />
        ) : (
          body
        )}
      </Modal>
    </Card>
  );
}

/** A KPI tile: the value, its trend against the previous period and a sparkline (REQ-DSH-008). */
function KpiTile({
  title,
  narrowed,
  definition,
  result,
  words,
  onDrill,
}: {
  /** The card's title: the measure's own name is not said a second time under it. */
  title: string;
  /** The widget's own filter counts only part of the measure (not the bar's filters). */
  narrowed: boolean;
  definition: ReportDefinition;
  result: ReportResult;
  words: ReportWords;
  onDrill: () => void;
}) {
  const t = useLabels();
  const { token } = theme.useToken();
  const isolate = useIsolate();
  const period = kpiPeriod(definition);
  const [now] = useState(() => new Date());
  const previous = useReportRun(
    period ? previousPeriod({ ...definition, group_by: [] }, period, now) : undefined,
    period !== null,
  );
  const spark = useReportRun(period ? sparkline(definition, period) : undefined, period !== null);
  const measure = result.measures[0];
  const value = result.totals[0];
  if (measure === undefined) return null;
  const raw = trend(
    typeof value === 'number' ? value : null,
    previous.data?.totals[0] ?? null,
    measure.better,
  );
  const moved = visibleTrend(raw, (n) => words.value(measure, n));
  const points = spark.data?.rows.map((r) => r.values[0] ?? null) ?? [];
  const measureName = words.measure(result.entity, measure.code).name;
  const hideMeasure = measureName === title || narrowed;
  // The target's tile (UI pass 2): the measure on top, a 30 px number with its sparkline beside
  // it, and the change against the previous period below.
  const sparkColour =
    moved?.good === true
      ? token.colorSuccess
      : moved?.good === false
        ? token.colorError
        : token.colorPrimary;
  return (
    <Flex vertical gap={6} style={{ width: '100%' }}>
      {/* The measure's name, unless the card's title is already it (R5-UX-1) or the tile counts
          only part of it: "Open major incidents" never says "Open incidents" inside (VMQA-56).
          Its line is kept either way, so every tile's number sits at the same height (lane C's
          #940 review). */}
      <span
        aria-hidden={hideMeasure || undefined}
        style={{
          fontSize: TYPE.meta,
          fontWeight: 600,
          color: token.colorTextSecondary,
          visibility: hideMeasure ? 'hidden' : undefined,
        }}
        data-testid="widget-kpi-measure"
      >
        {measureName}
      </span>
      <Flex align="flex-end" justify="space-between" gap={8}>
        <Typography.Link
          onClick={onDrill}
          style={{ fontSize: 30, fontWeight: 700, lineHeight: 1, letterSpacing: -0.5 }}
          data-testid="widget-kpi-value"
        >
          {words.value(measure, value)}
        </Typography.Link>
        {points.length > 1 && (
          <Sparkline points={points} colour={sparkColour} label={t('dashboards.sparkline')} />
        )}
      </Flex>
      {moved !== null && (
        <Typography.Text
          type={moved.good === null ? 'secondary' : moved.good ? 'success' : 'danger'}
          style={{ fontSize: TYPE.meta, fontWeight: 600 }}
          data-testid="widget-kpi-trend"
        >
          {moved.delta > 0 ? <ArrowUpOutlined /> : moved.delta < 0 ? <ArrowDownOutlined /> : null}{' '}
          {t(
            moved.good === null
              ? 'dashboards.trend_same'
              : moved.good
                ? 'dashboards.trend_good'
                : 'dashboards.trend_bad',
            { delta: isolate(words.value(measure, Math.abs(moved.delta))) },
          )}
        </Typography.Text>
      )}
    </Flex>
  );
}

/** A small trend line (88 x 30), drawn directly: a tile needs no chart engine for it. */
function Sparkline({
  points,
  colour,
  label,
}: {
  points: (number | null)[];
  colour: string;
  label: string;
}) {
  const values = points.map((p) => p ?? 0);
  const max = Math.max(...values, 1) * 1.05;
  const step = 84 / Math.max(values.length - 1, 1);
  const line = values
    .map((v, i) => `${(2 + i * step).toFixed(1)},${(27 - (v / max) * 24).toFixed(1)}`)
    .join(' ');
  return (
    <svg width={88} height={30} viewBox="0 0 88 30" role="img" aria-label={label}>
      <polyline
        points={line}
        fill="none"
        stroke={colour}
        strokeWidth={2}
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  );
}
