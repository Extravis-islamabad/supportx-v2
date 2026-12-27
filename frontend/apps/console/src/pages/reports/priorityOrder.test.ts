import { describe, expect, it } from 'vitest';

import { PRIORITY_COLOURS } from '../incidents/priorityColours';
import {
  byPriority,
  byStatus,
  priorityColour,
  statusColour,
  type ScaleValue,
} from './priorityOrder';

// QA 12-13 C-06 and lane C's R3-1: priority charts read by count (P3, P4, P1, P2) and, as the
// second grouping, in the chart palette (P1 green). They follow the priority order and colours.

const scale = (code: string, rank: number, colour: string | null = null): ScaleValue => ({
  scale: 'priority',
  code,
  rank,
  colour,
});

describe('priority order and colour in charts', () => {
  it('sorts by the tenant rank, stable, unknown codes last', () => {
    const byCount = ['p3', 'p4', 'p1', 'x', 'p2'];
    const scales = [scale('p1', 1), scale('p2', 2), scale('p3', 3), scale('p4', 4)];
    expect(byPriority(byCount, (c) => c, scales)).toEqual(['p1', 'p2', 'p3', 'p4', 'x']);
  });

  it('uses the built-in P1..P4 order while the catalogue loads', () => {
    expect(byPriority(['p4', 'p2', 'p1', 'p3'], (c) => c, [])).toEqual(['p1', 'p2', 'p3', 'p4']);
  });

  it('a tenant rank wins over the built-in order', () => {
    const scales = [scale('p1', 2), scale('p2', 1)];
    expect(byPriority(['p1', 'p2'], (c) => c, scales)).toEqual(['p2', 'p1']);
  });

  it("colours: the tenant's own, else the list and tag fallback", () => {
    expect(priorityColour('p1', [scale('p1', 1, '#123456')])).toBe('#123456');
    expect(priorityColour('p1', [scale('p1', 1, null)])).toBe(PRIORITY_COLOURS.p1);
    expect(priorityColour('p2', [])).toBe(PRIORITY_COLOURS.p2);
    expect(priorityColour(null, [])).toBeUndefined();
  });
});

describe('statuses (VMQA-55)', () => {
  const statuses = [
    { code: 'new', colour: '#1677ff' },
    { code: 'in_progress', colour: '#faad14' },
    { code: 'resolved', colour: '#52c41a' },
  ];

  it('read in the life cycle order, never by count; an unknown one last', () => {
    const rows = [
      { code: 'resolved', n: 9 },
      { code: 'mystery', n: 8 },
      { code: 'new', n: 2 },
      { code: 'in_progress', n: 5 },
    ];
    expect(byStatus(rows, (r) => r.code, statuses).map((r) => r.code)).toEqual([
      'new',
      'in_progress',
      'resolved',
      'mystery',
    ]);
  });

  it('take their own colour, the design system grey for one with none', () => {
    expect(statusColour('resolved', statuses)).toBe('#52c41a');
    expect(statusColour('mystery', statuses)).toBe('#8c8c8c');
  });
});
