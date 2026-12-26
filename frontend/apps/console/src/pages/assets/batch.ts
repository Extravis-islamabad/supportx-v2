import type {
  AssetBulkAction,
  AssetBulkChanges,
  AssetImport,
  AssetImportMapping,
  AssetImportPreview,
  AssetImportProblem,
} from '@supportx/api-client';
import { en } from '@supportx/labels';
import type { useLabel } from '@supportx/ui';

// The words and shapes of the asset list's bulk jobs, imports and export (WP-049b S4b): plain
// functions, kept apart from the components so each can be tested on its own.

type T = ReturnType<typeof useLabel>;

/** The list's own count stops here (the server's `estimated_total` cap): "more than" beyond. */
export const LIST_TOTAL_CAP = 10_000;

/** What the selection bar offers once every row shown is ticked ("select all N", REQ-AST-051). */
export type SelectAllOffer =
  | { kind: 'none' }
  /** All N can be chosen: one job on the list's filter. */
  | { kind: 'offer'; count: number }
  /** More than the cap match: said, and the link is disabled with the reason. */
  | { kind: 'too_many'; count: number; capped: boolean };

/**
 * Whether to offer every matching asset: only when every row shown is ticked and more match
 * than are shown (the list's total). Over `max` the offer stays, disabled, with the reason.
 */
export function selectAllOffer({
  selected,
  shown,
  total,
  max,
}: {
  selected: number;
  shown: number;
  total: number | undefined;
  max: number;
}): SelectAllOffer {
  if (total === undefined || shown === 0 || selected !== shown || total <= shown) {
    return { kind: 'none' };
  }
  if (total > max) return { kind: 'too_many', count: total, capped: total >= LIST_TOTAL_CAP };
  return { kind: 'offer', count: total };
}

/** A skip's reason in words: the field's message where there is one, else the problem's. */
export function reasonText(
  t: T,
  code: string | null | undefined,
  field: string | null | undefined,
  params: Record<string, unknown> = {},
): string {
  if (code == null) return '';
  const fieldKey = `errors.field.${code}`;
  const plainKey = `errors.${code}`;
  const known = (key: string) => key in en;
  const given = params as Record<string, string | number>;
  if (field != null && field !== 'row' && known(fieldKey)) return t(fieldKey, given);
  if (known(plainKey)) return t(plainKey, given);
  if (known(fieldKey)) return t(fieldKey, given);
  return t('errors.internal_error');
}

/** What the person filled in, as the job's changes (only what they set). */
export function bulkChanges(
  action: AssetBulkAction,
  form: {
    location: string;
    /** BID-005 (0293): where in the site; optional so older callers need not name them. */
    building?: string;
    floor?: string;
    room?: string;
    costCentre: string;
    glCode: string;
    siteId?: string;
    stateId?: string;
    reason: string;
    holderKind: 'none' | 'user' | 'department' | 'location';
    holderId?: string | null;
  },
): AssetBulkChanges | null {
  switch (action) {
    case 'edit': {
      const changes: AssetBulkChanges = {};
      if (form.location.trim() !== '') changes.location = form.location.trim();
      for (const field of ['building', 'floor', 'room'] as const) {
        const value = (form[field] ?? '').trim();
        if (value !== '') changes[field] = value;
      }
      if (form.costCentre.trim() !== '') changes.cost_centre = form.costCentre.trim();
      if (form.glCode.trim() !== '') changes.gl_code = form.glCode.trim();
      if (form.siteId !== undefined) changes.site_id = form.siteId;
      return Object.keys(changes).length === 0 ? null : changes;
    }
    case 'move':
      if (form.stateId === undefined) return null;
      return form.reason.trim() === ''
        ? { to_state_id: form.stateId }
        : { to_state_id: form.stateId, reason: form.reason.trim() };
    case 'assign':
      if (form.holderKind === 'none') return {};
      if (form.holderId == null) return null;
      if (form.holderKind !== 'location') {
        return { holder_kind: form.holderKind, holder_id: form.holderId };
      }
      // BID-011: a location, and where in its site (only what was typed).
      return {
        holder_kind: form.holderKind,
        holder_id: form.holderId,
        ...Object.fromEntries(
          (['building', 'floor', 'room'] as const)
            .map((field) => [field, (form[field] ?? '').trim()] as const)
            .filter(([, value]) => value !== ''),
        ),
      };
    case 'delete':
      return {};
  }
}

/** What a merge moves from the duplicate to the asset kept (REQ-AST-052, R1). */
export interface MergeMoving {
  loans: number;
  bookings: number;
}

/** "1 open loan and 2 bookings will move to the asset you keep", or null when nothing moves. */
export function mergeMovingText(t: T, moving: MergeMoving | undefined): string | null {
  if (moving === undefined) return null;
  const loans = moving.loans > 0 ? t('assets.merge.moving_loans', { count: moving.loans }) : null;
  const bookings =
    moving.bookings > 0 ? t('assets.merge.moving_bookings', { count: moving.bookings }) : null;
  if (loans !== null && bookings !== null) {
    return t('assets.merge.moving_both', { loans, bookings });
  }
  const what = loans ?? bookings;
  return what === null ? null : t('assets.merge.moving', { what });
}

const MERGE_DATES = ['starts_at', 'ends_at'] as const;

/**
 * Why a merge would be refused (the preview's `refusal`, or the merge's 409), in words: the
 * booking or loan in the way, its dates in the person's format. Never a code (rule d).
 */
