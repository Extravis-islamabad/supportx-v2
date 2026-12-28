import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import { AppearanceProvider } from '../AppearanceProvider';
import { useDateTime, useDayFormat } from './format';

// REQ-RPT-008 AC1: a widget's "as of" is the time alone today, never cut from a formatted text.

function formatterIn(locale: 'en' | 'ar' | 'ur') {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <AppearanceProvider initialLocale={locale}>{children}</AppearanceProvider>
    </QueryClientProvider>
  );
  return renderHook(() => useDateTime(), { wrapper }).result.current;
}

describe('formatTime and isToday', () => {
  const now = Date.parse('2026-12-07T15:00:00Z');

  it('English, medium dates ("7 Dec 2026, 10:42"): the time alone, never the year', () => {
    const dates = formatterIn('en');
    const iso = '2026-12-07T10:42:00Z';
    expect(dates.isToday(iso, Date.parse(iso))).toBe(true); // the same instant: today in any zone
    expect(dates.formatTime(iso)).toMatch(/^\d{2}:\d{2}$/);
    expect(dates.formatTime(iso)).not.toContain('2026');
    expect(dates.isToday('2026-12-05T10:42:00Z', now)).toBe(false);
    expect(dates.isToday(null, now)).toBe(false);
  });

  it('Arabic: the time alone, in the chosen digits, with no date or Arabic comma in it', () => {
    const dates = formatterIn('ar');
    const time = dates.formatTime('2026-12-07T10:42:00Z');
    expect(time).not.toContain('،');
    expect(time).not.toContain('2026');
    expect(time).not.toBe('');
    expect(dates.isToday('2026-12-05T10:42:00Z', now)).toBe(false);
  });
});

// QA 12-12: Arabic and Urdu join a day and its time with the Arabic comma, never a Latin one.
describe('the day and time joiner', () => {
  it('is the Arabic comma in Arabic and Urdu, a comma elsewhere', () => {
    const iso = '2026-12-12T18:43:00Z';
    const arabic = formatterIn('ar').format(iso);
    expect(arabic).toContain('\u060C ');
    expect(arabic).not.toContain(', ');
    expect(formatterIn('ur').format(iso)).toContain('\u060C ');
    expect(formatterIn('en').format(iso)).toContain(', ');
  });
});

describe('useDayFormat (no session)', () => {
  it('writes a day exactly as useDateTime().formatDay does, in English and Arabic', () => {
    for (const locale of ['en', 'ar'] as const) {
      const client = new QueryClient();
      const wrapper = ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>
          <AppearanceProvider initialLocale={locale}>{children}</AppearanceProvider>
        </QueryClientProvider>
      );
      const both = renderHook(() => ({ day: useDayFormat(), dates: useDateTime() }), { wrapper })
        .result.current;
      expect(both.day('2026-12-18')).toBe(both.dates.formatDay('2026-12-18'));
      expect(both.day(null)).toBe('');
    }
  });
});
