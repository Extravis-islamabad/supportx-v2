import { render } from '@testing-library/react';
import { ConfigProvider, Table } from 'antd';
import { afterEach, describe, expect, it } from 'vitest';

import { layerOn } from './tableFade';

/**
 * The fade's layers checked against Ant Design's own CSS, not a table built by hand (the
 * coordinator after lane C's second #956 round: the hand-built test passed while the Arabic
 * fade sat on the wrong side). antd injects its styles into the document head; this reads where
 * they put the container's `::before` and `::after` in each direction.
 */
function antdCss(): string {
  return Array.from(document.head.querySelectorAll('style'))
    .map((style) => style.textContent)
    .join('\n');
}

type Layer = '::before' | '::after';

/** The physical side antd's CSS puts `layer` on in `direction`, read as the cascade does. */
function sideOf(css: string, layer: Layer, direction: 'ltr' | 'rtl'): 'left' | 'right' {
  const flat = css.replace(/\s+/g, '');
  const inset: Record<'start' | 'end', string | undefined> = { start: undefined, end: undefined };
  // Every rule for this layer, in source order; the right-to-left ones only in rtl. A later
  // declaration wins, as in the browser (antd's rtl style comes after its base one).
  for (const [, selectors = '', body = ''] of flat.matchAll(/([^{}]*)\{([^}]*)\}/g)) {
    const applies = selectors
      .split(',')
      .some(
        (selector) =>
          selector.endsWith(`.ant-table-container${layer}`) &&
          !selector.includes('ping-') &&
          (direction === 'rtl' || !selector.includes('wrapper-rtl')),
      );
    if (!applies) continue;
    for (const [, edge, value] of body.matchAll(/inset-inline-(start|end):([^;]+)/g)) {
      inset[edge as 'start' | 'end'] = value;
    }
  }
  const atEnd = inset.end === '0';
  const atStart = inset.start === '0';
  expect(atEnd !== atStart).toBe(true); // antd placed it on exactly one inline edge
  const inlineEndIsRight = direction === 'ltr';
  return atEnd === inlineEndIsRight ? 'right' : 'left';
}

function renderTable(direction: 'ltr' | 'rtl') {
  document.documentElement.dir = direction;
  render(
    <ConfigProvider direction={direction}>
      <Table
        rowKey="id"
        dataSource={[{ id: '1', name: 'A' }]}
        columns={[{ key: 'name', dataIndex: 'name', title: 'Name' }]}
        scroll={{ x: 2000 }}
      />
    </ConfigProvider>,
  );
}

afterEach(() => {
  document.documentElement.removeAttribute('dir');
});

describe("the table fade against Ant Design's own CSS (R5-UX-18, #956)", () => {
  for (const direction of ['ltr', 'rtl'] as const) {
    it(`fades on the hidden side in ${direction}`, () => {
      renderTable(direction);
      const css = antdCss();
      expect(css).toContain('ant-table-container'); // antd's styles were injected
      expect(sideOf(css, layerOn('left'), direction)).toBe('left');
      expect(sideOf(css, layerOn('right'), direction)).toBe('right');
    });
  }
});
