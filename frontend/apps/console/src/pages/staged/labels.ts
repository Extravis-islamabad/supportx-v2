import type { Tone } from '@supportx/ui';

import { labelled } from '../incidents/labels';

// Names of the staged types' codes (releases and changes, ADR-041), next to their shared move
// dialog (lane C's review of #372). The release pages re-export them from ../releases/labels.
type Translate = (key: string, params?: Record<string, string | number>) => string;
interface ListValue {
  code: string;
  labels?: Record<string, string> | null;
}

/** A stage by its code (the labels package; ADR-041 keeps stage codes stable). */
export const stageName = (t: Translate, code: string | null | undefined): string =>
  code ? t(`work_item_stage.${code}`) : '';

/** A status by its code: staged statuses carry their stage in the code, labels give the name. */
export const statusName = (t: Translate, code: string | null | undefined): string =>
  code ? t(`work_item_status.${code}`) : '';

/** A value of one of the type's own lists (types, reasons, downtime kinds). */
export function listValueName(
  t: Translate,
  locale: string,
  list: string,
  value: ListValue | undefined,
  code: string | null | undefined,
): string {
  if (!code) return '';
  return labelled(value?.labels, locale, () => t(`${list}.${code}`));
}

// A staged status's tone from its fixed meaning (open, waiting, resolved, finished): the status
// tag on the change and release panels (QA 12-12).
const CATEGORY_TONES: Record<string, Tone> = {
  open: 'info',
  paused: 'warning',
  resolved: 'success',
  closed: 'default',
  canceled: 'default',
};

/** The status tag's tone; approvals pending read amber, as the header's chip. */
export const statusTone = (category: string, awaitingApproval: boolean): Tone =>
  awaitingApproval ? 'warning' : (CATEGORY_TONES[category] ?? 'default');
