import { useAppearance } from '@supportx/ui';

import { formatMoney } from '../purchasing/look';

/**
 * An amount as D-251 writes it: the currency's code, never a symbol ("USD 25", "PKR 350,000"),
 * cents only when there are some (purchasing's `formatMoney`). Without a currency, the number.
 */
export function moneyText(
  locale: string,
  currency: string | null | undefined,
  amount: string,
): string {
  if (currency === null || currency === undefined || currency === '') {
    return new Intl.NumberFormat(locale, { minimumFractionDigits: 2 }).format(Number(amount));
  }
  // Display only: NUMERIC(14, 2) fits a double exactly to the cent; sums are the server's.
  return formatMoney(locale, currency, amount) ?? '';
}

/** Amounts in the tenant's base currency, exactly as the API sends them (strings, no floats). */
export function useMoney(currency: string | null | undefined) {
  const { intlLocale } = useAppearance();
  return (amount: string | null | undefined) =>
    amount === null || amount === undefined ? null : moneyText(intlLocale, currency, amount);
}

/** The empty value of a money figure in the asset pages: a dash, as the purchase card shows. */
export const NO_AMOUNT = '—';

/**
 * The total cost of ownership as shown (lane C's review on #375): a dash, never a blank or a
 * "0.00", while nothing is known: no total, or no purchase cost and no other cost recorded.
 */
export function totalShown(
  money: (amount: string | null | undefined) => string | null,
  figures: { total_cost: string | null; purchase: string | null },
): string {
  const nothing =
    figures.total_cost === null || (figures.purchase === null && Number(figures.total_cost) === 0);
  return nothing ? NO_AMOUNT : (money(figures.total_cost) ?? NO_AMOUNT);
}