export function mergeRefusalText(
  t: T,
  refusal: { code: string; params?: Record<string, string> },
  formatDate: (iso: string) => string,
): string {
  const key = `errors.${refusal.code}`;
  if (!(key in en)) return t('errors.bad_request');
  const params: Record<string, string> = { ...refusal.params };
  for (const name of MERGE_DATES) {
    const value = params[name];
    if (value !== undefined && value !== '') params[name] = formatDate(value);
  }
  return t(key, params);
}

// File format names and the row cap, sent as values so labels isolate them (the people import's
// rule: "UTF-8" typed into a right-to-left sentence would read "8-UTF").
export const WORDS = {
  csv: 'CSV (UTF-8)',
  xlsx: '.xlsx',
  utf8: 'UTF-8',
  max_rows: '20,000',
  max_mb: '25',
};

const BOM = String.fromCharCode(0xfeff); // Excel reads the file as UTF-8 with it

/** A column's name in words (never its code). */
export function columnText(t: T, field: string | null | undefined): string {
  if (field == null || field === 'row') return t('assets.import.whole_row');
  const key = `asset_import_column.${field}`;
  return key in en ? t(key) : t('assets.import.whole_row');
}

/**
 * A problem's column: in a mapped import the file's own heading there, or "Column N" when that
 * heading is blank; else the field in words.
 */
export function problemColumn(t: T, problem: AssetImportProblem): string {
  if (problem.heading != null) return problem.heading;
  if (problem.column != null) return t('assets.import.column_n', { n: problem.column });
  return columnText(t, problem.field);
}

const plain = (text: string) =>
  text.trim().toLocaleLowerCase().replaceAll('_', ' ').split(/\s+/).filter(Boolean).join(' ');

/**
 * The "match columns" step's start (REQ-AST-053), one field per file column by position: the
 * server's suggestion, and a column it left open whose heading reads as a field's name in any
 * of the UI's languages (`names`), once per field. Every other column starts as "Don't import"
 * ('').
 */
export function initialMapping(
  preview: AssetImportPreview,
  names: (field: string) => string[],
): AssetImportMapping {
  const taken = new Set(preview.suggested.filter((field) => field !== ''));
  return preview.headings.map((heading, index) => {
    const suggested = preview.suggested[index] ?? '';
    if (suggested !== '' || heading.trim() === '') return suggested;
    const wanted = plain(heading);
    const found = preview.fields.find(
      (field) => !taken.has(field) && names(field).some((name) => plain(name) === wanted),
    );
    if (found !== undefined) taken.add(found);
    return found ?? '';
  });
}

/** A field chosen for one column: any other column that had it goes back to "Don't import". */
export function chooseField(
  mapping: AssetImportMapping,
  index: number,
  field: string,
): AssetImportMapping {
  return mapping.map((current, i) =>
    i === index ? field : field !== '' && current === field ? '' : current,
  );
}

/** The required fields no column is matched to yet (they block the next step). */
export function missingRequired(preview: AssetImportPreview, mapping: AssetImportMapping) {
  const used = new Set(mapping);
  return preview.required.filter((field) => !used.has(field));
}

/** Why the whole file was refused, in words. */
export function failureText(t: T, job: AssetImport): string {
  const code = job.failure ?? 'unexpected';
  const key = `asset_import_failure.${code}`;
  const detail = job.failure_detail ?? '';
  return key in en
    ? t(key, { ...WORDS, detail, column: columnText(t, detail) })
    : t('asset_import_failure.unexpected');
}

/** The rows with problems as a CSV file in the person's language (the error file, AC1). */
export function problemsCsv(t: T, problems: AssetImportProblem[]): string {
  const quote = (value: string) => `"${value.replaceAll('"', '""')}"`;
  const lines = [
    [t('assets.import.row'), t('assets.import.column'), t('assets.import.problem')].map(quote),
    ...problems.map((p) =>
      [String(p.row ?? ''), problemColumn(t, p), reasonText(t, p.code, p.field)].map(quote),
    ),
  ];
  return `${BOM}${lines.map((cells) => cells.join(',')).join('\r\n')}\r\n`;
}

export const EXPORT_COLUMNS = [
  'tag',
  'name',
  'product_id',
  'product_type_id',
  'state_id',
  'site_id',
  // BID-005 (0293): where in the site, then anything finer.
  'building',
  'floor',
  'room',
  'location',
  'serial_number',
  'vendor_id',
  'acquired_on',
  'warranty_expires_on',
  'cost_centre',
  'gl_code',
];
export const MONEY_COLUMNS = ['purchase_price', 'purchase_tax', 'book_value', 'total_cost'];

/** The most columns a report export takes (the server's MAX_COLUMNS, analytics definition.py). */
export const EXPORT_MAX_COLUMNS = 40;

/** The export's columns, and the custom fields that did not fit (REQ-AST-004 AC3). */
export interface ExportColumns {
  columns: string[];
  /** Keys of the custom fields left out to stay within EXPORT_MAX_COLUMNS, in order. */
  leftOut: string[];
}

/**
 * The export's columns for this person: money only with the right to see it, then the live
 * custom fields (`customKeys`, in display order) as `custom.<key>`, as many as fit.
 */
export function exportColumns(
  seesMoney: boolean,
  customKeys: readonly string[] = [],
): ExportColumns {
  const own = seesMoney ? [...EXPORT_COLUMNS, ...MONEY_COLUMNS] : [...EXPORT_COLUMNS];
  const room = Math.max(0, EXPORT_MAX_COLUMNS - own.length);
  return {
    columns: [...own, ...customKeys.slice(0, room).map((key) => `custom.${key}`)],
    leftOut: customKeys.slice(room),
  };
}
