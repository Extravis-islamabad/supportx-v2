import dayjs, { type Dayjs } from 'dayjs';

import type { AssetDataWipeMethod, AssetDisposalWipe } from '@supportx/api-client';

// The data-wipe record's rules as the form shows them (D-257); the server's are the ones that
// decide (backend assets/domain/disposal_wipe.py).

// D-257: NIST SP 800-88's groups, as the server's METHOD_GROUPS (labels asset_wipe_group.<key>).
export const WIPE_GROUPS: readonly (readonly [string, readonly AssetDataWipeMethod[]])[] = [
  ['clear', ['overwrite']],
  ['purge', ['cryptographic_erase', 'degauss']],
  ['destroy', ['physical_destruction']],
  ['elsewhere', ['vendor_service', 'other']],
];
// The server's CERTIFICATE_REQUIRED_FOR (D-257, the lanes' recommendation): shown as required
// here; the server decides.
export const CERTIFICATE_REQUIRED_FOR: ReadonlySet<AssetDataWipeMethod> = new Set([
  'vendor_service',
]);
export type WipeField =
  'method' | 'wiped_on' | 'wiped_by_id' | 'vendor_id' | 'note' | 'certificate_file_id';
export type WipeFields = Partial<Record<WipeField, string>>;

/** Whether disposing of the asset is held back for want of a live wipe record (D-257). */
export function wipeMissing(
  card: { required: boolean; record?: AssetDisposalWipe | null } | undefined,
): boolean {
  if (!card?.required) return false;
  return card.record == null || card.record.consumed_at != null;
}

/** The form's own checks, as the server's (the server decides; these spare a round trip). */
export function localProblems(
  values: {
    method: AssetDataWipeMethod | undefined;
    wipedOn: Dayjs | null;
    wipedBy: string | null;
    vendor: string | null;
    note: string;
    certificate: string | null;
  },
  t: (key: string) => string,
): WipeFields {
  const found: WipeFields = {};
  if (values.method === undefined) found.method = t('errors.field.required');
  if (values.wipedOn === null) found.wiped_on = t('errors.field.required');
  else if (values.wipedOn.isAfter(dayjs(), 'day')) {
    found.wiped_on = t('errors.field.asset_wipe_date_in_future');
  }
  if (values.method === 'vendor_service') {
    if (values.vendor === null) found.vendor_id = t('errors.field.asset_wipe_vendor_required');
  } else if (values.method !== undefined && values.wipedBy === null) {
    found.wiped_by_id = t('errors.field.asset_wipe_person_required');
  }
  if (values.method === 'other' && values.note.trim() === '') {
    found.note = t('errors.field.asset_wipe_note_required');
  }
  if (
    values.method !== undefined &&
    CERTIFICATE_REQUIRED_FOR.has(values.method) &&
    values.certificate === null
  ) {
    found.certificate_file_id = t('errors.field.asset_wipe_certificate_required');
  }
  return found;
}
