import { useLayoutEffect, useState } from 'react';

/**
 * The width of the box a table sits in, kept current (null until measured, or where there is no
 * ResizeObserver): what `useColumnWidths`' `fit` shares out (R5-UX-18).
 */
export function usePaneWidth(): [(element: HTMLDivElement | null) => void, number | null] {
  const [width, setWidth] = useState<number | null>(null);
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  useLayoutEffect(() => {
    if (element === null || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      setWidth(Math.floor(element.getBoundingClientRect().width));
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, [element]);
  return [setElement, width];
}
