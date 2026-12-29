// @vitest-environment jsdom
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// ECharts itself needs a canvas; a stand-in does what matters here: it resizes when asked and,
// like ECharts' aria component, writes role="img" on its container at every setOption.
const fake = vi.hoisted(() => ({
  used: [] as unknown[],
  resize: vi.fn(),
  dispose: vi.fn(),
  setOption: vi.fn(),
  disposed: false,
}));

vi.mock('echarts/core', () => ({
  use: (parts: unknown) => {
    const list: unknown[] = Array.isArray(parts) ? (parts as unknown[]) : [parts];
    fake.used.push(...list);
  },
  init: (dom: HTMLElement) => ({
    on: () => undefined,
    resize: () => {
      fake.resize();
      dom.setAttribute('role', 'img'); // ECharts' aria stage runs again on a resize
    },
    dispose: () => {
      fake.disposed = true;
      fake.dispose();
    },
    isDisposed: () => fake.disposed,
    dispatchAction: () => undefined,
    setOption: (option: unknown) => {
      fake.setOption(option);
      dom.setAttribute('role', 'img');
    },
  }),
}));

const { Chart } = await import('./Chart');
const { LegacyGridContainLabel } = await import('echarts/features');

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

describe('QA-BID-008: grids lay out by containLabel, as kit.ts asks', () => {
  it('registers ECharts 6 LegacyGridContainLabel, without which an RTL line chart collapsed', () => {
    // Without it ECharts 6 ignores `containLabel` and uses its outer-bounds layout, which
    // squeezed the mirrored "Created vs resolved" plot to 0 px at some tile widths in Arabic.
    expect(fake.used).toContain(LegacyGridContainLabel);
  });
});
