import type { StageMove } from '@supportx/api-client';

import { ApprovalPreview } from '../changes/ChangeApprovals';
import { StagedMoveDialog } from '../staged/MoveDialog';

// The statuses that raise a release's stage approvals (Appendix A's defaults, as the change
// page's own list): the move says who would approve, or that nobody can (QA P5-08).
const RAISING = new Set(['planning_waiting_approval', 'acceptance_in_progress']);

/**
 * A release's move dialog: the staged types' shared one (lane C and lane A, the change screens),
 * with the release's people, lists and fields. Props as before, so the release page is unchanged.
 */
export function MoveDialog({
  releaseId,
  version,
  move,
  onClose,
}: {
  releaseId: string;
  version: number;
  move: StageMove;
  onClose: () => void;
}) {
  return (
    <StagedMoveDialog
      path="releases"
      recordId={releaseId}
      version={version}
      move={move}
      notice={
        RAISING.has(move.to_status) ? (
          <ApprovalPreview id={releaseId} stage={move.to_stage} path="releases" />
        ) : undefined
      }
      onClose={onClose}
    />
  );
}
