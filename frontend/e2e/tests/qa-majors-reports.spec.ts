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

/**
 * Choose `text` in the Ant Design select with this test ID. Its list is virtual (only the rows in
 * view are in the page), so it scrolls until the option is there: "Created" was below the first
 * rows of the grouping list and never appeared (#889's first run).
 */
async function choose(page: Page, testId: string, text: string): Promise<void> {
  const select = page.getByTestId(testId);
  await select.click();
  // This select's own dropdown, picked by the id its combobox names (aria-controls); another's
  // (the first grouping's also offers "Priority") must never answer for it (#889's second run).
  const listId = await select.getByRole('combobox').getAttribute('aria-controls');
  if (listId === null) throw new Error(`${testId} names no list`);
  const list = page
    .locator('.ant-select-dropdown')
    .filter({ has: page.locator(`[id="${listId}"]`) });
  // The visible row antd draws (its title is the label), never the hidden accessibility listbox
  // the id points to, whose zero-size options hold only the active row and its neighbours (lane C).
  const option = list.locator(`.ant-select-item-option[title="${text}"]`).first();
  await expect(list).toBeVisible(LIVE);
  for (let step = 0; step < 30 && (await option.count()) === 0; step += 1) {
    await list.locator('.rc-virtual-list-holder').evaluate((holder) => {
      holder.scrollTop += 120;
    });
  }
  // Bounded, and said in words (lane C): never a silent wait on the click.
  if ((await option.count()) === 0) throw new Error(`no option "${text}" in ${testId}'s list`);
  await option.click();
}

interface Drawn {
  text: string;
  /** The font size it was drawn at, in px: the gauge's value is the largest text it draws. */
  px: number;
}

/**
 * The texts ECharts draws on its canvas (the gauge's name and number exist nowhere else on the
 * page), each with its font size: every fillText is recorded, from the first script on.
 */
async function recordCanvasText(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const drawn: { text: string; px: number }[] = [];
    (window as unknown as { __drawn: typeof drawn }).__drawn = drawn;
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
      drawn.push({ text, px: Number(/(\d+(?:\.\d+)?)px/.exec(this.font)?.[1] ?? 0) });
      if (maxWidth === undefined) original.call(this, text, x, y);
      else original.call(this, text, x, y, maxWidth);
    };
  });
}

async function drawn(page: Page): Promise<Drawn[]> {
  return page.evaluate(() => [...(window as unknown as { __drawn: Drawn[] }).__drawn]);
}

/** Digits only: "1,064", "1٬064" and 1064 compare the same. */
const digits = (text: string): string => text.replace(/\D/g, '');

test("QA P7-03: a Gauge never shows the grand total under one priority's name", async ({
  page,
}) => {
  // Off for now (the coordinator, 2026-12-11): its live run never captured the two-grouping
  // report run it waits for, though the server answers that run with 200 in 0.04 s (a lane A
  // probe, the same definition, doughnut or gauge), so the gap is in this test's capture on the
  // page, not the product. The fix itself is covered by gauge.test.ts. Follow-up (lane A, top of
  // 12-11): run it in a real browser on a throwaway stack, fix the capture, switch it on.
  test.fixme(true, 'QA P7-03: the page-side capture of the run is being checked in a browser');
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
    (window as unknown as { __drawn: Drawn[] }).__drawn.length = 0;
  });
  await choose(page, 'report-chart-type', 'Gauge');
  await expect.poll(async () => (await drawn(page)).length, LIVE).toBeGreaterThan(0);
  // ECharts draws on the next frames: let it finish.
  await page.waitForTimeout(1_000);

  const run = result as RunResult | null;
  if (run === null) throw new Error('no report result');
  const texts = await drawn(page);
  // Named by what it counts, never by one priority (the bug: "P3 – Medium" over the total).
  expect(
    texts.filter((t) => /^P[1-4] – /.test(t.text)).map((t) => t.text),
    'no priority names the gauge',
  ).toEqual([]);
  // Its value is its largest text (the ticks and the name are smaller): only that is compared,
  // digits only, so a total of 1,000 or more matches and a small total cannot pass on a tick.
  const value = texts.reduce<Drawn | undefined>(
    (big, t) => (big && big.px >= t.px ? big : t),
    undefined,
  );
  expect(digits(value?.text ?? ''), 'the gauge shows the total').toBe(
    digits(String(run.totals[0] ?? 0)),
  );
});

test('QA P8-08: a built-in survey report opens as shipped, and Reset returns to it', async ({
  page,
}) => {
  // Signed in once: a second sign-in finds the session and never reaches Keycloak (#889's first
  // run failed there on the second report).
  await signInAs(page, 'admin', '/reports');
  for (const report of ['survey_response_rate', 'survey_responses_by_level']) {
    await page.goto(`/reports/builtin/${report}`);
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
