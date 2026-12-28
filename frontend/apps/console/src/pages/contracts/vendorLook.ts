import dayjs from 'dayjs';

import type { VendorCategory, VendorDocumentType } from '@supportx/api-client';
import type { Tone } from '@supportx/ui';

import { colourTone } from './look';

// Item 34 (VMQA-84 S1): how a vendor category reads, as a contract type does (look.ts).

/** A category's name: a built-in by its label, a tenant's own in the reader's language. */
export function categoryName(
  t: (key: string) => string,
  locale: string,
  category: VendorCategory | undefined,
): string {
  if (category === undefined) return '';
  if (category.built_in) return t(`vendor_category.${category.api_name}`);
  return category.names[locale] ?? category.names.en ?? '';
}

/** A category's palette colour as its tag tone. */
export function categoryTone(category: VendorCategory | undefined): Tone {
  return category === undefined ? 'default' : colourTone(category.colour);
}

// Item 34 S2: a vendor document's types in the picker's order, and how its expiry reads.
export const DOCUMENT_TYPES: readonly VendorDocumentType[] = [
  'trade_licence',
  'tax_registration',
  'insurance',
  'nda',
  'bank_letter',
  'other',
];
const SOON_DAYS = 30; // the server's EXPIRING_DAYS

/** Expired (red), within 30 days (amber), later (neutral); null without an expiry date. */
export function expiryState(
  expiresOn: string | null,
  today = dayjs(),
): { tone: Tone; key: 'expired' | 'expires_soon' | 'valid' } | null {
  if (expiresOn === null) return null;
  const days = dayjs(expiresOn).startOf('day').diff(today.startOf('day'), 'day');
  if (days < 0) return { tone: 'error', key: 'expired' };
  if (days <= SOON_DAYS) return { tone: 'warning', key: 'expires_soon' };
  return { tone: 'default', key: 'valid' };
}
