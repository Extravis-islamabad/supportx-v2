import { useAppearance, type DateFormat, type DatePreferences } from '../appearance';
import { useTimeZone } from './time';

export interface DateTimeFormatter {
  /** Absolute date and time in the user's zone and language, e.g. "24 Oct 2026, 14:05". */
  format: (iso: string | null | undefined) => string;
  /** The same to the second, e.g. "24 Oct 2026, 14:05:09" (audit entries, REQ-AUD-003). */
  formatExact: (iso: string | null | undefined) => string;
  /** A calendar day with no time ("2026-11-02" → "2 Nov 2026"); never shifted by a zone. */
  formatDay: (day: string | null | undefined) => string;
  /** A calendar month, e.g. "October 2026". Always the UTC month (audit archives are UTC). */
  formatMonth: (iso: string | null | undefined) => string;
  /** Like `format`, in another zone: a calendar's own zone (SLA-032, QA P1-08), same style. */
  formatIn: (iso: string | null | undefined, zone: string) => string;
  /** The time of day alone, e.g. "14:05" (REQ-RPT-008 "as of" on a widget, when it is today). */
  formatTime: (iso: string | null | undefined) => string;
  /** Whether the instant falls on today in the user's zone (never by splitting a formatted text,
   *  whose separators differ by language: "Dec 7, 2026" in English, "،" in Arabic). */
  isToday: (iso: string | null | undefined, now?: number) => boolean;
  /** The same instant relative to now, e.g. "in 40 minutes" / "3 hours ago". */
  relative: (iso: string | null | undefined, now?: number) => string;
  zone: string;
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['year', 365 * 24 * 3600],
  ['month', 30 * 24 * 3600],
  ['week', 7 * 24 * 3600],
  ['day', 24 * 3600],
  ['hour', 3600],
  ['minute', 60],
  ['second', 1],
];

/**
 * The one date-time formatter (REQ-WI-014): every screen shows instants in the profile time zone
 * (else the browser's) and the UI language, and relative times come from the same instant, so a
 * header countdown and a history line can never disagree.
 */
export function useDateTime(): DateTimeFormatter {
  const zone = useTimeZone();
  const { intlLocale: locale, dates } = useAppearance(); // digits pinned (D-135)
  // The person's (else the organisation's) date and time format (QA10-P3-14): the date part in
  // its order and separator, the time in 24 or 12 hours, digits in the chosen system.
  const numeric = new Intl.DateTimeFormat(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    timeZone: zone,
  });
  const hour12 = dates.timeFormat === '12h';
  const clock = new Intl.DateTimeFormat(locale, {
    hour: '2-digit',
    minute: '2-digit',
    hour12,
    timeZone: zone,
  });
  const clockExact = new Intl.DateTimeFormat(locale, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12,
    timeZone: zone,
  });
  // D-155: unless the person picked a numeric form, the day is written out ("10 Nov 2026"),
  // which no reader takes for 11 October. English uses day-month-year order.
  const mediumLocale = locale.startsWith('en-') ? locale.replace(/^en-/, 'en-GB-') : locale;
  const medium = new Intl.DateTimeFormat(mediumLocale, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: zone,
  });
  const mediumUtc = new Intl.DateTimeFormat(mediumLocale, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  });
  const dayIn = (formatter: Intl.DateTimeFormat, date: Date) =>
    dates.dateFormat === 'medium'
      ? (formatter.resolvedOptions().timeZone === 'UTC' ? mediumUtc : medium).format(date)
      : ordered(formatter.formatToParts(date), dates.dateFormat);
  // The comma between day and time in the reader's script: Arabic and Urdu write "،" (QA 12-12).
  const joiner = dateTimeJoiner(locale);
  const absolute = {
    format: (date: Date) => `${dayIn(numeric, date)}${joiner}${clock.format(date)}`,
  };
  const exact = {
    format: (date: Date) => `${dayIn(numeric, date)}${joiner}${clockExact.format(date)}`,
  };
  const numericUtc = new Intl.DateTimeFormat(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    timeZone: 'UTC',
  });
  const month = new Intl.DateTimeFormat(locale, {
    year: 'numeric',
    month: 'long',
    timeZone: 'UTC',
  });
  const day = { format: (date: Date) => dayIn(numericUtc, date) };
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' });
  const formatIn = (iso: string | null | undefined, other: string) => {
    if (iso == null || iso === '') return '';
    const date = new Date(iso);
    const options = { timeZone: other } as const;
    const day =
      dates.dateFormat === 'medium'
        ? new Intl.DateTimeFormat(mediumLocale, {
            year: 'numeric',
            month: 'short',
            day: 'numeric',
            ...options,
          }).format(date)
        : ordered(
            new Intl.DateTimeFormat(locale, {
              year: 'numeric',
              month: '2-digit',
              day: '2-digit',
              ...options,
            }).formatToParts(date),
            dates.dateFormat,
          );
    const time = new Intl.DateTimeFormat(locale, {
      hour: '2-digit',
      minute: '2-digit',
      hour12,
      ...options,
    }).format(date);
    return `${day}${joiner}${time}`;
  };
  return {
    formatIn,
    zone,
    format: (iso) => (iso == null || iso === '' ? '' : absolute.format(new Date(iso))),
    formatExact: (iso) => (iso == null || iso === '' ? '' : exact.format(new Date(iso))),
    formatDay: (value) =>
      value == null || value === '' ? '' : day.format(new Date(`${value}T00:00:00Z`)),
    formatMonth: (iso) => (iso == null || iso === '' ? '' : month.format(new Date(iso))),
    formatTime: (iso) => (iso == null || iso === '' ? '' : clock.format(new Date(iso))),
    isToday: (iso, now = Date.now()) =>
      iso != null && iso !== '' && numeric.format(new Date(iso)) === numeric.format(new Date(now)),
    relative: (iso, now = Date.now()) => {
      if (iso == null || iso === '') return '';
      const seconds = Math.round((new Date(iso).getTime() - now) / 1000);
      for (const [unit, size] of UNITS) {
        if (Math.abs(seconds) >= size || unit === 'second') {
          return rtf.format(Math.round(seconds / size), unit);
        }
      }
      return '';
    },
  };
}

