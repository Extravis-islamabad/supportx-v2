import { ApiError } from '@supportx/api-client';

// ADM-072: a closed survey (expired, or answered already) refuses with 409, and with the
// survey's OWN words in `params.message` when the admin wrote some (in the reader's language,
// else English). It is data typed by an admin: shown as plain text, never as a label key or
// HTML. Empty or absent: the page keeps its generic label.
const CLOSED = new Set(['survey_expired', 'survey_already_answered']);

export function surveysOwnWords(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.problem === null) return null;
  if (!CLOSED.has(error.problem.code)) return null;
  const said = (error.problem.params as Record<string, unknown> | undefined)?.message;
  return typeof said === 'string' && said.trim() !== '' ? said : null;
}
