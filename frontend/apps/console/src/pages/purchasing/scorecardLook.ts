import type { VendorScorecardPeriod, VendorScorecardTone } from '@supportx/api-client';
import type { Tone } from '@supportx/ui';

// How a vendor scorecard's measures read (WP-065 B8, D-229): a percentage in its tone (on target
// green, watch amber, below target red; the server decides the tone), "No data" in words when
// nothing was counted, and spend only for readers who may see costs (D-164).

export const PERIODS: readonly VendorScorecardPeriod[] = ['last_90_days', 'this_year', 'last_year'];

const TONES: Record<VendorScorecardTone, Tone> = {
  green: 'success',
  amber: 'warning',
  red: 'error',
};

/** The tag tone of a measure's tone code (none: neutral). */
export function scorecardTone(tone: VendorScorecardTone | null | undefined): Tone {
  return tone == null ? 'default' : TONES[tone];
}

/** "95%" or "94.5%" in the reader's digits; null when there is no data. */
export function formatPercent(locale: string, value: number | null | undefined): string | null {
  if (value == null) return null;
  return new Intl.NumberFormat(locale, { style: 'percent', maximumFractionDigits: 1 }).format(
    value / 100,
  );
}
