import { ConfigProvider, theme } from 'antd';
import { BarChart, GaugeChart, HeatmapChart, LineChart, PieChart } from 'echarts/charts';
import {
  AriaComponent,
  GridComponent,
  LegendComponent,
  TitleComponent,
  TooltipComponent,
  VisualMapContinuousComponent,
} from 'echarts/components';
import {
  init,
  use as registerEcharts,
  type EChartsCoreOption,
  type EChartsType,
} from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';
import {
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FocusEvent,
  type KeyboardEvent,
} from 'react';

import { needsPatterns, nextPoint } from './a11y';
import { withTokenColours } from './themeColours';
import { mirrorForRtl, reversedCategories } from './rtl';

// Only what the charts use is registered: keeps the ECharts chunk small (tree-shaken core).
registerEcharts([
  BarChart,
  LineChart,
  PieChart,
  GaugeChart,
  // The busy-hours heatmap (REQ-RPT-028 AC3): the series and its colour ramp, nothing more.
  HeatmapChart,
  VisualMapContinuousComponent,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  AriaComponent,
  CanvasRenderer,
]);

export interface ChartProps {
  option: EChartsCoreOption;
  /** Accessible description read by screen readers (already translated). */
  ariaLabel: string;
  height?: number;
  /**
   * Called with the category index of a clicked bar, point or slice (drill-down, REQ-RPT-037).
   * The same records stay reachable by keyboard through the caller's table view.
   */
  onSelect?: (index: number) => void;
  /**
   * What each category says when reached by keyboard, already translated ("P1: 4 open"), one per
   * category in order (REQ-DSH-047). Given, the chart takes focus: arrows move between its
   * points with the tooltip shown, Enter drills down like a click, and the point is announced.
   */
  points?: string[];
  /** What a keyboard chart is called by screen readers ("chart"), already translated. */
  roleDescription?: string;
  /**
   * Points per row when the points are a grid (a heatmap): up and down move a row, left and right
   * a cell. Absent: one row, every arrow moves one point.
   */
  stride?: number;
}

/** Whether the element has keyboard focus; a browser without `:focus-visible` says yes. */
function focusVisible(element: Element): boolean {
  try {
    return element.matches(':focus-visible');
  } catch {
    return true;
  }
}

// Read by screen readers, never seen (the tooltip shows the same).
const HIDDEN = {
  position: 'absolute',
  width: 1,
  height: 1,
  overflow: 'hidden',
  clip: 'rect(0 0 0 0)',
  whiteSpace: 'nowrap',
} as const;

/**
 * An ECharts chart that takes its colours from the Ant Design theme (brand primary first, text
 * and grid lines from the theme tokens), so it follows light, dark and high contrast, and
 * mirrors for right-to-left.
 */
