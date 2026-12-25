import { describe, expect, it } from 'vitest';

import { mirrorForRtl } from './rtl';

describe('mirrorForRtl', () => {
  it('R5-UX-40: an inverted date axis keeps its first and last labels inside the card', () => {
    const option = {
      xAxis: {
        type: 'category',
        axisLabel: { alignMinLabel: 'left', alignMaxLabel: 'right', hideOverlap: true },
      },
      yAxis: { type: 'value' },
    };
    const mirrored = mirrorForRtl(option, true) as {
      xAxis: { inverse: boolean; axisLabel: Record<string, unknown> };
    };
    expect(mirrored.xAxis.inverse).toBe(true);
    // The first label now sits at the right edge: it aligns right, the last aligns left.
    expect(mirrored.xAxis.axisLabel.alignMinLabel).toBe('right');
    expect(mirrored.xAxis.axisLabel.alignMaxLabel).toBe('left');
    expect(mirrored.xAxis.axisLabel.hideOverlap).toBe(true);
  });

  it('leaves left to right and axes without edge alignments as they are', () => {
    const option = { xAxis: { axisLabel: { alignMinLabel: 'left' } } };
    expect(mirrorForRtl(option, false)).toBe(option);
    const bars = mirrorForRtl({ xAxis: { axisLabel: { interval: 0 } } }, true) as {
      xAxis: { axisLabel: Record<string, unknown> };
    };
    expect(bars.xAxis.axisLabel).toEqual({ interval: 0 });
  });

  it('VMQA-56: with two value axes, the first sits right and the second left', () => {
    const mirrored = mirrorForRtl({ yAxis: [{ type: 'value' }, { type: 'value' }] }, true) as {
      yAxis: { position: string }[];
    };
    expect(mirrored.yAxis.map((axis) => axis.position)).toEqual(['right', 'left']);
  });
});
