import { describe, expect, it } from 'vitest';

import { currencyOf, moneyText } from './price';

// R5-UX-42: an amount is never shown without its currency.

const NBSP = String.fromCharCode(160);
const plain = (text: string | null) => (text ?? '').split(NBSP).join(' ');

describe('money in the portal', () => {
  it('takes the first currency known: the item, then the request, then none', () => {
    expect(currencyOf(null, 'PKR')).toBe('PKR');
    expect(currencyOf('', undefined, 'USD')).toBe('USD');
    expect(currencyOf('EUR', 'PKR')).toBe('EUR');
    expect(currencyOf(null, undefined)).toBeNull();
  });

  it('an approver sees a PKR estimate with its currency though the item carries none', () => {
    const text = moneyText('350000.00', currencyOf(null, 'PKR'), 'en');
    expect(plain(text)).toMatch(/^PKR\s?350,000(\.00)?$/); // CLDR shows PKR without decimals
    expect(plain(moneyText('12.5', null, 'en'))).toBe('12.50'); // no currency known: no symbol
  });
});