export function Chart({
  option,
  ariaLabel,
  height = 320,
  onSelect,
  points,
  roleDescription,
  stride = 1,
}: ChartProps) {
  const ref = useRef<HTMLDivElement>(null);
  const chart = useRef<EChartsType | null>(null);
  const select = useRef(onSelect);
  useEffect(() => {
    select.current = onSelect;
  }, [onSelect]);
  const { token } = theme.useToken();
  const { direction } = useContext(ConfigProvider.ConfigContext);
  const [active, setActive] = useState(-1);
  const [ring, setRing] = useState(false);

  // ECharts draws axis labels, axis lines and legends in its own fixed greys, which read dim on
  // dark surfaces (QA9-V-03): they take the theme's colours unless the chart set its own.
  const themed = useMemo<EChartsCoreOption>(
    () =>
      mirrorForRtl(
        {
          color: [
            token.colorPrimary,
            token.colorInfo,
            token.colorSuccess,
            token.colorWarning,
            token.colorError,
          ],
          textStyle: { color: token.colorText, fontFamily: token.fontFamily },
          // Patterns as well as colours where colour alone would tell series apart (REQ-DSH-047).
          aria: {
            enabled: true,
            label: { description: ariaLabel },
            decal: { show: needsPatterns(option) },
          },
          tooltip: { trigger: 'axis' },
          ...withTokenColours(option, {
            text: token.colorText,
            secondary: token.colorTextSecondary,
            line: token.colorBorder,
            grid: token.colorBorderSecondary,
          }),
        },
        direction === 'rtl',
      ),
    [option, ariaLabel, direction, token],
  );
  // QA-BID-008: in right to left a line's or a bar's points are drawn in reverse order (rtl.ts),
  // so ECharts' data index counts from the other end. Clicks, keyboard focus and the tooltip
  // map through this, both ways (n - 1 - i), and callers keep their own category order.
  const reversed = reversedCategories(option, direction === 'rtl');
  const toData = useRef((index: number) => index);
  useEffect(() => {
    toData.current = (index: number) => (reversed === null ? index : reversed - 1 - index);
  }, [reversed]);

  useEffect(() => {
    if (ref.current === null) return;
    const instance = init(ref.current, undefined, { renderer: 'canvas' });
    chart.current = instance;
    instance.on('click', (event) => {
      if (typeof event.dataIndex === 'number') select.current?.(toData.current(event.dataIndex));
    });
    // The chart follows its own box, not only the window: a widget added or resized in a
    // dashboard's edit mode changes its card with the window unchanged (lane A's busy-hours QA,
    // F1). One resize per frame however many changes arrive.
    let frame = 0;
    const resize = () => {
      if (frame !== 0) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        if (!instance.isDisposed()) instance.resize();
      });
    };
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(resize);
    observer?.observe(ref.current);
    window.addEventListener('resize', resize);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', resize);
      if (frame !== 0) cancelAnimationFrame(frame);
      instance.dispose();
      chart.current = null;
    };
  }, []);

  const count = points?.length ?? 0;
  const role = count > 0 ? 'application' : 'img';

  useEffect(() => {
    chart.current?.setOption(themed, { notMerge: true });
  }, [themed]);
  const point = (index: number) => {
    const instance = chart.current;
    if (instance === null) return;
    instance.dispatchAction({ type: 'downplay' });
    const drawn = toData.current(index);
    instance.dispatchAction({ type: 'highlight', dataIndex: drawn });
    instance.dispatchAction({ type: 'showTip', seriesIndex: 0, dataIndex: drawn });
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if ((event.key === 'Enter' || event.key === ' ') && active >= 0 && onSelect) {
      event.preventDefault();
      onSelect(active);
      return;
    }
    const next = nextPoint(event.key, active, count, direction === 'rtl', stride);
    if (next === null) return;
    event.preventDefault();
    setRing(true);
    setActive(next);
    point(next);
  };
  const onFocus = (event: FocusEvent<HTMLDivElement>) => {
    // A visible ring for keyboard focus (WCAG 2.4.7), not for a mouse click; moving through the
    // points always shows it.
    setRing(focusVisible(event.currentTarget));
  };
  const onBlur = () => {
    setRing(false);
    setActive(-1);
    chart.current?.dispatchAction({ type: 'downplay' });
    chart.current?.dispatchAction({ type: 'hideTip' });
  };

  return (
    <div style={{ position: 'relative' }}>
      <div
        // A keyboard chart is an application region, so screen readers in browse mode pass it the
        // arrow keys (lane C's #726 review); a chart with nothing to reach stays an image. Held
        // here, on a box ECharts never touches: its aria stage writes role="img" on its own
        // container at every setOption and resize (F2, lane A's #802 review).
        role={role}
        aria-roledescription={count > 0 ? roleDescription : undefined}
        aria-label={ariaLabel}
        tabIndex={count > 0 ? 0 : undefined}
        onKeyDown={count > 0 ? onKeyDown : undefined}
        onFocus={count > 0 ? onFocus : undefined}
        onBlur={count > 0 ? onBlur : undefined}
        // Canvas text and tooltips take their direction from here, stated, not inherited by
        // chance (QA WP-035 BUG-02).
        dir={direction === 'rtl' ? 'rtl' : 'ltr'}
        style={{
          width: '100%',
          height,
          cursor: onSelect ? 'pointer' : undefined,
          outline: ring ? `2px solid ${token.colorPrimary}` : undefined,
          outlineOffset: ring ? 2 : undefined,
        }}
        data-testid="chart"
      >
        {/* ECharts' own box: what its aria stage writes here is hidden, the wrapper speaks. */}
        <div
          ref={ref}
          aria-hidden="true"
          style={{ width: '100%', height }}
          data-testid="chart-canvas"
        />
      </div>
      {count > 0 && (
        <span aria-live="polite" style={HIDDEN} data-testid="chart-point">
          {active >= 0 ? (points?.[active] ?? '') : ''}
        </span>
      )}
    </div>
  );
}
