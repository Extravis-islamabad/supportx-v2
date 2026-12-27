import type { TextAreaRef } from 'antd/es/input/TextArea';
import { useRef, useState } from 'react';

import { useLabel } from '@supportx/ui';

/**
 * Approve and Reject stay active (Haider, 12-15): one that needs a comment and has none moves
 * the focus to the comment box and asks for it there ("Add a comment to reject"), instead of a
 * greyed-out button that never says why. One rule for the Approvals list and the request page.
 */
export function useCommentGate() {
  const t = useLabel();
  const box = useRef<TextAreaRef>(null);
  const [asked, setAsked] = useState<'approve' | 'reject' | null>(null);
  /** True when the decision may be sent; otherwise focuses the box and asks for a comment. */
  const check = (decision: 'approve' | 'reject', needed: boolean, comment: string): boolean => {
    if (!needed || comment.trim() !== '') return true;
    setAsked(decision);
    box.current?.focus();
    return false;
  };
  /** Typing answers it. */
  const clear = () => {
    setAsked(null);
  };
  return {
    box,
    check,
    /** The inline request for a comment, while it is unanswered. */
    message:
      asked === null
        ? undefined
        : t(
            asked === 'reject'
              ? 'portal.approval.comment_to_reject'
              : 'portal.approval.comment_to_approve',
          ),
    clear,
  };
}
