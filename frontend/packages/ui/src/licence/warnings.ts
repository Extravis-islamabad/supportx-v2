import type { Entitlements } from '@supportx/api-client';

/** REQ-ADM-110: a counted limit warns at 90 % use (9 of 10). */
export const LIMIT_WARNING_SHARE = 0.9;
/** REQ-ADM-110: expiry warns 30, 7 and 1 days ahead; each step shows again once dismissed. */
export const EXPIRY_STEPS = [1, 7, 30] as const;
const DAY_MS = 86_400_000;

export interface LimitWarning {
  key: Entitlements['limits'][number]['key'];
  used: number;
  limit: number;
}

/** Counted limits at or past 90 % use (never unlimited or uncounted ones). */
export function limitWarnings(entitlements: Entitlements): LimitWarning[] {
  return entitlements.limits.flatMap((l) =>
    l.limit !== null &&
    l.limit > 0 &&
    l.used !== null &&
    l.used >= Math.ceil(l.limit * LIMIT_WARNING_SHARE)
      ? [{ key: l.key, used: l.used, limit: l.limit }]
      : [],
  );
}

/** Whole days until the term ends and the expiry step they fall in, or null (none within 30). */
export function expiryWarning(
  entitlements: Entitlements,
  now: number = Date.now(),
): { days: number; step: number } | null {
  const ends = entitlements.term?.expires_at;
  if (!ends || entitlements.state !== 'active') return null;
  const days = Math.max(0, Math.ceil((new Date(ends).getTime() - now) / DAY_MS));
  const step = EXPIRY_STEPS.find((s) => days <= s);
  return step === undefined ? null : { days, step };
}
