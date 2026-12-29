// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ConfigProvider } from 'antd';
import type { ReactElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// ECharts itself needs a canvas; a stand-in does what matters here: it resizes when asked and,
// like ECharts' aria component, writes role="img" on its container at every setOption.
const fake = vi.hoisted(() => ({
  resize: vi.fn(),
  dispose: vi.fn(),
  setOption: vi.fn(),
  dispatch: vi.fn(),
  click: null as ((event: { dataIndex?: number }) => void) | null,
  disposed: false,
}));

vi.mock('echarts/core', () => ({
  use: () => undefined,
  init: (dom: HTMLElement) => ({
    on: (name: string, handler: (event: { dataIndex?: number }) => void) => {
      if (name === 'click') fake.click = handler;
    },
    resize: () => {
      fake.resize();
      dom.setAttribute('role', 'img'); // ECharts' aria stage runs again on a resize
    },
    dispose: () => {
      fake.disposed = true;
      fake.dispose();
    },
    isDisposed: () => fake.disposed,
    dispatchAction: (action: unknown) => {
      fake.dispatch(action);
    },
    setOption: (option: unknown) => {
      fake.setOption(option);
      dom.setAttribute('role', 'img');
    },
  }),
}));

const { Chart } = await import('./Chart');

class FakeObserver {
  static last: FakeObserver | null = null;
  observed: Element[] = [];
  disconnected = false;
  constructor(readonly callback: () => void) {
    FakeObserver.last = this;
  }
  observe(element: Element) {
    this.observed.push(element);
  }
  disconnect() {
    this.disconnected = true;
  }
}

beforeEach(() => {
  fake.resize.mockClear();
  fake.setOption.mockClear();
  fake.dispatch.mockClear();
  fake.click = null;
  fake.disposed = false;
  FakeObserver.last = null;
  vi.stubGlobal('ResizeObserver', FakeObserver);
  vi.stubGlobal('requestAnimationFrame', (run: FrameRequestCallback) => {
    queueMicrotask(() => {
      run(0);
    });
    return 1;
  });
  vi.stubGlobal('cancelAnimationFrame', () => undefined);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const option = { xAxis: { type: 'category', data: ['a', 'b'] }, series: [{ type: 'bar' }] };

describe('Chart', () => {
  it('follows its own box, once per frame, and lets go on unmount (F1)', async () => {
    const { unmount } = render(<Chart option={option} ariaLabel="Tickets" />);
    const observer = FakeObserver.last;
    expect(observer?.observed).toEqual([screen.getByTestId('chart-canvas')]);
    await act(async () => {
      observer?.callback(); // the card grew in edit mode, the window did not
      observer?.callback(); // several changes in one frame…
      await Promise.resolve();
    });
    expect(fake.resize).toHaveBeenCalledTimes(1); // …one resize
    unmount();
    expect(observer?.disconnected).toBe(true);
  });

  it('keeps a keyboard chart an application after every option update (F2)', () => {
    const points = ['a: 1', 'b: 2'];
    const { rerender } = render(
      <Chart option={option} ariaLabel="Tickets" points={points} roleDescription="chart" />,
    );
    const chart = screen.getByTestId('chart');
    expect(chart.getAttribute('role')).toBe('application');
    rerender(
      <Chart
        option={{ ...option, series: [{ type: 'line' }] }}
        ariaLabel="Tickets"
        points={points}
        roleDescription="chart"
      />,
    );
    expect(fake.setOption).toHaveBeenCalledTimes(2);
    expect(chart.getAttribute('role')).toBe('application');
  });

  it('keeps it an application after a resize too (lane A, #802)', async () => {
    render(<Chart option={option} ariaLabel="Tickets" points={['a: 1']} roleDescription="chart" />);
    await act(async () => {
      FakeObserver.last?.callback();
      await Promise.resolve();
    });
    expect(fake.resize).toHaveBeenCalledTimes(1);
    const chart = screen.getByTestId('chart');
    expect(chart.getAttribute('role')).toBe('application');
    expect(chart.getAttribute('aria-label')).toBe('Tickets');
    // ECharts' own box says "img" but is hidden: only the wrapper is read.
    expect(screen.getByTestId('chart-canvas').getAttribute('aria-hidden')).toBe('true');
  });

  it('leaves a chart with nothing to reach an image', () => {
    render(<Chart option={option} ariaLabel="Tickets" />);
    expect(screen.getByTestId('chart').getAttribute('role')).toBe('img');
  });
});

describe('QA-BID-008: right to left draws the points reversed and maps indices back', () => {
  const days = {
    xAxis: { type: 'category', data: ['1 Dec', '2 Dec', '3 Dec'] },
    yAxis: { type: 'value' },
    series: [{ type: 'line', data: [1, 2, 3] }],
  };
  const inRtl = (ui: ReactElement) => <ConfigProvider direction="rtl">{ui}</ConfigProvider>;

  it('a click on the drawn first point drills into the last category, and the reverse', () => {
    const onSelect = vi.fn();
    render(inRtl(<Chart option={days} ariaLabel="Days" onSelect={onSelect} />));
    const drawn = fake.setOption.mock.lastCall?.[0] as {
      xAxis: { data: string[]; inverse?: boolean };
      series: { data: number[] }[];
    };
    expect(drawn.xAxis.data).toEqual(['3 Dec', '2 Dec', '1 Dec']);
    expect(drawn.xAxis.inverse).toBeUndefined();
    expect(drawn.series[0]?.data).toEqual([3, 2, 1]);
    act(() => {
      fake.click?.({ dataIndex: 0 });
    });
    expect(onSelect).toHaveBeenLastCalledWith(2); // "3 Dec", in the caller's own order
    act(() => {
      fake.click?.({ dataIndex: 2 });
    });
    expect(onSelect).toHaveBeenLastCalledWith(0);
  });

  it('keyboard focus highlights the drawn point of the category it names', () => {
    const points = ['1 Dec: 1', '2 Dec: 2', '3 Dec: 3'];
    render(inRtl(<Chart option={days} ariaLabel="Days" points={points} roleDescription="chart" />));
    const chart = screen.getByTestId('chart');
    fireEvent.keyDown(chart, { key: 'Home' }); // the first category, "1 Dec", drawn at index 2
    expect(fake.dispatch).toHaveBeenCalledWith({ type: 'highlight', dataIndex: 2 });
    expect(fake.dispatch).toHaveBeenCalledWith({ type: 'showTip', seriesIndex: 0, dataIndex: 2 });
    expect(screen.getByTestId('chart-point').textContent).toBe('1 Dec: 1');
  });

  it('left to right is untouched: same order, same indices', () => {
    const onSelect = vi.fn();
    render(<Chart option={days} ariaLabel="Days" onSelect={onSelect} />);
    const drawn = fake.setOption.mock.lastCall?.[0] as { xAxis: { data: string[] } };
    expect(drawn.xAxis.data).toEqual(['1 Dec', '2 Dec', '3 Dec']);
    act(() => {
      fake.click?.({ dataIndex: 0 });
    });
    expect(onSelect).toHaveBeenLastCalledWith(0);
  });
});
