import { mkdirSync, writeFileSync } from 'node:fs';

import { expect, test, type Page } from '@playwright/test';

import { signIn } from './helpers';
import { chart, sample, type Sample } from './leakMetrics';

// The SPA soak (the coordinator and lane C, 29 Dec): a support agent keeps one console tab open
// all day, which the visual matrix never does (each of its shots is a fresh document). One tab,
// signed in, the same round of in-app route changes again and again with no reload: incidents,
// records, dashboards (ECharts), the CMDB map, reports and back home. After each round (about 25
// changes) a forced GC, then the heap, DOM nodes, listeners and the API's answer times. If the
// heap after GC keeps growing round after round, `leak_suspected` is set (a finding for a new
// QA-BID ticket; never a failure: only a crash of the spec turns the job red).
//
// Run by the "Visual matrix" workflow's soak job (VISUAL_SOAK=1); skipped everywhere else.

const RUN = process.env.VISUAL_SOAK === '1';
const OUT = process.env.VISUAL_OUT ?? 'visual-matrix';
const SHOWCASE_PASSWORD = process.env.SUPPORTX_SHOWCASE_PASSWORD ?? '';
const ROUNDS = Number(process.env.VISUAL_SOAK_ROUNDS ?? 8);
// A round's first load fetches each screen's code once: round 2 is the baseline.
const BASELINE_ROUND = 2;
// A leak, when the heap after GC is this much above the baseline at the end and rose in each of
// the last three rounds (noise from one round never counts).
const GROWTH_MB = 10;
const GROWTH_SHARE = 0.15;
// failed[] keeps this many lines (each at most FAILED_CHARS), with the full count beside it.
const FAILED_KEPT = 50;
const FAILED_CHARS = 200;

interface Round {
  round: number;
  /** Each change's time to a settled page, ms. */
  change_ms: number[];
  sample: Sample;
}

/**
 * A route as it is written down: each record's ID replaced by its kind (`/incidents/:incident`).
 * The repo and its CI artifacts are public, so soak.json and the log carry numbers and route
 * names only, never a record's ID or anything read from a page.
 */
function named(path: string, r: Record<string, string | undefined>): string {
  return Object.entries(r).reduce(
    (out, [kind, id]) => (id === undefined || id === '' ? out : out.split(id).join(`:${kind}`)),
    path,
  );
}

/** Some records to open, read through the API (nothing is created). */
async function records(page: Page): Promise<Record<string, string | undefined>> {
  const first = async (url: string, key: 'id' | 'ref' = 'id') => {
    const response = await page.request.get(url);
    if (!response.ok()) return undefined;
    const body = (await response.json()) as unknown;
    const items = Array.isArray(body) ? body : ((body as { items?: unknown[] }).items ?? []);
    return (items[0] as Record<string, string> | undefined)?.[key];
  };
  return {
    incident: await first('/api/v1/incidents?limit=1'),
    request: await first('/api/v1/service-requests?limit=1'),
    asset: await first('/api/v1/assets?limit=1'),
    ci: await first('/api/v1/cmdb/cis?limit=1'),
    dashboard: await first('/api/v1/dashboards', 'ref'),
  };
}

/** One round: list → record → back, across the modules, ending at home every time. */
function round(r: Record<string, string | undefined>): string[] {
  const maybe = (id: string | undefined, path: (id: string) => string) =>
    id === undefined ? [] : [path(id)];
  return [
    '/incidents',
    ...maybe(r.incident, (id) => `/incidents/${id}`),
    '/incidents',
    '/requests',
    ...maybe(r.request, (id) => `/requests/${id}`),
    '/problems',
    '/changes/calendar',
    '/my-tasks',
    '/knowledge',
    '/dashboards',
    ...maybe(r.dashboard, (ref) => `/dashboards/${ref}`),
    '/',
    '/assets',
    ...maybe(r.asset, (id) => `/assets/${id}`),
    '/assets/consumables',
    '/cmdb',
    ...maybe(r.ci, (id) => `/cmdb/${id}`),
    ...maybe(r.ci, (id) => `/cmdb/${id}?tab=map`),
    '/cmdb/views',
    '/reports',
    '/reports/builtin/incidents_open_by_priority',
    '/releases',
    '/admin/incidents',
    '/incidents',
    '/',
  ];
}

/**
 * An in-app route change, as a link would make it: a history entry and a popstate the router
 * follows, never a new document. Resolves once the page has settled.
 */
async function go(page: Page, path: string): Promise<number> {
  const started = Date.now();
  await page.evaluate((to) => {
    const index = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    window.history.pushState(
      { usr: null, key: Math.random().toString(36).slice(2, 10), idx: index + 1 },
      '',
      to,
    );
    window.dispatchEvent(new PopStateEvent('popstate', { state: window.history.state as unknown }));
  }, path);
  await page
    .locator('main')
    .first()
    .waitFor({ timeout: 15_000 })
    .catch(() => undefined);
  await page.waitForLoadState('networkidle', { timeout: 10_000 }).catch(() => undefined);
  await page.waitForTimeout(300);
  // The router must have followed: if it ever ignored the synthetic change, every change would
  // "succeed" on the same page and the soak would measure nothing, a false "no leak" (lane B).
  // A screen may go one level deeper on its own (a settings page opening its first section) or
  // add to the query, so the target's path is a prefix and its query items must be there.
  const want = new URL(path, page.url());
  const now = new URL(page.url());
  // Home ("/") is compared exactly: every path starts with it (lane B's #1159 review).
  const followed =
    (now.pathname === want.pathname ||
      (want.pathname !== '/' && now.pathname.startsWith(`${want.pathname.replace(/\/$/, '')}/`))) &&
    [...want.searchParams].every(([key, value]) => now.searchParams.get(key) === value);
  if (!followed) {
    const error = new Error('route not followed');
    error.name = 'RouteNotFollowed';
    throw error;
  }
  return Date.now() - started;
}

