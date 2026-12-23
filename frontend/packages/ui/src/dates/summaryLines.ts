import { useLabel } from '../appearance';
import { useDayFormat } from './format';

/** One line of an approval's inbox summary (ADR-060): a label key and its text params. */
export interface SummaryLine {
  key: string;
  params: Record<string, string>;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/**
 * The words for an approval summary's lines, as the reader writes dates (lane C's commitment to
 * lane B, 12-18). A param named `date` holding a calendar day ("2026-12-18") is written in the
 * reader's date format with no time-zone shift (a day is not an instant); every other param is
 * passed as it came.
 */
export function useSummaryLines(): (lines: readonly SummaryLine[] | null | undefined) => string[] {
  const t = useLabel();
  const formatDay = useDayFormat(); // no session: link pages have none
  return (lines) =>
    (lines ?? []).map(({ key, params }) => {
      const date = params.date;
      return t(
        key,
        date !== undefined && DAY.test(date) ? { ...params, date: formatDay(date) } : params,
      );
    });
}
