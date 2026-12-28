import { describe, expect, it } from 'vitest';

import { licenceEnds } from './licenceEnds';

const t = (key: string) => `<${key}>`;
const day = (d: string) => `day ${d}`;

describe('licenceEnds (VMQA-63)', () => {
  it('shows the end date whenever one is set, whatever the type', () => {
    expect(licenceEnds('2027-03-31', { perpetual: false }, t, day)).toEqual({
      text: 'day 2027-03-31',
      tone: null,
      muted: false,
    });
    expect(licenceEnds('2027-03-31', { perpetual: true }, t, day).text).toBe('day 2027-03-31');
  });

  it('says Perpetual only for a perpetual type', () => {
    expect(licenceEnds(null, { perpetual: true }, t, day)).toEqual({
      text: '<software.licences.perpetual>',
      tone: null,
      muted: false,
    });
  });

  it('warns that a subscription or trial has no end date', () => {
    expect(licenceEnds(null, { perpetual: false }, t, day)).toEqual({
      text: '<software.licences.no_end_date>',
      tone: 'warning',
      muted: false,
    });
  });

  it('claims nothing while the type is unknown', () => {
    expect(licenceEnds(null, undefined, t, day)).toEqual({
      text: '<software.licences.ends_not_set>',
      tone: null,
      muted: true,
    });
  });
});
