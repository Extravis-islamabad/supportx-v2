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

/** An asset relationship's kinds (the server's RELATIONSHIP_KINDS), in the picker's order. */
export const LINK_KINDS = ['connected_to', 'depends_on', 'runs_on', 'backs_up'] as const;

export interface HistoryChange {
  field: string;
  old?: unknown;
  new?: unknown;
  old_name?: string | null;
  new_name?: string | null;
  hidden?: boolean;
  /** A money change: the currency each side was in, when the page knows it (never guessed). */
  old_currency?: string | null;
  new_currency?: string | null;
}

export interface LineWords {
  /** The field's label ("Location"). */
  field: (name: string) => string;
  /** A label by key, with values. */
  t: (key: string, values?: Record<string, string>) => string;
  /** A calendar day as the app writes it. */
  day: (iso: string) => string;
  /** An amount as the app writes it (the currency, when known, is put before it). */
  amount: (value: number) => string;
  /** A relationship kind as read from this asset's end ("Runs on" / "Runs"); undefined if unknown. */
  linkKind: (kind: string, end: 'out' | 'in') => string | undefined;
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
  currency?: string | null,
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
    if (!Number.isFinite(number)) return null;
    // "USD 1,450.00 → PKR 406,000.00": a currency change never reads as a price rise.
    return currency ? `${currency} ${words.amount(number)}` : words.amount(number);
  }
  if (change.field === 'depreciation_method') return words.t(`asset_depreciation.${text}`);
  if (TEXTS.has(change.field)) return text;
  return null;
}

/**
 * A relationship line (service/relationships.py: `<kind>:out|in:<asset id>`): "Relationship
 * added: Runs on SX-LAP-002". The far asset by name only when the reader may see it (the server
 * names it), else "another asset"; an older line, made before the end was recorded, without kind.
 */
function relationshipLine(change: HistoryChange, words: LineWords): string {
  const added = present(change.new);
  const raw = added ? change.new : change.old;
  const value = typeof raw === 'string' ? raw : '';
  const name = added ? change.new_name : change.old_name;
  const asset = isolate(name ?? words.t('assets.history.another_asset'));
  const parts = value.split(':');
  const end = parts.length === 3 && (parts[1] === 'out' || parts[1] === 'in') ? parts[1] : null;
  const link = end === null ? undefined : words.linkKind(parts[0] ?? '', end);
  const key = added ? 'link_added' : 'link_removed';
  return link === undefined
    ? words.t(`assets.history.${key}_plain`, { asset })
    : words.t(`assets.history.${key}`, { link, asset });
}

// WP-065 B9 (D-232): a disposal request's step, keyed on its new status (lane C's wording);
// "again" when the asset had an earlier request. An unknown status: a plain "changed", never
// the code.
const DISPOSAL_STEPS = new Set([
  'pending',
  'approved',
  'rejected',
  'withdrawn',
  'voided',
  'completed',
]);

function disposalRequestLine(change: HistoryChange, words: LineWords): string {
  const status = typeof change.new === 'string' ? change.new : '';
  if (!DISPOSAL_STEPS.has(status)) return words.t('assets.history.disposal_request.changed');
  if (status === 'pending' && present(change.old)) {
    return words.t('assets.history.disposal_request.pending_again');
  }
  return words.t(`assets.history.disposal_request.${status}`);
}

// D-257: the data-wipe record (`data_wipe`: its method before and after) and, at disposal, the
// record used (`data_wipe_check`: its method; none is written without a record). The method in
// words, isolated; an unknown code reads as a plain "changed", never the code.
export const WIPE_METHODS = new Set([
  'overwrite',
  'cryptographic_erase',
  'degauss',
  'physical_destruction',
  'vendor_service',
  'other',
]);

function wipeMethod(value: unknown, words: LineWords): string | null {
  return typeof value === 'string' && WIPE_METHODS.has(value)
    ? isolate(words.t(`asset_wipe_method.${value}`))
    : null;
}

function dataWipeLine(change: HistoryChange, words: LineWords): string {
  const method = wipeMethod(change.new, words);
  if (change.field === 'data_wipe_check') {
    return method === null
      ? words.t('assets.history.data_wipe.changed')
      : words.t('assets.history.data_wipe_check.recorded', { method });
  }
  if (!present(change.new)) return words.t('assets.history.data_wipe.removed');
  if (!present(change.old) && method !== null) {
    return words.t('assets.history.data_wipe.recorded', { method });
  }
  return words.t('assets.history.data_wipe.changed');
}

/**
 * "Field: old → new", "Field: set to new", "Field: cleared", or "Field changed" when its values
 * have no words (hidden money, long text, a custom field, anything unknown).
 */
export function historyLine(change: HistoryChange, words: LineWords): string {
  if (change.field === 'relationship') return relationshipLine(change, words);
  if (change.field === 'disposal_request') return disposalRequestLine(change, words);
  if (change.field === 'data_wipe' || change.field === 'data_wipe_check') {
    return dataWipeLine(change, words);
  }
  if (change.field === 'scan') return words.t('assets.history.scan_recorded');
  const label = words.field(change.field);
  if (change.hidden === true || LONG.has(change.field) || change.field.startsWith('custom.')) {
    return words.t('assets.history.changed', { field: label });
  }
  const before = side(change, change.old, change.old_name, words, change.old_currency);
  const after = side(change, change.new, change.new_name, words, change.new_currency);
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
