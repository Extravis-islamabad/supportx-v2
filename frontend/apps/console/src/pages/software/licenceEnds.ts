import type { Tone } from '@supportx/ui';

// VMQA-63: what a licence's "Ends" reads, shared by the licences list and the licence page.
// "Perpetual" only when the licence's type is perpetual; a subscription or trial with no end
// date is missing one, so it says so as a warning instead of claiming it never ends.

/** What the Ends cell shows: plain text (tone null) or a tag in a tone; muted = an empty value
 * (VMQA-60 greys those). */
export interface LicenceEnds {
  text: string;
  tone: Tone | null;
  muted: boolean;
}

export function licenceEnds(
  expiresOn: string | null,
  type: { perpetual: boolean } | undefined,
  t: (key: string) => string,
  formatDay: (day: string) => string,
): LicenceEnds {
  if (expiresOn !== null) return { text: formatDay(expiresOn), tone: null, muted: false };
  if (type === undefined) {
    return { text: t('software.licences.ends_not_set'), tone: null, muted: true };
  }
  if (type.perpetual) return { text: t('software.licences.perpetual'), tone: null, muted: false };
  return { text: t('software.licences.no_end_date'), tone: 'warning', muted: false };
}
