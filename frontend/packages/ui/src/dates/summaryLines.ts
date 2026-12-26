import { useLabel } from '../appearance';
import { useDayFormat } from './format';

/** One line of an approval's inbox summary (ADR-060): a label key and its text params. */
export interface SummaryLine {
  key: string;
  params: Record<string, string>;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;
const WHOLE = /^\d+$/;

/**
 * The words for an approval summary's lines, as the reader writes dates (lane C's commitment to
 * lane B, 12-18). A param named `date` holding a calendar day ("2026-12-18") is written in the
 * reader's date format with no time-zone shift (a day is not an instant). A `count` written as a
 * whole number becomes a number, so the label picks its plural form (lane B's #1059 review: a
 * text "4" never pluralises). Every other param is passed as it came.
 */
export function useSummaryLines(): (lines: readonly SummaryLine[] | null | undefined) => string[] {
  const t = useLabel();
  const formatDay = useDayFormat(); // no session: link pages have none
  return (lines) =>
    (lines ?? []).map(({ key, params }) => {
      const { date, count } = params;
      return t(key, {
        ...params,
        ...(date !== undefined && DAY.test(date) ? { date: formatDay(date) } : {}),
        ...(count !== undefined && WHOLE.test(count) ? { count: Number(count) } : {}),
      });
    });
}
