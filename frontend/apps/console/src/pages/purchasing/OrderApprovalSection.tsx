import { useQueryClient } from '@tanstack/react-query';
import { Flex, Tag } from 'antd';

import {
  purchaseOrderApprovalKey,
  usePurchaseOrderApproval,
  type PurchaseOrder,
} from '@supportx/api-client';
import { useRecordChannel } from '@supportx/realtime';
import { useLabel } from '@supportx/ui';

import { ApprovalRound } from './ApprovalRound';
import { SectionTitle } from './SectionTitle';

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
  const approval = found.data;
  if (approval === undefined || approval.round === 0) return null; // never sent into stages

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
      <ApprovalRound
        stages={approval.stages}
        names={approval.names}
        mine={approval.mine ?? null}
        refetch={key}
        testIdPrefix="purchase-order"
      />
    </Flex>
  );
}
