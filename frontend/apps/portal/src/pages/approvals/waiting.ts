import type { Tone, useLabel } from '@supportx/ui';

type Translate = ReturnType<typeof useLabel>;

const DAY_MS = 86_400_000;

/**
 * How long an approval has waited, as a tone (Haider's portal pass, 12-15: warning from 2 days,
 * error from 5, the coordinator's defaults shown to Haider in the shots).
 */
export const OLD_AFTER_DAYS = 2;
const LATE_AFTER_DAYS = 5;

export function waitedMs(createdAt: string, now: number): number {
  return Math.max(now - Date.parse(createdAt), 0);
}

export function waitingTone(ms: number): Tone {
  if (ms >= LATE_AFTER_DAYS * DAY_MS) return 'error';
  if (ms >= OLD_AFTER_DAYS * DAY_MS) return 'warning';
  return 'default';
}

export function isOld(ms: number): boolean {
  return ms >= OLD_AFTER_DAYS * DAY_MS;
}

/**
 * A span of wall time in words ("2 d 3 h", "4 h 10 min", "25 min"), with the same label keys
 * as the console's SLA times (apps/console/src/pages/incidents/slaWords.ts), so both read alike.
 */
export function spanWords(t: Translate, ms: number): string {
  const minutes = Math.max(Math.floor(ms / 60_000), 0);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  if (days > 0) return t('incidents.sla.span_days', { days, hours });
  if (hours > 0) return t('incidents.sla.span_hours', { hours, minutes: minutes % 60 });
  return t('incidents.sla.span_minutes', { minutes });
}
