/**
 * The fade at the edge a wide table's rows scroll under (QA 12-14 R5-UX-18), right to left
 * included (lane C's 12-15 re-check: none was drawn in Arabic).
 *
 * Ant Design marks the side that hides rows physically (`ping-left`, `ping-right`), while its
 * two edge layers are logical: `::before` at the inline start, `::after` at the inline end. So
 * one rule decides it all: the layer is the one on that physical side in this direction, and
 * the gradient runs from that edge inwards. Nothing is mirrored by hand.
 */
type Side = 'left' | 'right';
type Direction = 'ltr' | 'rtl';

/** The edge layer on `side` in `direction`: the inline end is the right in ltr, the left in rtl. */
export function layerOn(side: Side, direction: Direction): '::before' | '::after' {
  const atInlineEnd = (side === 'right') === (direction === 'ltr');
  return atInlineEnd ? '::after' : '::before';
}

function rule(side: Side, direction: Direction): string {
  const scope = direction === 'rtl' ? '[dir="rtl"] ' : 'html:not([dir="rtl"]) ';
  const table = `.ant-table-ping-${side}:not(.ant-table-has-fix-${side})`;
  const towards = side === 'right' ? 'left' : 'right'; // opaque at the hidden edge
  return (
    `${scope}${table} .ant-table-container${layerOn(side, direction)} { width: 32px; ` +
    `box-shadow: none !important; ` +
    `background: linear-gradient(to ${towards}, var(--sx-table-fade), transparent); } `
  );
}

/** The CSS for both sides in both directions. */
export const TABLE_FADE_CSS = (['ltr', 'rtl'] as const)
  .flatMap((direction) => (['left', 'right'] as const).map((side) => rule(side, direction)))
  .join('');
