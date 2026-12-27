import { describe, expect, it } from 'vitest';

import { fitColumns, type FitColumn } from './fitColumns';

// R5-UX-18: the changes list at 1470 (a 1202 px pane): Status was cut mid-word.
const CHANGES: FitColumn[] = [
  { key: 'id', min: 110 },
  { key: 'subject', min: 200, grow: 1 },
  { key: 'path', min: 120 },
  { key: 'type', min: 120 },
  { key: 'risk', min: 100 },
  { key: 'stage', min: 150 },
  { key: 'status', min: 200 },
  { key: 'updated', min: 140 },
];

describe('fitColumns (R5-UX-18)', () => {
  it('fits the pane when the minimums do: no scroll, the room goes to the growing column', () => {
    const fitted = fitColumns(CHANGES, 1202, 48);
    expect(fitted.scrolls).toBe(false);
    expect(fitted.total).toBeLessThanOrEqual(1202);
    expect(fitted.widths.status).toBe(200); // whole, never the one cut
    expect(fitted.widths.subject).toBeGreaterThan(200);
  });

  it('scrolls only when the minimums themselves do not fit (a phone)', () => {
    const fitted = fitColumns(CHANGES, 390, 48);
    expect(fitted.scrolls).toBe(true);
    expect(fitted.widths.status).toBe(200); // minimums kept: the fade marks the edge
  });

  it('keeps a width someone dragged, and shares the room among the others', () => {
    const dragged = CHANGES.map((c) => (c.key === 'subject' ? { ...c, fixed: 260 } : c));
    const withRisk = dragged.map((c) => (c.key === 'risk' ? { ...c, grow: 1 } : c));
    const fitted = fitColumns(withRisk, 1400, 48);
    expect(fitted.widths.subject).toBe(260);
    expect(fitted.widths.risk).toBeGreaterThan(100);
  });

  it('an unmeasured pane gives each column its minimum, without claiming to scroll', () => {
    const fitted = fitColumns(CHANGES, null, 48);
    expect(fitted.widths.subject).toBe(200);
    expect(fitted.scrolls).toBe(false);
  });
});
