/**
 * One line of an asset's history in words (VMQA-79, BID-009): "Location: Floor 2 → Floor 3".
 *
 * The server keeps each change's old and new value; an ID field also carries its values' names
 * (a person, a department, a site, a group, a vendor, a product, the asset it is fitted to, a
 * cost centre). States and product types are named here from the lists the page already has, in
 * the reader's language. Never an ID or a code on screen (rule 5d): an ID without a name reads
 * "Not shown to you", and empty reads "Not set". Each value is isolated (U+2068 … U+2069), as the
 * actor's name is, so a Latin serial or name never reorders around the arrow in Arabic or Urdu.
 */

export interface HistoryChange {
  field: string;
  old?: unknown;
  new?: unknown;
  old_name?: string | null;
  new_name?: string | null;
  hidden?: boolean;
}

export interface LineWords {
  /** The field's label ("Location"). */
  field: (name: string) => string;
  /** A label by key, with values. */
  t: (key: string, values?: Record<string, string>) => string;
  /** A calendar day as the app writes it. */
  day: (iso: string) => string;
  /** An amount as the app writes it (no currency: the asset's currency is its own line). */
  amount: (value: number) => string;
  /** A state's or a product type's name, in the reader's language; undefined when unknown. */
  stateName: (id: string) => string | undefined;
  typeName: (id: string) => string | undefined;
}

// The fields whose value is an ID the server names (records.py _NAMERS).
const NAMED = new Set([
  'owner_user_id',
  'department_id',
  'site_id',
  'managed_by_group_id',
  'cost_centre_id',
  'vendor_id',
  'product_id',
  'parent_asset_id',
]);
const DAYS = new Set(['acquired_on', 'warranty_expires_on', 'expires_on']);
const AMOUNTS = new Set(['purchase_price', 'purchase_tax', 'salvage_value', 'cost']);
// Shown as plain words: short text and codes a person typed (the tag, a serial, the currency).
const TEXTS = new Set([
  'name',
  'tag',
  'serial_number',
  'barcode',
  'location',
  'gl_code',
  'currency',
  'useful_life_years',
]);
// Long text: only that it changed (a description can be pages long).
const LONG = new Set(['description', 'note']);

// First-strong isolate: the value keeps its own direction inside a right-to-left line.
const isolate = (text: string): string => `\u2068${text}\u2069`;

function present(value: unknown): boolean {
  return value !== null && value !== undefined && value !== '';
}

/** One side of a change in words; null when the field has no readable value form. */
function side(
  change: HistoryChange,
  value: unknown,
  name: string | null | undefined,
  words: LineWords,
): string | null {
  if (!present(value)) return words.t('assets.history.not_set');
  const text = String(value);
  if (NAMED.has(change.field)) return name ?? words.t('assets.history.unnamed');
  if (change.field === 'state_id')
    return words.stateName(text) ?? words.t('assets.history.unnamed');
  if (change.field === 'product_type_id') {
    return words.typeName(text) ?? words.t('assets.history.unnamed');
  }
  if (DAYS.has(change.field)) return words.day(text);
  if (AMOUNTS.has(change.field)) {
    const number = Number(text);
    return Number.isFinite(number) ? words.amount(number) : null;
  }
  if (change.field === 'depreciation_method') return words.t(`asset_depreciation.${text}`);
  if (TEXTS.has(change.field)) return text;
  return null;
}

/**
 * "Field: old → new", "Field: set to new", "Field: cleared", or "Field changed" when its values
 * have no words (hidden money, long text, a custom field, anything unknown).
 */
export function historyLine(change: HistoryChange, words: LineWords): string {
  const label = words.field(change.field);
  if (change.hidden === true || LONG.has(change.field) || change.field.startsWith('custom.')) {
    return words.t('assets.history.changed', { field: label });
  }
  const before = side(change, change.old, change.old_name, words);
  const after = side(change, change.new, change.new_name, words);
  if (before === null || after === null) return words.t('assets.history.changed', { field: label });
  if (!present(change.old)) {
    return words.t('assets.history.set', { field: label, value: isolate(after) });
  }
  if (!present(change.new)) return words.t('assets.history.cleared', { field: label });
  return words.t('assets.history.from_to', {
    field: label,
    from: isolate(before),
    to: isolate(after),
  });
}
