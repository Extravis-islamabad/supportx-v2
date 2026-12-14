import { describe, expect, it } from 'vitest';

import { pinsState } from './pinning';

const base = { key: 'state', lastKey: 'state', trash: false, tableWidth: 1550 };

describe('pinsState (QA 12-14 R4-17)', () => {
  it('pins State at the end while the table fits its pane', () => {
    expect(pinsState({ ...base, paneWidth: 1600 })).toBe(true);
    expect(pinsState({ ...base, paneWidth: 1550 })).toBe(true);
  });

  it('unpins State once the table is wider than its pane (1470 px window)', () => {
    expect(pinsState({ ...base, paneWidth: 946 })).toBe(false);
  });

  it('pins nothing before the pane is measured', () => {
    expect(pinsState({ ...base, paneWidth: null })).toBe(false);
  });

  it('pins only State, only as the last column, never in the trash', () => {
    expect(pinsState({ ...base, key: 'site', paneWidth: 1600 })).toBe(false);
    expect(pinsState({ ...base, lastKey: 'site', paneWidth: 1600 })).toBe(false);
    expect(pinsState({ ...base, trash: true, paneWidth: 1600 })).toBe(false);
  });
});
