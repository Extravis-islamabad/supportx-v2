import { useLayoutEffect, useState } from 'react';

/** An element's height, kept current (null until measured, or where ResizeObserver is missing). */
export function useHeight(): [(element: HTMLDivElement | null) => void, number | null] {
  const [height, setHeight] = useState<number | null>(null);
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  useLayoutEffect(() => {
    if (element === null || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      setHeight(Math.round(element.getBoundingClientRect().height));
    });
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, [element]);
  return [setElement, height];
}
