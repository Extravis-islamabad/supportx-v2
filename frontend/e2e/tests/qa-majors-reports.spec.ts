import { expect, test, type Page } from '@playwright/test';

import { signInAs } from './helpers';

/**
 * QA 12-09 Majors in reports (parts 7 and 8), as regressions: a fixed major must never come back
 * silently. Test names start with the QA report's IDs (2026-12-09-qa/part7-bugs.md,
 * part8-bugs.md).
 *
 * Read only: the built-in reports are changed on screen and never saved.
 */

const LIVE = { timeout: 10_000 };

interface RunResult {
  rows: { keys: unknown[]; values: (number | null)[] }[];
  totals: (number | null)[];
}

/** Choose `text` in the Ant Design select with this test ID. */
async function choose(page: Page, testId: string, text: string): Promise<void> {
  await page.getByTestId(testId).click();
  await page
    .locator('.ant-select-dropdown:visible:not([class*="-leave"])')
    .getByText(text, { exact: true })
    .first()
    .click();
}

/**
 * The texts ECharts draws on its canvas (the gauge's name and number exist nowhere else on the
 * page): every fillText is recorded, from the first script on.
 */
async function recordCanvasText(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const drawn: string[] = [];
    (window as unknown as { __drawn: string[] }).__drawn = drawn;
    const proto = CanvasRenderingContext2D.prototype;
    // Taken from its descriptor and always called with the context as `this` below.
    const original = Object.getOwnPropertyDescriptor(proto, 'fillText')
      ?.value as CanvasRenderingContext2D['fillText'];
    proto.fillText = function (
      this: CanvasRenderingContext2D,
      text: string,
      x: number,
      y: number,
      maxWidth?: number,
    ) {
      drawn.push(text);
      if (maxWidth === undefined) original.call(this, text, x, y);
      else original.call(this, text, x, y, maxWidth);
    };
  });
}

async function drawn(page: Page): Promise<string[]> {
  return page.evaluate(() => [...(window as unknown as { __drawn: string[] }).__drawn]);
}

test("QA P7-03: a Gauge never shows the grand total under one priority's name @smoke", async ({
  page,
}) => {
  test.fixme(true, 'QA P7-03: no fix on main yet');
  await recordCanvasText(page);
  // The last result of a run with two groupings, as the server answered it.
  let result: RunResult | null = null;
  page.on('response', (response) => {
    if (!response.url().endsWith('/api/v1/reports/run') || !response.ok()) return;
    const body = response.request().postDataJSON() as {
      definition?: { group_by?: unknown[] };
    } | null;
    if ((body?.definition?.group_by?.length ?? 0) < 2) return;
    void response.json().then((json: RunResult) => {
      result = json;
    });
  });

  await signInAs(page, 'admin', '/reports/builtin/incidents_open_by_priority');
  await expect(page.getByTestId('report-result')).toBeVisible(LIVE);
  await choose(page, 'report-group', 'Created');
  await choose(page, 'report-bucket', 'By hour of the day');
  await choose(page, 'report-group-2', 'Priority');
  await expect.poll(() => result !== null, LIVE).toBe(true);
  await page.evaluate(() => {
    (window as unknown as { __drawn: string[] }).__drawn.length = 0;
  });
  await choose(page, 'report-chart-type', 'Gauge');
  await expect.poll(async () => (await drawn(page)).length, LIVE).toBeGreaterThan(0);
  // ECharts draws on the next frames: let it finish.
  await page.waitForTimeout(1_000);

  const run = result as RunResult | null;
  if (run === null) throw new Error('no report result');
  const texts = await drawn(page);
  const total = run.totals[0] ?? 0;
  const priorities = [...new Set(texts.filter((text) => /^P[1-4] – /.test(text)))];
  if (priorities.length === 0) {
    // Labelled with what it counts: then its number is the total.
    expect(texts, 'the gauge shows the total').toContain(String(total));
  } else {
    // Labelled with one priority: then its number is that priority's own count, never the
    // total of every priority.
    expect(priorities, 'one priority named').toHaveLength(1);
    const code = `p${/^P([1-4])/.exec(priorities[0] ?? '')?.[1] ?? ''}`;
    const own = run.rows
      .filter((row) => row.keys[1] === code)
      .reduce((sum, row) => sum + (row.values[0] ?? 0), 0);
    expect(texts, `${priorities[0] ?? ''} shows its own count`).toContain(String(own));
    if (own !== total) expect(texts).not.toContain(String(total));
  }
});

test('QA P8-08: a built-in survey report opens as shipped, and Reset returns to it', async ({
  page,
}) => {
  test.fixme(true, 'QA P8-08: no fix on main yet');
  for (const report of ['survey_response_rate', 'survey_responses_by_level']) {
    await signInAs(page, 'admin', `/reports/builtin/${report}`);
    await expect(page.getByTestId('report-result')).toBeVisible(LIVE);
    // Opened untouched: not "changed from" anything.
    await expect(page.getByTestId('report-modified')).toHaveCount(0);
    const words = page.getByTestId('report-filter-words');
    await expect(words).toBeVisible();
    const shipped = await words.innerText();
    // The period it filters on is the one the report says it shows.
    const main = await page.locator('main').innerText();
    if (/this month/i.test(main)) expect(shipped).not.toMatch(/last month/i);
    if (/last month/i.test(main.replace(shipped, ''))) expect(shipped).not.toMatch(/this month/i);

    // Changed on screen, then Reset: back to the shipped report, banner gone.
    await choose(page, 'report-chart-type', 'Table');
    await expect(page.getByTestId('report-modified')).toBeVisible(LIVE);
    await page.getByTestId('report-reset').click();
    await expect(page.getByTestId('report-modified')).toHaveCount(0, LIVE);
    await expect(words).toHaveText(shipped);
  }
});
