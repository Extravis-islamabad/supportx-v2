import { describe, expect, it } from 'vitest';

import { layerOn, TABLE_FADE_CSS } from './tableFade';

describe('the table edge fade (R5-UX-18)', () => {
  it('uses the edge layer on the hidden side in each direction', () => {
    // Left to right: the inline end is the right.
    expect(layerOn('right', 'ltr')).toBe('::after');
    expect(layerOn('left', 'ltr')).toBe('::before');
    // Right to left (Arabic): the inline end is the left, where the hidden rows are.
    expect(layerOn('left', 'rtl')).toBe('::after');
    expect(layerOn('right', 'rtl')).toBe('::before');
  });

  it('in Arabic, a table hiding rows on its left fades on its left (lane C, 12-15)', () => {
    expect(TABLE_FADE_CSS).toContain(
      '[dir="rtl"] .ant-table-ping-left:not(.ant-table-has-fix-left) .ant-table-container::after',
    );
    const rtlLeft = TABLE_FADE_CSS.split('} ').find((r) =>
      r.startsWith('[dir="rtl"] .ant-table-ping-left'),
    );
    expect(rtlLeft).toContain('linear-gradient(to right');
  });
});
