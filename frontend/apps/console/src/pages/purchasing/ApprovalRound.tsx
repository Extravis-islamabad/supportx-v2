import { useQueryClient, type QueryKey } from '@tanstack/react-query';
import { Flex, Steps, Typography } from 'antd';
import { useState } from 'react';

import { ApiError, useDecideSubjectApproval, type ApprovalDecision } from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { reportError, useDateTime, useLabel, WriteButton } from '@supportx/ui';

import { DecisionDialog } from '../requests/DecisionDialog';

// The shape every subject's approval round shares (ADR-060): a purchase order's (WP-065 B2-UI)
// and an asset disposal request's (B9) answer the same stages, people and own decidable row.
export interface RoundApprover {
  person_id: string | null;
  on_behalf_of_id: string | null;
  state: string;
  decided_at: string | null;
}

export interface RoundStage {
  number: number;
  rule: string;
  state: string;
  approvers: RoundApprover[];
}

export interface RoundMine {
  approval_id: string;
  version: number;
  comments_required: boolean;
  on_behalf_of_id: string | null;
}

// A stage's state as the stepper shows it.
const STEP_STATUS: Record<string, 'finish' | 'process' | 'wait' | 'error'> = {
  done: 'finish',
  approved: 'finish',
  current: 'process',
  waiting: 'wait',
  rejected: 'error',
  closed: 'wait',
};

/**
 * One approval round: its stages, who approves each and where they stand, then Approve and
 * Reject only for the person whose decision the server would accept now (`mine`: an approver,
 * or their active delegate). Everyone else, the requester included (D-223), reads "Waiting for
 * <names>"; the server refuses them anyway. A refusal or a change meanwhile is said in words and
 * `refetch` (the subject's round) is fetched again, so what shows is what is.
 *
 * Test IDs start with `testIdPrefix` (`purchase-order` keeps the order page's IDs).
 */
export function ApprovalRound({
  stages,
  names,
  mine,
  refetch,
  testIdPrefix,
}: {
  stages: RoundStage[];
  names: Record<string, string>;
  mine: RoundMine | null;
  refetch: QueryKey;
  testIdPrefix: string;
}) {
  const t = useLabel();
  const list = useListFormat();
  const { format } = useDateTime();
  const queryClient = useQueryClient();
  const decide = useDecideSubjectApproval();
  const [deciding, setDeciding] = useState<ApprovalDecision['decision'] | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [refused, setRefused] = useState<string | null>(null);
  const id = (suffix: string) => `${testIdPrefix}-${suffix}`;

  const nameOf = (person: string | null | undefined) =>
    person == null
      ? t('purchase_order.approval.administrators')
      : (names[person] ?? t('purchase_order.approval.unnamed'));
  const who = (a: RoundApprover) =>
    a.on_behalf_of_id == null
      ? nameOf(a.person_id)
      : t('purchase_order.approval.on_behalf', {
          name: nameOf(a.person_id),
          for: nameOf(a.on_behalf_of_id),
        });
  const current = stages.find((s) => s.state === 'current');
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
          void queryClient.invalidateQueries({ queryKey: refetch });
        },
        onError: (error) => {
          if (error instanceof ApiError && error.status === 422) {
            setProblems(error.fieldErrors.map((f) => t(f.message_key, f.params ?? {})));
            return;
          }
          setDeciding(null);
          if (error instanceof ApiError && (error.status === 403 || error.status === 409)) {
            // Refused (not an approver, own side) or changed meanwhile.
            setRefused(t(error.messageKey, error.params));
            void queryClient.invalidateQueries({ queryKey: refetch });
            return;
          }
          reportError(error);
        },
      },
    );
  };

  return (
    <>
      <Steps
        direction="vertical"
        size="small"
        items={stages.map((stage) => ({
          status: STEP_STATUS[stage.state] ?? 'wait',
          title: (
            <span data-testid={id(`approval-stage-${String(stage.number)}`)}>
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
                  data-testid={id('approval-person')}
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
        <Flex gap={8} wrap data-testid={id('approval-actions')}>
          {mine.on_behalf_of_id != null && (
            <Typography.Text type="secondary" data-testid={id('approval-for')}>
              {t('purchase_order.approval.deciding_for', { name: nameOf(mine.on_behalf_of_id) })}
            </Typography.Text>
          )}
          <WriteButton
            type="primary"
            data-testid={id('approve')}
            onClick={() => {
              setProblems([]);
              setDeciding('approve');
            }}
          >
            {t('requests.approve')}
          </WriteButton>
          <WriteButton
            danger
            data-testid={id('reject')}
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
          <Typography.Text type="secondary" data-testid={id('approval-waiting')}>
            {t('purchase_order.approval.waiting_for', { names: list(waitingFor) })}
          </Typography.Text>
        )
      )}
      {refused !== null && (
        <Typography.Text type="danger" data-testid={id('approval-refused')}>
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
    </>
  );
}
