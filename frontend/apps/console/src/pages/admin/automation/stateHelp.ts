/**
 * The State field's help for the state chosen: "never run" only for a draft (VMQA-40: a rule
 * set to On still said "Drafts are saved but never run").
 */
export function stateHelp(state: string): string {
  if (state === 'enabled') return 'automation.field_state.help_enabled';
  if (state === 'disabled') return 'automation.field_state.help_disabled';
  return 'automation.field_state.help';
}
