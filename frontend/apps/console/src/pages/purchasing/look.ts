import type { PurchaseOrder } from '@supportx/api-client';
import type { Tone } from '@supportx/ui';

// How purchase orders read on the list and the record: tags with tone, amounts in the order's
// currency, names never codes or IDs.

const STATUS_TONES: Partial<Record<string, Tone>> = {
  draft: 'default',
  pending_approval: 'warning',
  approved: 'info',
  ordered: 'purple',
  partly_received: 'purple',
  received: 'success',
  invoice_received: 'success', // B5: billed after receiving (PUR-011 AC1)
  closed: 'default',
  canceled: 'default',
};

/** The status tag's tone: waiting amber, approved blue, on order purple, received green. */
export function statusTone(status: PurchaseOrder['status']): Tone {
  return STATUS_TONES[status] ?? 'default';
}

/**
 * An amount in the order's currency ("PKR 350,000"; cents only when there are some). Null when
 * the reader may not see money (D-164: the server leaves it out) or it is not set.
 */
export function formatMoney(
  locale: string,
  currency: string,
  amount: string | null | undefined,
): string | null {
  if (amount == null) return null;
  const value = Number(amount);
  const cents = Number.isInteger(value) ? 0 : 2; // 350,000 or 0.50, never 0.5
  return new Intl.NumberFormat(locale, {
    style: 'currency',
    currency,
    currencyDisplay: 'code',
    minimumFractionDigits: cents,
    maximumFractionDigits: cents,
  }).format(value);
}

/** How a referenced person, vendor, contract or site reads, from the server's names (rule d). */
export function refName(
  t: (key: string) => string,
  order: PurchaseOrder,
  id: string | null | undefined,
): string | null {
  if (id == null) return null;
  const ref = order.names?.[id];
  if (ref === undefined) return t('purchase_order.ref_set');
  if (ref.restricted) return t('layout.restricted_hidden');
  if (ref.gone || ref.label == null) return t('purchase_order.ref_gone');
  return ref.label;
}

/**
 * What a number looks like with these settings (D-234), for the settings page's example: the
 * server's own rule (domain/po_numbers.py), never used to number an order.
 */
export function exampleNumber(
  format: { prefix: string; with_year: boolean; padding: number },
  year: number,
  number: number,
): string {
  const digits = format.padding > 0 ? String(number).padStart(format.padding, '0') : String(number);
  const prefix = format.prefix.trim().toUpperCase() || 'PO';
  return format.with_year ? `${prefix}-${String(year)}-${digits}` : `${prefix}-${digits}`;
}
