import { createContext, useContext } from 'react';

import { useAccess } from '@supportx/ui';

/**
 * The record types Admin › Automation sets up (REQ-RUL-008; WP-048a S3): every R1 work item type
 * (releases are not R1). Each has its own area right (REQ-RUL-031): `automation.manage` changes
 * every type, an area right its own type only; `automation.view` reads every type. A type shows
 * only to someone who may see its records (that right is withheld where the type is not
 * licensed). The server decides again on every call.
 */
export const AUTOMATION_TYPES = [
  {
    code: 'incident',
    view: 'incidents.view',
    right: 'incidents.manage_automation',
    list: 'incidents',
  },
  {
    code: 'service_request',
    view: 'requests.view',
    right: 'requests.manage_automation',
    list: 'service-requests',
  },
  { code: 'problem', view: 'problems.view', right: 'problems.manage_automation', list: 'problems' },
  { code: 'change', view: 'changes.view', right: 'changes.manage_automation', list: 'changes' },
] as const;

export type AutomationType = (typeof AUTOMATION_TYPES)[number]['code'];

export interface AutomationAccess {
  /** The types this person may open, in order. */
  types: AutomationType[];
  /** Whether they may change this type's rules, routing, triggers and transitions. */
  canEdit: (type: string) => boolean;
  /** The cross-area set-up (routing fallback, group auto-assignment): automation.manage only. */
  canManageAll: boolean;
}

export function useAutomationAccess(): AutomationAccess {
  const { can } = useAccess();
  const all = can('automation.manage');
  const reads = all || can('automation.view');
  const types = AUTOMATION_TYPES.filter((t) => can(t.right) || (reads && can(t.view))).map(
    (t) => t.code,
  );
  return {
    types,
    canEdit: (type) => all || AUTOMATION_TYPES.some((t) => t.code === type && can(t.right)),
    canManageAll: all,
  };
}

/** The record type the open Automation page is on (the tabs read it). */
export const AutomationTypeContext = createContext<AutomationType>('incident');

export function useAutomationType(): AutomationType {
  return useContext(AutomationTypeContext);
}
