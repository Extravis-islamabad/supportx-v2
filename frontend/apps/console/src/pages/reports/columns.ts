import type { ReportField } from '@supportx/api-client';

/** Records a page; the server allows up to 100. */
export const RECORDS_PAGE = 50;

/** Where a record of a list opens (the drill drawer's routes); others have no record page. */
export const RECORD_ROUTES: Record<string, string> = {
  incidents: 'incidents',
  changes: 'changes',
  releases: 'releases',
  problems: 'problems',
  'service-requests': 'requests',
  assets: 'assets',
  cmdb: 'cmdb',
};

export type ColumnGroup = 'record' | 'people' | 'dates' | 'custom';
export const GROUPS: readonly ColumnGroup[] = ['record', 'people', 'dates', 'custom'];

/** Which heading a field sits under in the column chooser (REQ-RPT-026 AC2). */
export function columnGroup(field: ReportField): ColumnGroup {
  if (field.name.startsWith('custom.')) return 'custom';
  if (field.dimension?.reference === 'user') return 'people';
  if (field.type === 'datetime' || field.type === 'date' || field.dimension?.kind === 'datetime') {
    return 'dates';
  }
  return 'record';
}

/** Fields whose name or heading contains `text` (REQ-RPT-026 AC1: "due" finds the due dates). */
export function matching(
  fields: readonly ReportField[],
  text: string,
  name: (field: string) => string,
): ReportField[] {
  const wanted = text.trim().toLocaleLowerCase();
  if (wanted === '') return [...fields];
  return fields.filter((f) => name(f.name).toLocaleLowerCase().includes(wanted));
}

/** `columns` with the one at `index` moved by `by` (-1 up, +1 down): the keyboard's reorder. */
export function moved(columns: readonly string[], index: number, by: -1 | 1): string[] {
  const to = index + by;
  if (to < 0 || to >= columns.length) return [...columns];
  const next = [...columns];
  const [taken] = next.splice(index, 1);
  if (taken !== undefined) next.splice(to, 0, taken);
  return next;
}
