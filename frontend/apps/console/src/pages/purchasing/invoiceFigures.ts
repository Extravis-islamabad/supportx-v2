// The figures of the Add invoice form (QA-1223-7/8): what the ticked lines lead one to expect, and
// the number inputs' grouped thousands. Whole cents in BigInt, so nothing drifts the way floats
// do on large amounts.

export interface BilledDraft {
  quantity: number | null | undefined;
  unit_cost: number | null | undefined;
}

const HUNDRED = 100n;

/** A typed amount (two decimals at most, the input's precision) in whole cents. */
function toCents(value: number | null | undefined): bigint {
  if (value == null || !Number.isFinite(value)) return 0n;
  return BigInt(Math.round(value * 100));
}

/** A line's total in cents: quantity × unit price (exact, the price having two decimals). */
export function lineCents(line: BilledDraft): bigint {
  const quantity = line.quantity == null ? 0 : Math.round(line.quantity);
  return toCents(line.unit_cost) * BigInt(quantity);
}

/**
 * What an invoice billing these lines should come to, in cents: the server's own rule
 * (procurement domain/invoices.py `with_tax(billed_total(lines), tax_rate)`): each line to the
 * cent, summed, plus the order's tax on the sum rounded half up to the cent. The rate is a
 * percent with two decimals (Numeric(5, 2)), so it is taken in hundredths.
 */
export function expectedCents(lines: readonly BilledDraft[], taxRate: string | null): bigint {
  const subtotal = lines.reduce((sum, line) => sum + lineCents(line), 0n);
  const rate = BigInt(Math.round(Number(taxRate ?? 0) * 100)); // 17.5% → 1750
  const tax = (subtotal * rate + 5000n) / 10000n; // half up; never negative here
  return subtotal + tax;
}

/** Cents as the API's decimal string ("1234.50"), for the money formatter. */
export function centsToAmount(cents: bigint): string {
  const sign = cents < 0n ? '-' : '';
  const whole = cents < 0n ? -cents : cents;
  return `${sign}${String(whole / HUNDRED)}.${String(whole % HUNDRED).padStart(2, '0')}`;
}

/** Arabic-Indic (٠-٩, U+0660) and extended Arabic-Indic (۰-۹, U+06F0) digits as Western ones. */
function westernDigits(text: string): string {
  return text
    .replace(/[\u0660-\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660))
    .replace(/[\u06f0-\u06f9]/g, (d) => String(d.charCodeAt(0) - 0x06f0));
}

/**
 * A number input's formatter and parser with the language's thousands and decimal marks
 * ("12,345.50"), Western digits so the typed figure and the shown one agree. While the person
 * types, their text stays as typed (no caret jumps); grouping shows once they leave the field.
 * The parsed value is a plain decimal string, so the form keeps a plain number. `precision` is the
 * input's, so a price reads "1,250.50" rather than "1,250.5".
 */
export function groupedNumber(
  locale: string,
  precision: number,
): {
  formatter: (
    value: string | number | undefined,
    info: { userTyping: boolean; input: string },
  ) => string;
  parser: (display: string | undefined) => string;
} {
  const parts = new Intl.NumberFormat(`${locale}-u-nu-latn`).formatToParts(12345.6);
  const group = parts.find((p) => p.type === 'group')?.value ?? ',';
  const decimal = parts.find((p) => p.type === 'decimal')?.value ?? '.';
  return {
    formatter: (value, info) => {
      if (info.userTyping) return info.input;
      if (value === undefined || value === '') return '';
      const shown = Number(value);
      if (!Number.isFinite(shown)) return String(value);
      const [whole = '', fraction] = shown.toFixed(precision).split('.');
      const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, group);
      return fraction === undefined ? grouped : `${grouped}${decimal}${fraction}`;
    },
    parser: (display) => {
      if (display === undefined) return '';
      const western = westernDigits(display);
      return western
        .split(group)
        .join('')
        .split(decimal)
        .join('.')
        .replace(/[^\d.-]/g, '');
    },
  };
}
