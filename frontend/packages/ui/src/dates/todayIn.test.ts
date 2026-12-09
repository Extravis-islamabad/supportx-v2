import { describe, expect, it } from 'vitest';

import { todayIn } from './time';

// QA P5-11: "today" is the person's own day, never the UTC one.
describe('todayIn', () => {
  it('names the day where the person is', () => {
    const lateEveningUtc = new Date('2026-12-09T22:30:00Z'); // 03:30 on 10 Dec in Karachi
    expect(todayIn('Asia/Karachi', lateEveningUtc)).toBe('2026-12-10');
    expect(todayIn('UTC', lateEveningUtc)).toBe('2026-12-09');
    expect(todayIn('America/New_York', lateEveningUtc)).toBe('2026-12-09');
  });
});
