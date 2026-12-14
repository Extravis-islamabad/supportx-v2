import { useLayoutEffect, useState } from 'react';

/**
 * Whether the asset list pins its State column at the end (QA 12-14 R4-17, the coordinator's
 * ruling). Only while the whole table fits its pane: once it is wider, a pinned end column always
 * covers the column scrolled under it at rest (Parent asset at 1470 px), so State then scrolls
 * like the rest and only the tag stays pinned at the start. An unmeasured pane (no
 * ResizeObserver, first render) pins nothing.
 */
export function pinsState({
  key,
  lastKey,
  trash,
  tableWidth,
  paneWidth,
}: {
  key: string;
  lastKey: string | undefined;
  trash: boolean;
  tableWidth: number;
  paneWidth: number | null;
}): boolean {
  if (key !== 'state' || key !== lastKey || trash) return false;
  return paneWidth !== null && tableWidth <= paneWidth;
}

/** The width of the box the table scrolls in, kept current (null until measured). */
export function usePaneWidth(): [(element: HTMLDivElement | null) => void, number | null] {
  const [width, setWidth] = useState<number | null>(null);
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  useLayoutEffect(() => {
    if (element === null || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      setWidth(element.getBoundingClientRect().width);
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, [element]);
  return [setElement, width];
}
