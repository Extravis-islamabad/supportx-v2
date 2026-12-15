import { afterEach, describe, expect, it } from 'vitest';

import { hidingOn, layerOn, pinnedOn, TABLE_FADE_CSS } from './tableFade';

/**
 * A table as rc-table marks it at rest (scrollLeft 0) with the rows wider than the pane: in
 * right to left the rows hide on the left (`ping-left`); a selection column pinned at the start
 * gives `has-fix-left` whatever the direction (rc-table: the first column's `fixed`).
 */
function tableAtRest(direction: 'ltr' | 'rtl'): HTMLElement {
  document.documentElement.setAttribute('dir', direction);
  const table = document.createElement('div');
  table.className = [
    'ant-table',
    direction === 'rtl' ? 'ant-table-rtl ant-table-ping-left' : 'ant-table-ping-right',
    'ant-table-has-fix-left', // the pinned selection column
  ].join(' ');
  const container = document.createElement('div');
  container.className = 'ant-table-container';
  table.appendChild(container);
  document.body.appendChild(table);
  return container;
}

/** The fade rules whose selector (without the layer) matches this container. */
function fadesFor(container: HTMLElement): string[] {
  return TABLE_FADE_CSS.split('} ')
    .map((r) => r.split(' {')[0] ?? '')
    .filter((selector) => selector !== '')
    .filter((selector) => container.matches(selector.replace(/::(before|after)$/, '')));
}

afterEach(() => {
  document.body.innerHTML = '';
  document.documentElement.removeAttribute('dir');
});

describe('the table edge fade (R5-UX-18)', () => {
  it("uses Ant Design's physical edge layers: ::before on the left, ::after on the right", () => {
    // antd's table rtl style swaps the container's layers, so they stay physical (lane C, #956 r2).
    expect(layerOn('left')).toBe('::before');
    expect(layerOn('right')).toBe('::after');
  });

  it("names the pinned column on a side by the table's first or last column", () => {
    expect(pinnedOn('left', 'ltr')).toBe('ant-table-has-fix-left');
    expect(pinnedOn('left', 'rtl')).toBe('ant-table-has-fix-right');
    expect(hidingOn('left', 'rtl')).toBe('.ant-table-ping-left:not(.ant-table-has-fix-right)');
  });

  it('in Arabic, a list with a pinned selection column fades on its left at rest (lane C, #956)', () => {
    const fades = fadesFor(tableAtRest('rtl'));
    expect(fades).toHaveLength(1);
    // The left layer (never ::after, which antd's rtl style puts on the right, over the boxes).
    expect(fades[0]).toMatch(/ping-left.*::before$/);
  });

  it('in English, the same list fades on its right at rest', () => {
    const fades = fadesFor(tableAtRest('ltr'));
    expect(fades).toHaveLength(1);
    expect(fades[0]).toMatch(/ping-right.*::after$/);
  });
});
