import type { KbImport } from '@supportx/api-client';
import { en } from '@supportx/labels';
import type { useLabel } from '@supportx/ui';

// The words of the knowledge import (WP-060 S7; REQ-KB-088): plain functions, kept apart from
// the page so each can be tested on its own. Codes never reach the screen (rule d).

type T = ReturnType<typeof useLabel>;

// File format names and the caps, sent as values so labels isolate them (the people import's
// rule: "UTF-8" typed into a right-to-left sentence would read "8-UTF").
export const WORDS = {
  csv: 'CSV (UTF-8)',
  xlsx: '.xlsx',
  max_rows: '10,000',
  max_mb: '5',
};

const known = (key: string) => key in en;

/** A column's name in words (never its code). */
export function columnText(t: T, field: string | null | undefined): string {
  const key = `kb_import_column.${field ?? ''}`;
  return known(key) ? t(key) : t('knowledge.import.whole_row');
}

/** A row's problem in words: the import's own wording, else the API's message, never a code. */
export function rowProblemText(t: T, code: string): string {
  for (const key of [`kb_import_problem.${code}`, `errors.${code}`]) {
    if (known(key)) return t(key);
  }
  return t('errors.internal_error');
}

/** Why the whole file was refused, in words. */
export function failureText(t: T, job: KbImport): string {
  const key = `kb_import_failure.${job.failure ?? 'unexpected'}`;
  const detail = job.failure_detail ?? '';
  return known(key)
    ? t(key, { ...WORDS, detail, column: columnText(t, detail) })
    : t('kb_import_failure.unexpected');
}
