// The approval stages' draft shape, shared by purchase order approval limits (WP-065 B2) and
// disposal approval (B9); edited by ApprovalStagesEditor.

export type ApproverKind = 'person' | 'group' | 'role';
export type StageRule = 'any' | 'all' | 'majority';

export interface ApproverDraft {
  kind: ApproverKind;
  id: string | null;
}

export interface StageDraft {
  rule: StageRule;
  approvers: ApproverDraft[];
}

/** A new stage: any one approves, one empty person row. */
export const NEW_STAGE: StageDraft = { rule: 'any', approvers: [{ kind: 'person', id: null }] };
