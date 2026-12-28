import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import { AppearanceProvider } from '../AppearanceProvider';
import { useSummaryLines } from './summaryLines';

// Lane C's commitment to lane B (12-18): an approval summary's `date` param is a calendar day,
// written as the reader writes dates and never shifted by a time zone.

function linesIn(locale: 'en' | 'ar') {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <AppearanceProvider initialLocale={locale}>{children}</AppearanceProvider>
    </QueryClientProvider>
  );
  return renderHook(() => useSummaryLines(), { wrapper }).result.current;
}

describe('useSummaryLines', () => {
  it('writes a `date` day in the reader format and passes other params as they came', () => {
    const [needed, vendor] = linesIn('en')([
      { key: 'procurement.approval_summary.needed_by', params: { date: '2026-12-18' } },
      { key: 'procurement.approval_summary.vendor', params: { vendor: 'Northwind' } },
    ]);
    expect(needed).toBe('Needed by 18 Dec 2026'); // the day itself, no shift at any zone
    expect(needed).not.toContain('2026-12-18');
    expect(vendor).toBe('Vendor: Northwind');
  });

  it('leaves a `date` that is not a calendar day alone, and an absent list is no lines', () => {
    const lines = linesIn('en');
    expect(
      lines([{ key: 'procurement.approval_summary.needed_by', params: { date: 'soon' } }]),
    ).toEqual(['Needed by soon']);
    expect(lines(undefined)).toEqual([]);
  });

  it('Arabic: the day in Arabic, not the ISO text', () => {
    const [needed] = linesIn('ar')([
      { key: 'procurement.approval_summary.needed_by', params: { date: '2026-12-18' } },
    ]);
    expect(needed).not.toContain('2026-12-18');
    expect(needed).not.toBe('');
  });

  it('a whole-number `count` picks the plural form (lane B)', () => {
    const lines = linesIn('en');
    const [one, many] = lines([
      { key: 'layout.alerts_count', params: { count: '1' } },
      { key: 'layout.alerts_count', params: { count: '4' } },
    ]);
    expect(one).toBe('1 alert');
    expect(many).toBe('4 alerts');
  });
});
