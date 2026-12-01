import type { CatalogQuestion } from '@supportx/api-client';

import type { TableRow } from './answers';

// Table questions' helpers (WP-047b S2b; REQ-CAT-010), shared by the input and the record view.

type Column = NonNullable<CatalogQuestion['columns']>[number];

/** A column as a one-off question, so a cell uses the question kinds' own input and words. */
export function columnQuestion(column: Column): CatalogQuestion {
  return {
    key: column.key,
    label: column.label,
    kind: column.kind,
    required: column.required,
    options: column.options ?? [],
    option_labels: column.option_labels ?? {},
    help: {},
    default: null,
    shown_to: ['requester'],
    restarts_approval: false,
  };
}

/** The rows of a table answer, whatever the stored value is (anything else: no rows). */
export function tableRows(value: unknown): TableRow[] {
  return Array.isArray(value)
    ? value.filter((r): r is TableRow => typeof r === 'object' && r !== null && !Array.isArray(r))
    : [];
}

/** The record IDs a lookup answer holds (one, or a list), ignoring anything else. */
export function lookupIds(value: unknown): string[] {
  const given: unknown[] = Array.isArray(value) ? value : [value];
  return given.filter((v): v is string => typeof v === 'string' && v !== '');
}

export const LOOKUP_KINDS: ReadonlySet<string> = new Set(['asset', 'ci', 'site', 'department']);
