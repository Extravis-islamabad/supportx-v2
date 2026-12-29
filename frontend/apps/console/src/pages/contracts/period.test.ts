import { describe, expect, it } from 'vitest';

import { lastDay } from './period';

// QA-BID-003: a period's last day from the API's exclusive end (domain/contract_lines.py window()).
describe('lastDay', () => {
  it.each([
    ['the whole term: contract 29 Dec 2026 to 27 Jan 2027', '2027-01-28', '2027-01-27'],
    ['a month from the 29th', '2027-01-29', '2027-01-28'],
    ['a year from 1 Jan', '2028-01-01', '2027-12-31'],
    ['a month cut short by the contract ending mid-period', '2027-01-16', '2027-01-15'],
    ['across a month end', '2027-03-01', '2027-02-28'],
    ['across a leap day', '2028-03-01', '2028-02-29'],
    ['across a year end', '2027-01-01', '2026-12-31'],
  ])('%s', (_case, exclusive, last) => {
    expect(lastDay(exclusive)).toBe(last);
  });
});
