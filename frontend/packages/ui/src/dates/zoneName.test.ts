import { describe, expect, it } from 'vitest';

import { zoneName } from './time';

// QA-2026-11-11 F-10: the time-zone note names the zone in the reader's language.

describe('zoneName', () => {
  it('is the zone’s name in the reader’s language, never its code', () => {
    expect(zoneName('Asia/Karachi', 'en')).not.toBe('Asia/Karachi');
    expect(zoneName('Asia/Karachi', 'en')).toMatch(/Pakistan/);
    const arabic = zoneName('Asia/Karachi', 'ar');
    expect(arabic).not.toBe('Asia/Karachi');
    expect(arabic).toMatch(/[؀-ۿ]/);
  });

  it('names UTC as a zone, never as an offset (QA P8-05)', () => {
    // A UTC calendar was named "GMT+00:00" beside times a Karachi viewer read as Pakistan's.
    for (const zone of ['UTC', 'Etc/UTC', 'Etc/GMT']) {
      expect(zoneName(zone, 'en')).toBe('Coordinated Universal Time');
      expect(zoneName(zone, 'ar')).not.toMatch(/GMT|\+00/);
    }
    expect(zoneName('Europe/London', 'en')).not.toBe('Coordinated Universal Time');
  });

  it('is the code itself when the zone is unknown', () => {
    expect(zoneName('Not/AZone', 'en')).toBe('Not/AZone');
  });
});
