import { ApiError, type CustomField, type FilterCondition } from '@supportx/api-client';

// "Custom field = value" on the asset list (REQ-AST-004 AC3, the Release 1 slice): pure rules,
// kept apart from the control so each can be tested on its own. The full filter builder on the
// asset list comes after Release 1.

/** How the simple filter asks for a value of a field. */
export type CustomFilterInput = 'choices' | 'yes_no' | 'number' | 'date' | 'day' | 'text';

const INPUTS: Partial<Record<CustomField['field_type'], CustomFilterInput>> = {
  choice: 'choices',
  multi_choice: 'choices',
  yes_no: 'yes_no',
  integer: 'number',
  decimal: 'number',
  currency: 'number',
  date: 'date',
  datetime: 'day',
  text: 'text',
  long_text: 'text',
  email: 'text',
  phone: 'text',
  url: 'text',
};

/** The input a field's value is chosen with; undefined: the simple filter does not offer it. */
export function inputOf(field: CustomField): CustomFilterInput | undefined {
  return INPUTS[field.field_type];
}

/**
 * Whether a field's values can be filtered and exported as they are: in use (not retired or
 * removed) and plain at rest. A sensitive or sealed field is withheld by the report source, so
 * a condition or a column on it would be refused.
 */
export function isPlainLive(field: CustomField): boolean {
  return !field.retired && !field.removed && !field.sensitive && field.seal_state === 'plain';
}

/**
 * The fields the simple filter offers: live and plain ones. Not a person field: its filter is
 * not working on the server yet (reported to lane A), and picking a person needs a search.
 */
export function filterableFields(fields: CustomField[] | undefined): CustomField[] {
  return (fields ?? []).filter((f) => isPlainLive(f) && inputOf(f) !== undefined);
}

/** A value of the simple filter as the control holds it. */
export type CustomFilterValue = string | number | boolean | string[] | null | undefined;

/** Whether nothing is chosen yet (no condition is sent). */
export function isEmpty(value: CustomFilterValue): boolean {
  if (value === null || value === undefined) return true;
  if (typeof value === 'string') return value.trim() === '';
  if (Array.isArray(value)) return value.length === 0;
  return false;
}

/**
 * The list filter's condition for `field` = `value`, or null while nothing is chosen.
 * A day of a date-and-time field is that whole day, from its start to its end (`dayBounds`).
 */
export function conditionOf(
  field: CustomField | undefined,
  value: CustomFilterValue,
  dayBounds?: (day: string) => [string, string],
): FilterCondition | null {
  if (field === undefined || isEmpty(value)) return null;
  const name = `custom.${field.key}`;
  switch (inputOf(field)) {
    case 'choices':
      return Array.isArray(value) ? { field: name, op: 'in', value } : null;
    case 'yes_no':
      return typeof value === 'boolean' ? { field: name, op: 'eq', value } : null;
    case 'number':
      return typeof value === 'number' ? { field: name, op: 'eq', value } : null;
    case 'date':
      return typeof value === 'string' ? { field: name, op: 'eq', value } : null;
    case 'day':
      return typeof value === 'string' && dayBounds !== undefined
        ? { field: name, op: 'between', value: dayBounds(value) }
        : null;
    case 'text':
      return typeof value === 'string'
        ? { field: name, op: 'contains', value: value.trim() }
        : null;
    default:
      return null;
  }
}

/** The list's filter with the condition ANDed in (either may be missing). */
export function withCondition(
  filter: Record<string, unknown> | null | undefined,
  condition: FilterCondition | null | undefined,
): Record<string, unknown> | null {
  if (condition == null) return filter ?? null;
  if (filter == null) return { ...condition };
  return { and: [filter, condition] };
}

/** Whether the list refused the condition because its field is gone (422 `unknown_field`). */
export function isGoneField(error: unknown, key: string | undefined): boolean {
  if (key === undefined || !(error instanceof ApiError) || error.status !== 422) return false;
  return error.fieldErrors.some(
    (e) => e.code === 'unknown_field' && e.params?.field === `custom.${key}`,
  );
}
