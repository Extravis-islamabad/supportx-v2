import { fireEvent, render, screen } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import { describe, expect, it, vi } from 'vitest';

import { Chart } from '@supportx/charts';

// REQ-DSH-047: a chart's points are reached by keyboard, Enter drills down like a click, and the
// point reached is announced politely. jsdom has no canvas: the ECharts instance is a stand-in
// that records what the chart asked it to show.
const actions: { type: string; dataIndex?: number }[] = [];
const options: unknown[] = [];
vi.mock('../../../../../packages/charts/node_modules/echarts/core', async (original) => ({
  ...(await original<Record<string, unknown>>()),
  init: () => ({
    on: () => undefined,
    setOption: (option: unknown) => options.push(option),
    resize: () => undefined,
    dispose: () => undefined,
    dispatchAction: (action: { type: string; dataIndex?: number }) => actions.push(action),
  }),
}));

const POINTS = ['P1: 4', 'P2: 7', 'P3: 1'];
const BARS = { xAxis: { data: ['P1', 'P2', 'P3'] }, series: [{ type: 'bar', data: [4, 7, 1] }] };

describe('charts by keyboard (REQ-DSH-047)', () => {
  it('arrows reach each point with its tooltip, Enter drills down, the point is announced', () => {
    const picked: number[] = [];
    render(
      <Chart
        option={BARS}
        ariaLabel="Open by priority"
        points={POINTS}
        roleDescription="Chart"
        onSelect={(i) => picked.push(i)}
      />,
    );
    const chart = screen.getByTestId('chart');
    expect(chart.getAttribute('tabindex')).toBe('0');
    // An application region, so screen readers pass it the arrows (lane C's #726 review).
    expect(chart.getAttribute('role')).toBe('application');
    expect(chart.getAttribute('aria-roledescription')).toBe('Chart');
    fireEvent.focus(chart);
    fireEvent.keyDown(chart, { key: 'ArrowRight' });
    expect(chart.style.outline).not.toBe(''); // a visible ring when used by keyboard (WCAG 2.4.7)
    fireEvent.keyDown(chart, { key: 'ArrowRight' });
    expect(screen.getByTestId('chart-point').textContent).toBe('P2: 7');
    expect(screen.getByTestId('chart-point').getAttribute('aria-live')).toBe('polite');
    expect(actions).toContainEqual({ type: 'showTip', seriesIndex: 0, dataIndex: 1 });
    fireEvent.keyDown(chart, { key: 'Enter' });
    expect(picked).toEqual([1]);
    fireEvent.keyDown(chart, { key: 'End' });
    expect(screen.getByTestId('chart-point').textContent).toBe('P3: 1');
    fireEvent.blur(chart);
    expect(screen.getByTestId('chart-point').textContent).toBe('');
    expect(chart.style.outline).toBe('');
  });

  it('right to left: the right arrow goes back, as the axis is mirrored', () => {
    render(
      <ConfigProvider direction="rtl">
        <Chart option={BARS} ariaLabel="x" points={POINTS} />
      </ConfigProvider>,
    );
    const chart = screen.getByTestId('chart');
    fireEvent.keyDown(chart, { key: 'ArrowLeft' });
    fireEvent.keyDown(chart, { key: 'ArrowLeft' });
    fireEvent.keyDown(chart, { key: 'ArrowRight' });
    expect(screen.getByTestId('chart-point').textContent).toBe('P1: 4');
  });

  it('a chart of several series gets patterns as well as colours; one series does not', () => {
    options.length = 0;
    const two = { ...BARS, series: [BARS.series[0], { type: 'bar', data: [1, 2, 3] }] };
    render(<Chart option={two} ariaLabel="x" />);
    const last = options.at(-1) as { aria: { decal: { show: boolean } } };
    expect(last.aria.decal.show).toBe(true);
    options.length = 0;
    render(<Chart option={BARS} ariaLabel="y" />);
    expect((options.at(-1) as { aria: { decal: { show: boolean } } }).aria.decal.show).toBe(false);
    // Without points, a chart is not a keyboard stop (its table view is) and stays an image.
    const still = screen.getAllByTestId('chart').at(-1);
    expect(still?.getAttribute('tabindex')).toBeNull();
    expect(still?.getAttribute('role')).toBe('img');
  });
});
