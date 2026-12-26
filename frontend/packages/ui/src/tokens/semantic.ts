/**
 * Semantic colours, defined once (VMQA-55, Haider 2026-12-25): the console's tags and charts
 * read them here, and the server reads the same values for PDF reports (`make generated-backend`
 * writes them next to the label dictionary, never a hand copy). A tenant's own scale colours
 * still win where set. Each priority also has a pattern, so a page printed without colour keeps
 * priorities apart.
 *
 * Plain values only (no imports): Node's type stripping loads this file in the export script.
 */
export type Pattern = 'solid' | 'diagonal' | 'dots' | 'cross';

export const PRIORITY_TOKENS = {
  p1: { colour: '#cf1322', pattern: 'solid' },
  p2: { colour: '#fa541c', pattern: 'diagonal' },
  p3: { colour: '#faad14', pattern: 'dots' },
  p4: { colour: '#8c8c8c', pattern: 'cross' },
} as const satisfies Record<string, { colour: string; pattern: Pattern }>;

/** A status with no colour of its own (the status tags' badge). */
export const STATUS_FALLBACK_COLOUR = '#8c8c8c';

/** The report pages' neutral inks: text, secondary text, rules and zebra rows. */
export const REPORT_INKS = {
  ink: '#1f1f1f',
  muted: '#595959',
  rule: '#d9d9d9',
  zebra: '#fafafa',
} as const;

/** Everything the server needs, as one JSON object (the export script writes it). */
export const SEMANTIC_TOKENS = {
  priority: PRIORITY_TOKENS,
  status_fallback: STATUS_FALLBACK_COLOUR,
  inks: REPORT_INKS,
};
