import dayjs from 'dayjs';

import type { Contract, ContractType } from '@supportx/api-client';
import type { Tone } from '@supportx/ui';

// How contracts read on the list, the record and its panel: tags with tone, names never codes.

const STATUS_TONES: Partial<Record<string, Tone>> = {
  draft: 'default',
  active: 'success',
  expired: 'warning',
  renewed: 'info',
  canceled: 'default',
};

/** The status tag's tone: active green, expired amber, renewed blue, others grey. */
export function statusTone(status: Contract['status']): Tone {
  return STATUS_TONES[status] ?? 'default';
}

/** A contract type's name: a built-in by its label, a tenant's own by its names. */
export function typeName(
  t: (key: string) => string,
  locale: string,
  type: ContractType | undefined,
): string {
  if (type === undefined) return '';
  if (type.built_in) return t(`contract_type.${type.api_name}`);
  return type.names[locale] ?? type.names.en ?? '';
}

// REQ-CON-002: a type's palette colour (the server's TYPE_COLOURS) as its tag tone.
const COLOUR_TONES: Partial<Record<string, Tone>> = {
  grey: 'default',
  blue: 'info',
  teal: 'teal',
  green: 'success',
  amber: 'warning',
  red: 'error',
  purple: 'purple',
};

/** The tag tone of a contract type's colour (AC1: lists show the type with its colour). */
export function typeTone(type: ContractType | undefined): Tone {
  return type === undefined ? 'default' : colourTone(type.colour);
}

/** A palette colour's tag tone (the types admin's colour picker). */
export function colourTone(colour: string): Tone {
  return COLOUR_TONES[colour] ?? 'default';
}

/** Days from today to the contract's end: what the header's "Renews in" tag says. */
export function daysLeft(contract: Contract, today = dayjs()): number | null {
  if (contract.ends_on === null || contract.status !== 'active') return null;
  return dayjs(contract.ends_on).startOf('day').diff(today.startOf('day'), 'day');
}
