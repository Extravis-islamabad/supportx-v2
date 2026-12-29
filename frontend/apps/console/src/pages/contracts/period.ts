/**
 * The last day of a period whose end the API gives as exclusive (`period_end`, the day after it).
 * QA-BID-003: shown as is, every period read one day long (a term to 27 Jan showed "to 28 Jan").
 * Worked out in UTC on the date alone, so no time zone or clock change moves it.
 */
export function lastDay(exclusiveEnd: string): string {
  const day = new Date(`${exclusiveEnd}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 1);
  return day.toISOString().slice(0, 10);
}
