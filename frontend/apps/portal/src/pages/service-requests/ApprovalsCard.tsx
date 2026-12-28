import { Card, Flex, List, Typography } from 'antd';

import type { useApprovals } from '@supportx/api-client';
import { ToneTag, useDateTime, useLabel, type Tone } from '@supportx/ui';

type Approvals = NonNullable<ReturnType<typeof useApprovals>['data']>;
type Approval = Approvals['items'][number];

// Shown to the requester: what was decided and what still waits. Rows a requester has no use for
// (an approval replaced by a later round's, or no longer needed) stay out.
const LEFT_OUT = new Set<Approval['state']>(['replaced', 'not_needed']);

// QA-1223-2: the shared tones, readable in every theme (tones.ts checks them at 4.5:1); Ant
// Design's own green tag read 2.21:1 in light.
const TONE: Partial<Record<Approval['state'], Tone>> = {
  approved: 'success',
  rejected: 'error',
  pending: 'info',
};

/**
 * R-09 (Haider 12-17): the request's approvals on a white card, one row each: who, the state,
 * when, and the approver's comment (never one they marked private). Waiting rows name who it
 * waits for, as "what happens next" does.
 */
export function ApprovalsCard({ approvals }: { approvals: Approvals }) {
  const t = useLabel();
  const { format } = useDateTime();
  // As the page reads it: a response without rows (an older fake, a partial body) is none.
  const rows = ((approvals.items as Approval[] | undefined) ?? []).filter(
    (a) => !LEFT_OUT.has(a.state),
  );
  if (rows.length === 0) return null;
  const who = (a: Approval): string => {
    const person = a.decided_by ?? a.approver_id;
    if (person === null) return t('portal.next.approval_admins');
    const name = approvals.people[person]?.display_name ?? '';
    return a.origin === 'manager' && a.state === 'pending' && name !== ''
      ? t('portal.next.your_manager', { name })
      : name;
  };
  return (
    <Card title={t('requests.approvals')} data-testid="portal-service-request-approvals">
      <List
        dataSource={rows}
        renderItem={(a) => (
          <List.Item key={a.id} data-testid={`portal-approval-${a.id}`}>
            <Flex vertical gap={4} style={{ width: '100%' }}>
              <Flex gap={8} align="center" wrap>
                <ToneTag tone={TONE[a.state] ?? 'default'} testId={`portal-approval-state-${a.id}`}>
                  {t(`approval_state.${a.state}`)}
                </ToneTag>
                <Typography.Text strong>
                  <bdi dir="auto">{who(a)}</bdi>
                </Typography.Text>
                <Typography.Text type="secondary">
                  {a.decided_at !== null
                    ? t('portal.approvals_card.decided', { date: format(a.decided_at) })
                    : t('portal.approvals_card.asked', { date: format(a.created_at) })}
                </Typography.Text>
              </Flex>
              {a.comment != null && a.comment !== '' && !a.comment_private && (
                <Typography.Paragraph style={{ margin: 0 }}>
                  <bdi dir="auto">{a.comment}</bdi>
                </Typography.Paragraph>
              )}
            </Flex>
          </List.Item>
        )}
      />
    </Card>
  );
}
