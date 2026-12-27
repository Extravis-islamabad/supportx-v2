import type { CostCentre } from '@supportx/api-client';

/** A cost centre's code as an admin typed it (free text, never a code to label: rule d). */
export function typedCode(centre: Pick<CostCentre, 'code'>): string {
  const { code: typed } = centre;
  return typed;
}

/** How a cost centre reads: its code and its name in the reader's language (English else). */
export function costCentreLabel(centre: CostCentre, locale: string): string {
  const typed = typedCode(centre);
  const name = centre.names[locale] ?? centre.names.en ?? '';
  return name && name !== typed ? `${typed} · ${name}` : typed;
}
