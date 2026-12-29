import { Tooltip } from 'antd';
import type { ReactNode } from 'react';

/**
 * A label that is, or holds, an industry acronym (CMDB, SLA, CAB), with the acronym's full meaning
 * in a tooltip. Product owner, 2026-12-14: Urdu keeps such acronyms in Latin letters, which IT
 * staff already know, and explains them in a tooltip (docs/guides/urdu-review.md). `focusable`
 * makes the label a keyboard stop of its own; leave it off inside something that already is one
 * (a menu item, a link), where the tooltip opens on hover and the item's own name is unchanged.
 */
export function Acronym({
  children,
  meaning,
  focusable = false,
}: {
  children: ReactNode;
  meaning: string;
  focusable?: boolean;
}) {
  return (
    <Tooltip title={meaning} trigger={focusable ? ['hover', 'focus'] : 'hover'}>
      <abbr
        tabIndex={focusable ? 0 : undefined}
        style={{ textDecoration: 'none', cursor: 'help' }}
        data-testid="acronym"
      >
        {children}
      </abbr>
    </Tooltip>
  );
}
