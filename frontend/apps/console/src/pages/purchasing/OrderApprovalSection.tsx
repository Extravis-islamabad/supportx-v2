import { useQueryClient } from '@tanstack/react-query';
import { Flex, Steps, Tag, Typography } from 'antd';
import { useState } from 'react';

import {
  ApiError,
  purchaseOrderApprovalKey,
  useDecideSubjectApproval,
  usePurchaseOrderApproval,
  type ApprovalDecision,
  type PurchaseOrder,
  type PurchaseOrderApproval,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { useRecordChannel } from '@supportx/realtime';
import { reportError, useDateTime, useLabel, WriteButton } from '@supportx/ui';

import { DecisionDialog } from '../requests/DecisionDialog';
import { SectionTitle } from './SectionTitle';

type Stage = PurchaseOrderApproval['stages'][number];
type Approver = Stage['approvers'][number];

// A stage's state as the stepper shows it.
const STEP_STATUS: Record<string, 'finish' | 'process' | 'wait' | 'error'> = {
  done: 'finish',
  approved: 'finish',
  current: 'process',
  waiting: 'wait',
  rejected: 'error',
};

/**
 * The order's approval (WP-065 B2-UI; demo steps 2-3): its latest round's stages, who approves
 * each and where they stand, as a titled section of the record's main card (QA-1222-3).
 *
 * - Approve and Reject only for the person whose decision the server would accept now (the
 *   endpoint's `mine`: an approver, or their active delegate). Everyone else, the buyer included
 *   (D-223), reads "Waiting for <names>" and has no buttons; the server refuses them anyway.
 * - Live: every vote reaches the order's record channel (`approval_changed`), as does its status
 *   (`changed`); the round refetches, so the buyer's open page moves on its own.
 * - Only the latest round; a resubmitted order says which round it is.
 */
export function OrderApprovalSection({ order }: { order: PurchaseOrder }) {
  const t = useLabel();
  const list = useListFormat();
  const { format } = useDateTime();
  const queryClient = useQueryClient();
  const found = usePurchaseOrderApproval(order.id);
  const key = purchaseOrderApprovalKey(order.id);
  useRecordChannel(
    'purchase_order',
    order.id,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      void queryClient.invalidateQueries({ queryKey: key });
    },
    { covers: [key] },
  );
  const decide = useDecideSubjectApproval();
  const [deciding, setDeciding] = useState<ApprovalDecision['decision'] | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [refused, setRefused] = useState<string | null>(null);
  const approval = found.data;
  if (approval === undefined || approval.round === 0) return null; // never sent into stages
  const mine = approval.mine ?? null;

  const nameOf = (id: string | null | undefined) =>
    id == null
      ? t('purchase_order.approval.administrators')
      : (approval.names[id] ?? t('purchase_order.approval.unnamed'));
  const who = (a: Approver) =>
    a.on_behalf_of_id == null
      ? nameOf(a.person_id)
      : t('purchase_order.approval.on_behalf', {
          name: nameOf(a.person_id),
          for: nameOf(a.on_behalf_of_id),
        });
  const current = approval.stages.find((s) => s.state === 'current');
  const waitingFor = (current?.approvers ?? [])
    .filter((a) => a.state === 'pending')
    .map((a) => nameOf(a.person_id));

  const send = (comment: string, isPrivate: boolean) => {
    if (mine === null || deciding === null) return;
    decide.mutate(
      {
        approvalId: mine.approval_id,
        version: mine.version,
        body: { decision: deciding, comment: comment || null, private: isPrivate },
      },
      {
        onSuccess: () => {
          setDeciding(null);
          setProblems([]);
          setRefused(null);
        },
        onError: (error) => {
          if (error instanceof ApiError && error.status === 422) {
            setProblems(error.fieldErrors.map((f) => t(f.message_key, f.params ?? {})));
            return;
          }
          setDeciding(null);
          if (error instanceof ApiError && (error.status === 403 || error.status === 409)) {
            // Refused (not an approver, own side) or changed meanwhile: said in words, and the
            // round refetches so what shows is what is.
            setRefused(t(error.messageKey, error.params));
            void queryClient.invalidateQueries({ queryKey: key });
            return;
          }
          reportError(error);
        },
      },
    );
  };

  return (
    <Flex vertical gap={8} data-testid="purchase-order-approval">
      <SectionTitle
        extra={
          approval.round > 1 && (
            <Tag data-testid="purchase-order-approval-round">
              {t('purchase_order.approval.round', { n: approval.round })}
            </Tag>
          )
        }
      >
        {t('purchase_order.section.approval')}
      </SectionTitle>
      <Steps
        direction="vertical"
        size="small"
        items={approval.stages.map((stage) => ({
          status: STEP_STATUS[stage.state] ?? 'wait',
          title: (
            <span data-testid={`purchase-order-approval-stage-${String(stage.number)}`}>
              {t('purchase_order.approval.stage', { number: stage.number })} ·{' '}
              {t(`purchase_order.approval.stage_state.${stage.state}`)}
            </span>
          ),
          description: (
            <Flex vertical gap={2}>
              <Typography.Text type="secondary">{t(`approval_rule.${stage.rule}`)}</Typography.Text>
              {stage.approvers.map((a) => (
                <Typography.Text
                  key={`${a.person_id ?? 'admins'}-${a.on_behalf_of_id ?? ''}`}
                  data-testid="purchase-order-approval-person"
                >
                  <bdi>{who(a)}</bdi> ·{' '}
                  {a.state === 'waiting'
                    ? t('purchase_order.approval.planned')
                    : t(`approval_state.${a.state}`)}
                  {a.decided_at != null && <> · {format(a.decided_at)}</>}
                </Typography.Text>
              ))}
            </Flex>
          ),
        }))}
      />
      {mine !== null ? (
        <Flex gap={8} wrap data-testid="purchase-order-approval-actions">
          {mine.on_behalf_of_id != null && (
            <Typography.Text type="secondary" data-testid="purchase-order-approval-for">
              {t('purchase_order.approval.deciding_for', { name: nameOf(mine.on_behalf_of_id) })}
            </Typography.Text>
          )}
          <WriteButton
            type="primary"
            data-testid="purchase-order-approve"
            onClick={() => {
              setProblems([]);
              setDeciding('approve');
            }}
          >
            {t('requests.approve')}
          </WriteButton>
          <WriteButton
            danger
            data-testid="purchase-order-reject"
            onClick={() => {
              setProblems([]);
              setDeciding('reject');
            }}
          >
            {t('requests.reject')}
          </WriteButton>
        </Flex>
      ) : (
        current !== undefined &&
        waitingFor.length > 0 && (
          <Typography.Text type="secondary" data-testid="purchase-order-approval-waiting">
            {t('purchase_order.approval.waiting_for', { names: list(waitingFor) })}
          </Typography.Text>
        )
      )}
      {refused !== null && (
        <Typography.Text type="danger" data-testid="purchase-order-approval-refused">
          {refused}
        </Typography.Text>
      )}
      {deciding !== null && mine !== null && (
        <DecisionDialog
          decision={deciding}
          commentsRequired={mine.comments_required}
          pending={decide.isPending}
          problems={problems}
          onClose={() => {
            setDeciding(null);
            setProblems([]);
          }}
          onSend={send}
        />
      )}
    </Flex>
  );
}
