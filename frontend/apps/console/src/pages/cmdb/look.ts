import type { CiState } from '@supportx/api-client';
import type { Tone } from '@supportx/ui';

// How a CI's state and impact look on the list, the record header and its panel (R5-UX-30/31,
// R4-16: tags and meters, never plain text; Haider's 12-12 richness point).

/** The impact scale, low to critical (`cmdb_impact.<code>`; business impact and criticality). */
export const IMPACT_LEVELS = ['low', 'medium', 'high', 'critical'] as const;
export type ImpactLevel = (typeof IMPACT_LEVELS)[number];

const IMPACT_TONES: Partial<Record<string, Tone>> = {
  low: 'default',
  medium: 'info',
  high: 'warning',
  critical: 'error',
};

/** The tag tone of an impact: what needs attention stands out (D-155). */
export function impactTone(level: string): Tone {
  return IMPACT_TONES[level] ?? 'default';
}

/** 1 (low) to 4 (critical) for the panel's meter; 0 for a code it doesn't know. */
export function impactLevel(level: string): number {
  return IMPACT_LEVELS.indexOf(level as ImpactLevel) + 1;
}

// The built-in states by their code; a tenant's own state by its category.
const BUILT_IN_STATE_TONES: Record<string, Tone> = {
  planned: 'info',
  in_use: 'success',
  under_maintenance: 'warning',
  retired: 'default',
};

/** The tag tone of a CI state: in use green, maintenance amber, end of life grey, others blue. */
export function stateTone(state: Pick<CiState, 'api_name' | 'built_in' | 'category'>): Tone {
  if (state.built_in) {
    const tone = BUILT_IN_STATE_TONES[state.api_name];
    if (tone !== undefined) return tone;
  }
  // A tenant's own active state says nothing about health: neutral blue, not green (lane C).
  return state.category === 'end_of_life' ? 'default' : 'info';
}
