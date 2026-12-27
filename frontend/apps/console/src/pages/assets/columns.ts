import type { ListColumn } from '@supportx/api-client';

// The asset list's columns (REQ-AST-047): the spec's default set, the other columns a person may
// add, and the money columns only people with `assets.view_financials` see or pick (D-157 2b; the
// API sends those figures as null to everyone else anyway). A view keeps its columns in the shared
// list-settings store as an ordered `{key, width}` list; an empty list means the default set.

/**
 * The default set, in order: the tag pinned at the start, the state pinned at the end. Exactly the
 * spec's nine (REQ-AST-047); the serial number moved to the chooser (QA 12-14 R4-17).
 */
export const DEFAULT_COLUMNS = [
  'tag',
  'name',
  'user',
  'department',
  'parent',
  'product',
  'type',
  'site',
  'state',
] as const;

/** Columns a person may add to the default set. */
export const OPTIONAL_COLUMNS = [
  // Not in the spec's default set (REQ-AST-047); kept one click away (QA 12-14 R4-17).
  'serial',
  'barcode',
  // BID-005 (0293): where in the site, then anything finer.
  'building',
  'floor',
  'room',
  'location',
  'acquired_on',
  'warranty_expires_on',
  'expires_on',
  'cost_centre',
  'gl_code',
  'loanable',
  'created_at',
  'updated_at',
] as const;

/** Money: only with `assets.view_financials`. */
export const MONEY_COLUMNS = ['purchase_price', 'purchase_tax', 'purchase_total'] as const;

export type AssetColumnKey =
  | (typeof DEFAULT_COLUMNS)[number]
  | (typeof OPTIONAL_COLUMNS)[number]
  | (typeof MONEY_COLUMNS)[number];

/** Always shown and always first: the pinned start column (its place never changes). */
export const FIRST_COLUMN: AssetColumnKey = 'tag';
/** Always shown (it names the asset), though it may move. */
export const REQUIRED_COLUMNS: ReadonlySet<string> = new Set<string>([FIRST_COLUMN, 'name']);
/** The store's own limit (app/shared/list_settings/domain.py MAX_COLUMNS). */
export const MAX_COLUMNS = 40;

const MONEY: ReadonlySet<string> = new Set<string>(MONEY_COLUMNS);

/** Every column this person may show, in the order the chooser offers them. */
export function columnCatalogue(seesMoney: boolean): AssetColumnKey[] {
  return [...DEFAULT_COLUMNS, ...OPTIONAL_COLUMNS, ...(seesMoney ? MONEY_COLUMNS : [])];
}

export const isMoneyColumn = (key: string): boolean => MONEY.has(key);

const defaults = (): ListColumn[] => DEFAULT_COLUMNS.map((key) => ({ key, width: null }));

/**
 * The columns a view shows, from what it keeps: unknown keys (a column removed since) and money
 * the person may not see are dropped; the required columns are put back; the first column leads.
 * Nothing kept (or nothing left) is the default set.
 */
export function shownColumns(
  stored: readonly ListColumn[] | undefined,
  seesMoney: boolean,
): ListColumn[] {
  const allowed = new Set<string>(columnCatalogue(seesMoney));
  const seen = new Set<string>();
  const kept = (stored ?? []).filter((c) => {
    if (!allowed.has(c.key) || seen.has(c.key)) return false;
    seen.add(c.key);
    return true;
  });
  if (kept.length === 0) return defaults();
  for (const key of REQUIRED_COLUMNS) {
    if (!seen.has(key)) kept.push({ key, width: null });
  }
  const first = kept.find((c) => c.key === FIRST_COLUMN);
  const rest = kept.filter((c) => c.key !== FIRST_COLUMN);
  return (first === undefined ? rest : [first, ...rest]).slice(0, MAX_COLUMNS);
}
