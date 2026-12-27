/**
 * The fade at the edge a wide table's rows scroll under (QA 12-14 R5-UX-18), right to left
 * included (lane C's 12-15 re-check: none was drawn in Arabic).
 *
 * Ant Design marks the side that hides rows physically (`ping-left`, `ping-right`), and its two
 * edge layers are physical too: `::before` at the inline start in ltr, and its right-to-left
 * style swaps them (`.ant-table-wrapper-rtl .ant-table-container::before` goes to the inline
 * end), so `::before` is on the left and `::after` on the right in both directions. Lane C's
 * second #956 round: mirroring them once more put the Arabic fade over the selection column on
 * the right. Only which column is pinned on a side depends on the direction (`pinnedOn`).
 */
type Side = 'left' | 'right';
type Direction = 'ltr' | 'rtl';

/** The edge layer on `side`: Ant Design keeps `::before` on the left in both directions. */
export function layerOn(side: Side): '::before' | '::after' {
  return side === 'left' ? '::before' : '::after';
}

/**
 * The class that says a pinned column sits on `side`: rc-table names a pinned first column
 * `has-fix-left` and a pinned last one `has-fix-right` whatever the direction, so in right to
 * left the first (pinned "left") column is on the right. Lane C's #956 review: the selection
 * column pinned at the start switched off the fade on the left in Arabic.
 */
export function pinnedOn(side: Side, direction: Direction): string {
  const first = (side === 'left') === (direction === 'ltr');
  return first ? 'ant-table-has-fix-left' : 'ant-table-has-fix-right';
}

/** The table's classes when rows hide on `side` and no pinned column covers that edge. */
export function hidingOn(side: Side, direction: Direction): string {
  return `.ant-table-ping-${side}:not(.${pinnedOn(side, direction)})`;
}

function rule(side: Side, direction: Direction): string {
  const scope = direction === 'rtl' ? '[dir="rtl"] ' : 'html:not([dir="rtl"]) ';
  const table = hidingOn(side, direction);
  const towards = side === 'right' ? 'left' : 'right'; // opaque at the hidden edge
  return (
    `${scope}${table} .ant-table-container${layerOn(side)} { width: 32px; ` +
    `box-shadow: none !important; ` +
    `background: linear-gradient(to ${towards}, var(--sx-table-fade), transparent); } `
  );
}

/** The CSS for both sides in both directions. */
export const TABLE_FADE_CSS = (['ltr', 'rtl'] as const)
  .flatMap((direction) => (['left', 'right'] as const).map((side) => rule(side, direction)))
  .join('');