/**
 * A calendar day ("2026-12-18") as the reader writes dates, with no time zone and no session: a
 * day is not an instant. The same words as `useDateTime().formatDay`, for pages without sign-in
 * (an approval link), where asking for the session is wrong.
 */
export function useDayFormat(): (value: string | null | undefined) => string {
  const { intlLocale: locale, dates } = useAppearance();
  const mediumLocale = locale.startsWith('en-') ? locale.replace(/^en-/, 'en-GB-') : locale;
  const medium = new Intl.DateTimeFormat(mediumLocale, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  });
  const numeric = new Intl.DateTimeFormat(locale, {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    timeZone: 'UTC',
  });
  return (value) => {
    if (value == null || value === '') return '';
    const date = new Date(`${value}T00:00:00Z`);
    return dates.dateFormat === 'medium'
      ? medium.format(date)
      : ordered(numeric.formatToParts(date), dates.dateFormat);
  };
}

/** A date's day, month and year (in their digits) put in the chosen order with its separator. */
function ordered(parts: Intl.DateTimeFormatPart[], pattern: DateFormat): string {
  const part = (type: 'day' | 'month' | 'year') => parts.find((p) => p.type === type)?.value ?? '';
  const [d, m, y] = [part('day'), part('month'), part('year')];
  switch (pattern) {
    case 'mm/dd/yyyy':
      return `${m}/${d}/${y}`;
    case 'yyyy-mm-dd':
      return `${y}-${m}-${d}`;
    case 'dd.mm.yyyy':
      return `${d}.${m}.${y}`;
    default:
      return `${d}/${m}/${y}`;
  }
}

/** The pickers' dayjs format for the chosen date (and time) format. */
export function pickerFormat(dates: DatePreferences, withTime: boolean): string {
  const day = {
    medium: 'D MMM YYYY',
    'dd/mm/yyyy': 'DD/MM/YYYY',
    'mm/dd/yyyy': 'MM/DD/YYYY',
    'yyyy-mm-dd': 'YYYY-MM-DD',
    'dd.mm.yyyy': 'DD.MM.YYYY',
  }[dates.dateFormat];
  if (!withTime) return day;
  return `${day} ${dates.timeFormat === '12h' ? 'hh:mm A' : 'HH:mm'}`;
}

/** What joins a day and its time: the Arabic comma in Arabic-script languages, else ", ". */
export function dateTimeJoiner(locale: string): string {
  return /^(ar|ur|fa)(-|$)/.test(locale) ? '\u060C ' : ', ';
}
