import type { VendorCategory } from '@supportx/api-client';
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
