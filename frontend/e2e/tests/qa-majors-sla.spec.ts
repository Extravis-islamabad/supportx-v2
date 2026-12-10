import { expect, test } from '@playwright/test';

import { settledBox, signInAs } from './helpers';

/**
 * QA 12-09 Majors in SLA setup (part 1; P1-08 re-checked as P8-05), as regressions: a fixed
 * major must never come back silently. Test names start with the QA report's IDs
 * (2026-12-09-qa/part1-bugs.md, part8-bugs.md).
 *
 * Nothing is saved: the new policy is never saved and the SLA test saves nothing by design.
 */

const LIVE = { timeout: 8_000 };

test("QA P1-07: an escalation level's offset box is wide enough to show its number beside the unit", async ({
  page,
}) => {
  await signInAs(page, 'admin', '/admin/sla/policies');
  await page.getByTestId('sla-policy-add').click();
  await page.getByTestId('sla-level-add-first_response').click();
  const level = page.getByTestId('sla-level-first_response-1');
  const box = level.getByRole('spinbutton', { name: 'How far from the starting point' });
  await box.fill('30');
  await expect(box).toHaveValue('30');

  // A readable box: wider than a few pixels, the number not cut, the unit not over it.
  const input = await settledBox(box);
  expect(input?.width ?? 0, 'the number box width').toBeGreaterThanOrEqual(40);
  expect(
    await box.evaluate((element) => element.scrollWidth <= element.clientWidth + 1),
    'the number fits its box',
  ).toBe(true);
  const unit = level.getByText('business minutes', { exact: true }).first();
  await expect(unit).toBeVisible();
  const suffix = await settledBox(unit);
  if (input !== null && suffix !== null) {
    const overlap =
      Math.min(input.x + input.width, suffix.x + suffix.width) - Math.max(input.x, suffix.x);
    expect(overlap, 'the unit text runs over the number').toBeLessThanOrEqual(1);
  }
});

test.describe('in Pakistan time', () => {
  // The viewer's zone differs from the default calendar's (UTC), as for the QA's desk.
  test.use({ timezoneId: 'Asia/Karachi' });

  test('QA P1-08: the SLA test shows its times in the zone it names, named in words', async ({
    page,
  }) => {
    test.fixme(true, 'QA P1-08: no fix on main yet (re-checked as P8-05)');
    await signInAs(page, 'admin', '/admin/sla/policies');
    await page.getByTestId('sla-test-open').click();
    const drawer = page.getByTestId('sla-test-drawer');
    await drawer.getByTestId('sla-test-run').click();
    const result = drawer.getByTestId('sla-test-result');
    await expect(result).toBeVisible(LIVE);

    // The zone the drawer names ("Times are in Pakistan Standard Time.").
    const note = await drawer
      .getByText(/^Times are in /)
      .first()
      .innerText();
    const named = /^Times are in (.+)\.$/.exec(note.trim())?.[1] ?? '';
    expect(named, 'the drawer names a zone').not.toBe('');

    // Each due time is written in that same zone: one zone, never a bare GMT offset.
    for (const kind of ['first_response', 'resolution'] as const) {
      const target = result.getByTestId(`sla-test-target-${kind}`);
      if ((await target.count()) === 0) continue;
      const line = await target.locator('strong, .ant-typography-strong').first().innerText();
      expect(line, `${kind} names its zone in words`).not.toMatch(/GMT[+-]\d/);
      expect(line, `${kind} is in the zone the drawer names`).toContain(`(${named})`);
    }
  });
});
