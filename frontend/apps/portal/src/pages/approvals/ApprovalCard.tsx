import { ClockCircleOutlined } from '@ant-design/icons';
import { Button, Card, Checkbox, Flex, Typography } from 'antd';
import { Link } from 'react-router';

import { CatalogIcon, ToneTag, textIn, useAppearance, useLabel } from '@supportx/ui';

import { PreviewLocked } from '../../preview/PreviewLocked';
import { currencyOf, moneyText, periodText } from '../catalog/price';
import type { Waiting } from './DecisionDialog';
import { spanWords, waitedMs, waitingTone } from './waiting';

/**
 * One approval waiting for me, as a card (Haider's portal pass, 12-15): what (the item, its icon,
 * the request), who it is for, my own request's estimate (D-184, never anyone else's), how long it
 * has waited, and the decision. The same card look as a console panel: no style of its own.
 */
export function ApprovalCard({
  approval: a,
  personName,
  now,
  pick,
  onDecide,
}: {
  approval: Waiting;
  personName: string;
  now: number;
  /** Present when it can be bulk-approved: whether it is ticked, and how to tick it. */
  pick?: { checked: boolean; disabled: boolean; onChange: (checked: boolean) => void };
  onDecide: (decision: 'approve' | 'reject') => void;
}) {
  const t = useLabel();
  const { locale, intlLocale } = useAppearance();
  const waited = waitedMs(a.created_at, now);
  // Never an amount without its currency (R5-UX-43/#972): the first one known, else no label.
  const amount = moneyText(a.estimate, currencyOf(a.currency), intlLocale);
  const title = (
    <Typography.Text strong>
      <span dir="ltr">{a.display_id}</span> · <bdi>{a.subject}</bdi>
    </Typography.Text>
  );
  return (
    <Card
      size="small"
      style={{ height: '100%' }}
      styles={{ body: { height: '100%' } }}
      data-testid={`portal-approval-${a.display_id}`}
    >
      <Flex vertical gap={12} style={{ height: '100%' }}>
        <Flex gap={12} align="flex-start">
          {pick !== undefined && (
            <Checkbox
              aria-label={t('portal.approvals.pick', { id: a.display_id })}
              checked={pick.checked}
              disabled={pick.disabled}
              onChange={(e) => {
                pick.onChange(e.target.checked);
              }}
              data-testid={`portal-approval-pick-${a.display_id}`}
            />
          )}
          <CatalogIcon code={a.item?.icon} />
          <Flex vertical gap={2} style={{ minWidth: 0, flex: 1 }}>
            {/* What is asked opens read-only before deciding (QA10-P2-06); a change's approver
                decides from its summary here, as the portal shows a change to its requester only. */}
            {a.type === 'service-requests' ? (
              <Link
                to={`/service-requests/${a.record_id}?from=approvals`}
                data-testid={`portal-approval-open-${a.display_id}`}
              >
                {title}
              </Link>
            ) : (
              title
            )}
            {a.item != null && (
              <Typography.Text
                type="secondary"
                data-testid={`portal-approval-item-${a.display_id}`}
              >
                {textIn(a.item.names, locale)}
              </Typography.Text>
            )}
            <Typography.Text type="secondary">
              {t('requests.for_person', { name: personName })}
            </Typography.Text>
          </Flex>
        </Flex>
        <Flex gap={8} wrap align="center">
          <ToneTag
            tone={waitingTone(waited)}
            icon={<ClockCircleOutlined aria-hidden />}
            testId={`portal-approval-waiting-${a.display_id}`}
          >
            {t('portal.approvals.waiting', { time: spanWords(t, waited) })}
          </ToneTag>
          {a.type === 'changes' && (
            <ToneTag tone="info" testId={`portal-approval-change-${a.display_id}`}>
              {t('portal.approvals.change')}
            </ToneTag>
          )}
          {a.origin === 'backup' && (
            <ToneTag tone="purple" testId={`portal-approval-delegated-${a.display_id}`}>
              {t('portal.approvals.delegated')}
            </ToneTag>
          )}
          {a.comments_required && (
            <ToneTag tone="default" testId={`portal-approval-needs-comment-${a.display_id}`}>
              {t('portal.approvals.needs_comment')}
            </ToneTag>
          )}
        </Flex>
        {/* Every card says it (Haider, 12-15): "No estimate" when the item has no price. */}
        <Flex vertical gap={0} data-testid={`portal-approval-estimate-${a.display_id}`}>
          <Typography.Text type="secondary">{t('portal.approvals.estimate')}</Typography.Text>
          {amount !== null ? (
            <Typography.Text strong style={{ fontSize: 16 }}>
              {periodText(t, amount, a.estimate_period)}
            </Typography.Text>
          ) : (
            <Typography.Text type="secondary">{t('portal.approvals.no_estimate')}</Typography.Text>
          )}
        </Flex>
        <Flex gap={8} wrap style={{ marginTop: 'auto' }}>
          <PreviewLocked>
            <Button
              type="primary"
              onClick={() => {
                onDecide('approve');
              }}
              data-testid={`portal-approval-approve-${a.display_id}`}
            >
              {t('requests.approve')}
            </Button>
          </PreviewLocked>
          <PreviewLocked>
            <Button
              danger
              onClick={() => {
                onDecide('reject');
              }}
              data-testid={`portal-approval-reject-${a.display_id}`}
            >
              {t('requests.reject')}
            </Button>
          </PreviewLocked>
        </Flex>
      </Flex>
    </Card>
  );
}
