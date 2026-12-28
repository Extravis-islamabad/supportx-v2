// BID-047: what the review page reads from a held row's payload (the assets import target's
// `review`: the row's values, the assets it names with their role, and what money was hidden).

export interface Candidate {
  role: string;
  id: string | null;
  tag: string | null;
  hidden?: boolean;
}

export interface Review {
  values?: Record<string, unknown>;
  candidates?: Candidate[];
  hidden?: string[];
}

export const ADMIN_IMPORT_SOURCES = '/admin/import-sources';

/** The asset a merge may go to: a serial conflict only to its serial's asset (the server's rule). */
export function mergeChoices(candidates: Candidate[]): Candidate[] {
  const seen = candidates.filter((c) => c.id !== null && c.hidden !== true);
  const bySerial = seen.filter((c) => c.role === 'serial');
  return bySerial.length > 0 ? bySerial : seen;
}
