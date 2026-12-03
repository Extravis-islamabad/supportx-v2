import { describe, expect, it } from 'vitest';

import { needsPatterns, nextPoint } from './a11y';

describe('charts by keyboard and without colour (REQ-DSH-047)', () => {
  it('arrows move in the reading direction, stopping at the ends', () => {
    expect(nextPoint('ArrowRight', -1, 3, false)).toBe(0);
    expect(nextPoint('ArrowRight', 2, 3, false)).toBe(2);
    expect(nextPoint('ArrowLeft', 1, 3, false)).toBe(0);
    expect(nextPoint('ArrowRight', 1, 3, true)).toBe(0); // right to left: right goes back
    expect(nextPoint('ArrowLeft', 1, 3, true)).toBe(2);
    expect(nextPoint('ArrowDown', 0, 3, true)).toBe(1); // up and down never mirror
    expect(nextPoint('End', 0, 3, false)).toBe(2);
    expect(nextPoint('Home', 2, 3, false)).toBe(0);
    expect(nextPoint('a', 0, 3, false)).toBeNull();
    expect(nextPoint('ArrowRight', -1, 0, false)).toBeNull();
  });

  it('patterns where colour alone would tell series or slices apart', () => {
    expect(needsPatterns({ series: [{ type: 'bar' }] })).toBe(false);
    expect(needsPatterns({ series: [{ type: 'bar' }, { type: 'bar' }] })).toBe(true);
    expect(needsPatterns({ series: [{ type: 'pie' }] })).toBe(true);
    expect(needsPatterns({ series: { type: 'line' } })).toBe(false);
    expect(needsPatterns(null)).toBe(false);
  });
});