/** Whether the heap after GC kept growing: above the baseline by both margins, rising at the end. */
function leakSuspected(rounds: readonly Round[]): boolean {
  const heap = rounds.map((r) => r.sample.heap_mb);
  const base = heap[BASELINE_ROUND - 1];
  const last = heap.at(-1);
  if (base == null || last == null || heap.length < BASELINE_ROUND + 3) return false;
  const tail = heap.slice(-4);
  const rising = tail.every((v, i) => i === 0 || (v != null && (tail[i - 1] ?? 0) < v));
  return rising && last - base > GROWTH_MB && last - base > base * GROWTH_SHARE;
}

test.skip(!RUN, 'the SPA soak runs in the Visual matrix workflow (VISUAL_SOAK=1)');

test('SPA soak: one console tab, the same rounds of route changes, heap after GC', async ({
  browser,
  page,
}) => {
  test.setTimeout(60 * 60_000);
  mkdirSync(OUT, { recursive: true });
  expect(SHOWCASE_PASSWORD, 'SUPPORTX_SHOWCASE_PASSWORD').not.toBe('');
  await page.setViewportSize({ width: 1440, height: 900 });
  await signIn(page, 'admin@showcase.test', SHOWCASE_PASSWORD, '/');
  const ids = await records(page);
  const routes = round(ids);
  // A mark on this document: still there at the end proves no change reloaded the page.
  await page.evaluate(() => {
    (window as { soakMark?: boolean }).soakMark = true;
  });
  const startedAt = Date.now();
  const start = await sample(browser, page, 0, startedAt, {
    gc: true,
    list: '/api/v1/incidents?limit=25',
  });
  const rounds: Round[] = [];
  const failed: string[] = [];
  let failures = 0;
  let changes = 0;

  const write = (done: boolean) => {
    const suspected = leakSuspected(rounds);
    const base = rounds[BASELINE_ROUND - 1]?.sample;
    const last = rounds.at(-1)?.sample;
    writeFileSync(
      `${OUT}/soak.json`,
      JSON.stringify(
        {
          done,
          routes: routes.map((path) => named(path, ids)),
          rounds_planned: ROUNDS,
          changes,
          failures,
          failed,
          start,
          rounds,
          verdict: {
            leak_suspected: suspected,
            baseline_round: BASELINE_ROUND,
            heap_growth_mb:
              base?.heap_mb != null && last?.heap_mb != null
                ? Math.round((last.heap_mb - base.heap_mb) * 10) / 10
                : null,
            nodes_growth:
              base?.nodes != null && last?.nodes != null ? last.nodes - base.nodes : null,
            listeners_growth:
              base?.listeners != null && last?.listeners != null
                ? last.listeners - base.listeners
                : null,
            ready_ms: [start.ready_ms, last?.ready_ms ?? null],
            list_ms: [start.list_ms, last?.list_ms ?? null],
          },
        },
        null,
        2,
      ),
    );
    const samples = [start, ...rounds.map((r) => r.sample)];
    writeFileSync(`${OUT}/soak-heap.svg`, chart(samples, 'heap_mb', 'JS heap after GC (MB)'));
    writeFileSync(`${OUT}/soak-nodes.svg`, chart(samples, 'nodes', 'DOM nodes after GC'));
  };

  for (let n = 1; n <= ROUNDS; n += 1) {
    const change_ms: number[] = [];
    for (const path of routes) {
      try {
        change_ms.push(await go(page, path));
      } catch (error) {
        // A screen that breaks is a finding; the soak goes on.
        // The route's name and the error's kind only (its message can name the page's URL).
        failures += 1;
        if (failed.length < FAILED_KEPT)
          failed.push(
            `round ${String(n)} ${named(path, ids)}: ${error instanceof Error ? error.name : 'error'}`.slice(
              0,
              FAILED_CHARS,
            ),
          );
      }
      changes += 1;
    }
    const after = await sample(browser, page, changes, startedAt, {
      gc: true,
      list: '/api/v1/incidents?limit=25',
    });
    rounds.push({ round: n, change_ms, sample: after });
    const mean = change_ms.reduce((a, b) => a + b, 0) / Math.max(change_ms.length, 1);
    console.log(
      `spa-soak: round ${String(n)}/${String(ROUNDS)}: heap ${String(after.heap_mb)} MB, ` +
        `${String(after.nodes)} nodes, ${String(after.listeners)} listeners, ` +
        `change ${String(Math.round(mean))} ms, ready ${String(after.ready_ms)} ms`,
    );
    write(false);
  }
  write(true);
  // A soak whose changes mostly failed measured nothing: red, never a quiet "no leak".
  expect(failures, 'route changes that failed or were not followed').toBeLessThan(changes / 2);
  // Still on the console's own document: a reload anywhere would make the soak prove nothing.
  expect(await page.evaluate(() => (window as { soakMark?: boolean }).soakMark)).toBe(true);
});
