import { freemem } from 'node:os';

import type { Browser, Page } from '@playwright/test';

// Where a long run's slowdown comes from (the nightly visual matrix, 29 Dec): every shard slowed
// over its run (shard 2 from 7.9 s to 22.1 s a shot, into its 90-minute limit). These samples
// tell the browser (heap, DOM, open pages), the runner and the host from the server (the API's
// own answer times). Read-only: nothing here changes the page or the stack.

/** One sample of a long run. Sizes in MB, times in ms; null where the page could not say. */
export interface Sample {
  /** Shots (matrix) or route changes (soak) so far. */
  count: number;
  at: string;
  /** Seconds since the run started. */
  elapsed_s: number;
  heap_mb: number | null;
  nodes: number | null;
  listeners: number | null;
  documents: number | null;
  /** Pages open in the whole browser: a page never closed shows here. */
  pages: number;
  ready_ms: number | null;
  list_ms: number | null;
  runner_rss_mb: number;
  host_free_mb: number;
}

const MB = 1024 * 1024;

/** The page's JS heap, DOM nodes, listeners and documents (CDP), after a GC when asked. */
async function pageMetrics(page: Page, gc: boolean): Promise<Record<string, number>> {
  const cdp = await page.context().newCDPSession(page);
  try {
    await cdp.send('Performance.enable');
    if (gc) await cdp.send('HeapProfiler.collectGarbage');
    const { metrics } = await cdp.send('Performance.getMetrics');
    return Object.fromEntries(metrics.map((m) => [m.name, m.value]));
  } finally {
    await cdp.detach().catch(() => undefined);
  }
}

/** How long one API call takes end to end, or null when it fails. */
async function timed(page: Page, path: string): Promise<number | null> {
  const started = performance.now();
  try {
    const response = await page.request.get(path, { timeout: 30_000 });
    return response.ok() ? Math.round(performance.now() - started) : null;
  } catch {
    return null;
  }
}

/**
 * One sample: the page's own numbers (a GC first when `gc`), the API's answer time for its
 * readiness and for one list (`list`, a path the signed-in person may read), the runner's memory
 * and the host's free memory.
 */
export async function sample(
  browser: Browser,
  page: Page,
  count: number,
  startedAt: number,
  options: { gc?: boolean; list?: string } = {},
): Promise<Sample> {
  const empty: Record<string, number> = {};
  const metrics = await pageMetrics(page, options.gc === true).catch(() => empty);
  const of = (name: string) => metrics[name] ?? null;
  const heap = of('JSHeapUsedSize');
  return {
    count,
    at: new Date().toISOString(),
    elapsed_s: Math.round((Date.now() - startedAt) / 1000),
    heap_mb: heap === null ? null : Math.round((heap / MB) * 10) / 10,
    nodes: of('Nodes'),
    listeners: of('JSEventListeners'),
    documents: of('Documents'),
    pages: browser.contexts().reduce((n, context) => n + context.pages().length, 0),
    ready_ms: await timed(page, '/api/v1/ready'),
    list_ms: options.list === undefined ? null : await timed(page, options.list),
    runner_rss_mb: Math.round(process.memoryUsage().rss / MB),
    host_free_mb: Math.round(freemem() / MB),
  };
}

/** A small line chart of one sample field as SVG (for the artifact, no library). */
export function chart(samples: readonly Sample[], field: keyof Sample, title: string): string {
  const points = samples
    .map((s) => [s.count, s[field]] as const)
    .filter((p): p is readonly [number, number] => typeof p[1] === 'number');
  const width = 640;
  const height = 220;
  const pad = 36;
  if (points.length === 0) {
    return `<svg xmlns="http://www.w3.org/2000/svg" width="${String(width)}" height="${String(height)}"><text x="10" y="20">${title}: no samples</text></svg>`;
  }
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const [x0, x1] = [Math.min(...xs), Math.max(...xs, Math.min(...xs) + 1)];
  const [y0, y1] = [0, Math.max(...ys) * 1.1 || 1];
  const x = (v: number) => pad + ((v - x0) / (x1 - x0)) * (width - 2 * pad);
  const y = (v: number) => height - pad - ((v - y0) / (y1 - y0)) * (height - 2 * pad);
  const line = points.map(([a, b]) => `${x(a).toFixed(1)},${y(b).toFixed(1)}`).join(' ');
  return [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${String(width)}" height="${String(height)}" font-family="sans-serif" font-size="11">`,
    `<rect width="100%" height="100%" fill="#fff"/>`,
    `<text x="${String(pad)}" y="18" font-size="13">${title}</text>`,
    `<line x1="${String(pad)}" y1="${String(height - pad)}" x2="${String(width - pad)}" y2="${String(height - pad)}" stroke="#999"/>`,
    `<line x1="${String(pad)}" y1="${String(pad)}" x2="${String(pad)}" y2="${String(height - pad)}" stroke="#999"/>`,
    `<text x="4" y="${String(pad + 4)}">${y1.toFixed(0)}</text>`,
    `<text x="4" y="${String(height - pad)}">0</text>`,
    `<text x="${String(pad)}" y="${String(height - 12)}">${String(x0)}</text>`,
    `<text x="${String(width - pad - 20)}" y="${String(height - 12)}">${String(x1)}</text>`,
    `<polyline fill="none" stroke="#1668dc" stroke-width="2" points="${line}"/>`,
    ...points.map(
      ([a, b]) =>
        `<circle cx="${x(a).toFixed(1)}" cy="${y(b).toFixed(1)}" r="2.5" fill="#1668dc"/>`,
    ),
    `</svg>`,
  ].join('');
}
