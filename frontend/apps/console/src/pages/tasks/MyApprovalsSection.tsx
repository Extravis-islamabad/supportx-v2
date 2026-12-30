import { useQueryClient } from '@tanstack/react-query';
import { Card, Flex, List, Typography } from 'antd';
import { useState } from 'react';
import { Link } from 'react-router';

import {
  ApiError,
  mySubjectApprovalsKey,
  useDecideSubjectApproval,
  useMySubjectApprovals,
  type ApprovalDecision,
  type SubjectApproval,
} from '@supportx/api-client';
import { usePersonalChannel } from '@supportx/realtime';
import {
  CatalogIcon,
  reportError,
  useAccess,
  useAppearance,
  useDateTime,
  useLabel,
  WriteButton,
} from '@supportx/ui';

import { formatMoney } from '../purchasing/look';
import { DecisionDialog } from '../requests/DecisionDialog';

const MY_APPROVALS_CHANGED = 'work_items.my_approvals_changed';

// The permission that opens a kind's record. An approver may decide without it (the card carries
// the D-184 facts), so without it the card has no link: never a link to a page that refuses.
const OPENS: Record<string, string> = { purchase_order: 'purchase_orders.view' };

// A fact's param carrying a calendar day as an ISO date (procurement's needed-by): shown in the
// reader's own date format, never as the raw string.
const DAY_PARAMS = new Set(['date']);

interface Fact {
  key: string;
  params: Record<string, string>;
}

/** The facts worth a line: one with an empty value (a name withheld or gone) is left out. */
function shownFacts(lines: readonly Fact[] | null | undefined): Fact[] {
  return (lines ?? []).filter((f) => Object.values(f.params).every((v) => v.trim() !== ''));
}

/**
 * Approvals of other records waiting for me (WP-065 B2-UI; ADR-060): purchase orders today, any
 * kind the engine returns. At the top of My tasks, hidden when there is none.
 *
 * Each card shows only the inbox summary the engine hands its approver (D-184: title, kind, the
 * amount and currency, at most two facts, the record's console link) and never anything else of
 * the record (no vendor contacts). The facts are label keys with params (a purchase order's
 * vendor and needed-by date, Haider 12-30), worded here, a day in the reader's date format. Approve and Reject go to the one decision endpoint with the
 * row's version. Live on the personal channel: a new approval, or one decided elsewhere.
 */
export function MyApprovalsSection() {
  const t = useLabel();
  const { locale } = useAppearance();
  const { relative, formatDay } = useDateTime();
  const word = (fact: Fact) =>
    t(
      fact.key,
      Object.fromEntries(
        Object.entries(fact.params).map(([name, value]) => [
          name,
          DAY_PARAMS.has(name) ? formatDay(value) : value,
        ]),
      ),
    );
  const queryClient = useQueryClient();
  const { can } = useAccess();
  const found = useMySubjectApprovals();
  usePersonalChannel(
    (event) => {
      if (event.covered === true) return;
      if (event.type === MY_APPROVALS_CHANGED) {
        void queryClient.invalidateQueries({ queryKey: mySubjectApprovalsKey });
      }
    },
    { covers: [mySubjectApprovalsKey] },
  );
  const decide = useDecideSubjectApproval();
  const [deciding, setDeciding] = useState<{
    approval: SubjectApproval;
    decision: ApprovalDecision['decision'];
  } | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [refused, setRefused] = useState<string | null>(null);
  const items = found.data?.items ?? [];
  if (items.length === 0) return null; // hidden when nothing waits

  const send = (comment: string, isPrivate: boolean) => {
    if (deciding === null) return;
    decide.mutate(
      {
        approvalId: deciding.approval.approval_id,
        version: deciding.approval.approval_version,
        body: { decision: deciding.decision, comment: comment || null, private: isPrivate },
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
            setRefused(t(error.messageKey, error.params));
            void queryClient.invalidateQueries({ queryKey: mySubjectApprovalsKey });
            return;
          }
          reportError(error);
        },
      },
    );
  };

  return (
    <Card title={t('my_tasks.approvals.title')} data-testid="my-approvals">
      <List
        dataSource={items}
        renderItem={(a) => {
          const key = a.display_id ?? a.approval_id;
          const title = a.summary?.title ?? a.title ?? '';
          const amount =
            a.summary?.amount != null && a.summary.currency != null
              ? formatMoney(locale, a.summary.currency, a.summary.amount)
              : null;
          const name = (
            <>
              {a.display_id != null && (
                <>
                  <span dir="ltr">{a.display_id}</span> ·{' '}
                </>
              )}
              <bdi>{title}</bdi>
            </>
          );
          const opens = OPENS[a.subject_kind];
          const link = opens === undefined || can(opens) ? (a.summary?.console_link ?? null) : null;
          return (
            <List.Item key={a.approval_id} data-testid={`my-approval-subject-${key}`}>
              <Flex gap={12} align="start" style={{ width: '100%' }}>
                <CatalogIcon code={a.summary?.icon ?? null} size={32} />
                <Flex vertical gap={4} style={{ minWidth: 0, flex: 1 }}>
                  {link !== null ? (
                    <Link to={link}>{name}</Link>
                  ) : (
                    <Typography.Text strong>{name}</Typography.Text>
                  )}
                  <Typography.Text type="secondary">
                    {t(`approval_subject.${a.subject_kind}`)} ·{' '}
                    {t('my_tasks.approvals.waiting_since', { when: relative(a.created_at) })}
                  </Typography.Text>
                  {amount !== null && (
                    <Typography.Text data-testid={`my-approval-subject-amount-${key}`}>
                      <bdi dir="ltr">{amount}</bdi>
                    </Typography.Text>
                  )}
                  {shownFacts(a.summary?.lines).map((fact, i) => (
                    <Typography.Text
                      key={`${fact.key}-${String(i)}`}
                      type="secondary"
                      data-testid={`my-approval-subject-fact-${key}`}
                      style={{ overflowWrap: 'anywhere' }}
                    >
                      {word(fact)}
                    </Typography.Text>
                  ))}
                </Flex>
                <Flex gap={8} wrap>
                  <WriteButton
                    type="primary"
                    size="small"
                    data-testid={`my-approval-subject-approve-${key}`}
                    onClick={() => {
                      setProblems([]);
                      setDeciding({ approval: a, decision: 'approve' });
                    }}
                  >
                    {t('requests.approve')}
                  </WriteButton>
                  <WriteButton
                    size="small"
                    danger
                    data-testid={`my-approval-subject-reject-${key}`}
                    onClick={() => {
                      setProblems([]);
                      setDeciding({ approval: a, decision: 'reject' });
                    }}
                  >
                    {t('requests.reject')}
                  </WriteButton>
                </Flex>
              </Flex>
            </List.Item>
          );
        }}
      />
      {refused !== null && (
        <Typography.Text type="danger" data-testid="my-approvals-refused">
          {refused}
        </Typography.Text>
      )}
      {deciding !== null && (
        <DecisionDialog
          decision={deciding.decision}
          commentsRequired={deciding.approval.comments_required}
          pending={decide.isPending}
          problems={problems}
          onClose={() => {
            setDeciding(null);
            setProblems([]);
          }}
          onSend={send}
        />
      )}
    </Card>
  );
}
