import { Checkbox, Form, Input, Modal, Typography } from 'antd';
import { useState } from 'react';

import { ApiError, useDecideApproval, type PendingApproval } from '@supportx/api-client';
import { lengthLimit, reportError, useLabel } from '@supportx/ui';

import { usePreviewMode } from '../../preview/previewMode';
import { useCommentGate } from './useCommentGate';

const COMMENT_MAX = 4000;

/** An approval being decided: a service request's, or a change's (WP-045d S4a). */
export type Waiting = PendingApproval & { type: 'service-requests' | 'changes' };

/**
 * One approval's decision (WP-030 s2, REQ-SR-028): a rejection needs a reason, an approval a
 * comment when the item says so. It names the request being decided (QA 12-14 R4-3), and is the
 * same dialog on the Approvals list and on the request itself (R4-2).
 */
export function DecisionDialog({
  item,
  decision,
  onClose,
  onDecided,
}: {
  item: Waiting;
  decision: 'approve' | 'reject';
  onClose: () => void;
  /** After the decision is saved, before closing: a page refreshes what it shows (lane C, #930). */
  onDecided?: () => void;
}) {
  const t = useLabel();
  const preview = usePreviewMode();
  const decide = useDecideApproval();
  const [comment, setComment] = useState('');
  const [isPrivate, setPrivate] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const { box, check, message, clear } = useCommentGate();
  const needed = decision === 'reject' || item.comments_required;
  const verb = t(decision === 'approve' ? 'requests.approve' : 'requests.reject');
  return (
    <Modal
      open
      title={verb}
      okText={verb}
      okButtonProps={{
        // Active without a comment too (Haider, 12-15): a click then asks for one, inline.
        disabled: preview !== null,
        loading: decide.isPending,
        danger: decision === 'reject',
      }}
      cancelText={t('actions.cancel')}
      onCancel={onClose}
      onOk={() => {
        if (!check(decision, needed, comment)) return;
        decide.mutate(
          {
            recordId: item.record_id,
            approvalId: item.approval_id,
            version: item.approval_version,
            type: item.type,
            body: { decision, comment: comment.trim() || null, private: isPrivate },
          },
          {
            onSuccess: () => {
              onDecided?.();
              onClose();
            },
            onError: (error) => {
              if (error instanceof ApiError && error.status === 422) {
                setProblems(error.fieldErrors.map((f) => t(f.message_key, f.params ?? {})));
                return;
              }
              onClose();
              reportError(error);
            },
          },
        );
      }}
    >
      <Typography.Paragraph strong data-testid="portal-approval-decided-record">
        <span dir="ltr">{item.display_id}</span> · <bdi>{item.subject}</bdi>
      </Typography.Paragraph>
      <Form layout="vertical">
        <Form.Item
          label={t(decision === 'reject' ? 'requests.reject_reason' : 'requests.decision_comment')}
          htmlFor="portal-approval-comment"
          required={needed}
          validateStatus={problems.length > 0 || message ? 'error' : undefined}
          help={problems.length > 0 ? problems.join(' ') : message}
        >
          <Input.TextArea
            id="portal-approval-comment"
            data-testid="portal-approval-comment"
            ref={box}
            value={comment}
            count={lengthLimit(COMMENT_MAX)}
            autoSize={{ minRows: 3 }}
            onChange={(e) => {
              setComment(e.target.value);
              clear();
            }}
          />
        </Form.Item>
        <Checkbox
          checked={isPrivate}
          onChange={(e) => {
            setPrivate(e.target.checked);
          }}
        >
          {t('requests.private_comment')}
        </Checkbox>
      </Form>
    </Modal>
  );
}
