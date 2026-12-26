import { describe, expect, it } from 'vitest';

import { moneyAmount } from './names';

// D-251 rule 2 (lane A's #1112 review): decimals only where the currency uses them in practice.
describe('moneyAmount (D-251)', () => {
  it('writes PKR without decimals, even for a depreciated book value', () => {
    expect(moneyAmount('en', 'PKR', 391720.37)).toBe('391,720');
    expect(moneyAmount('en', 'PKR', 18750000)).toBe('18,750,000');
  });

  it('writes other currencies with exactly two decimals, only when there is a fraction', () => {
    expect(moneyAmount('en', 'USD', 1350.5)).toBe('1,350.50');
    expect(moneyAmount('en', 'USD', 1350)).toBe('1,350');
    expect(moneyAmount('en', 'EUR', 0.1)).toBe('0.10');
  });

  it('never writes decimals for a currency ISO gives none (JPY)', () => {
    expect(moneyAmount('en', 'JPY', 1999.6)).toBe('2,000');
  });

  it('keeps an unknown code readable', () => {
    expect(moneyAmount('en', 'XZZ', 12.5)).toBe('12.50');
    expect(moneyAmount('en', undefined, 12)).toBe('12');
  });
});
