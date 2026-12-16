import type { useLabel } from '@supportx/ui';
type Translate = ReturnType<typeof useLabel>;

/**
 * "Usually delivered within N working days" from the SLA that would apply (Haider, 2026-11-10).
 * `short` is a card's form, "About N working days", which fits a catalogue card on one line (the
 * coordinator's review: the long sentence wrapped "…3 working / days" at 1440).
 */
export function deliveryText(
  t: Translate,
  delivery: { amount: number; unit: string; around_the_clock: boolean } | null | undefined,
  { short = false }: { short?: boolean } = {},
): string | null {
  if (delivery == null) return null;
  const base = short ? 'portal.catalog.delivery_short' : 'requests.delivery';
  const { amount, unit, around_the_clock: aroundTheClock } = delivery;
  if (unit === 'business_days') return t(`${base}.working_days`, { count: amount });
  // Minutes of an hour or more say hours, rounded up: "about a day" never reads as minutes.
  const hours = unit === 'hours' ? amount : amount >= 60 ? Math.ceil(amount / 60) : null;
  if (hours === null) return t(`${base}.minutes`, { count: amount });
  return t(aroundTheClock ? `${base}.hours` : `${base}.working_hours`, {
    count: hours,
  });
}
