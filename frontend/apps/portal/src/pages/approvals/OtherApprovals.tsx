import { Card, Col, Flex, Row, Typography } from 'antd';
import { Link } from 'react-router';

import type { components } from '@supportx/api-client';
import { CatalogIcon, useAppearance, useDateTime, useLabel } from '@supportx/ui';
import { currencyOf, moneyText } from '../catalog/price';

type SubjectApproval = components['schemas']['SubjectApprovalOut'];

/**
 * Approvals of other records waiting for me (ADR-060: purchase orders, later disposals), in the
 * same inbox and the same count as my requests' approvals (Haider 12-16: one list).
 *
 * Lane B's rules (12-16): the PORTAL link only, never the console's (D-129: a requester-side
 * approver can't open the console); a kind without one is shown without a link. The amount is
 * the approver's own decision context (D-184), so it shows.
 */
export function OtherApprovals({ items }: { items: SubjectApproval[] }) {
  const t = useLabel();
  const { intlLocale } = useAppearance();
  const { relative } = useDateTime();
  return (
    <Flex vertical gap={12} data-testid="portal-approvals-other">
      <Typography.Title level={2} style={{ marginBottom: 0 }}>
        {t('portal.approvals.other_records')}
      </Typography.Title>
      <Row gutter={[16, 16]}>
        {items.map((a) => {
          const title = a.summary?.title ?? a.title;
          // A subject's display ID may be missing: its approval ID keys the card then.
          const key = a.display_id ?? a.approval_id;
          const amount = moneyText(
            a.summary?.amount ?? null,
            currencyOf(a.summary?.currency ?? null),
            intlLocale,
          );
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
          const link = a.summary?.portal_link ?? null;
          return (
            <Col key={a.approval_id} xs={24} md={12} xl={8}>
              <Card size="small" data-testid={`portal-approval-other-${key}`}>
                <Flex vertical gap={8}>
                  <Flex gap={8} align="center">
                    {a.summary?.icon != null && <CatalogIcon code={a.summary.icon} />}
                    {link !== null ? (
                      <Link to={link} data-testid={`portal-approval-other-link-${key}`}>
                        {name}
                      </Link>
                    ) : (
                      <Typography.Text strong>{name}</Typography.Text>
                    )}
                  </Flex>
                  <Typography.Text type="secondary">
                    {t(`approval_subject.${a.subject_kind}`)}
                  </Typography.Text>
                  {amount !== null && (
                    <Typography.Text data-testid={`portal-approval-other-amount-${key}`}>
                      {amount}
                    </Typography.Text>
                  )}
                  <Typography.Text type="secondary">
                    {t('portal.approvals.waiting_since', { when: relative(a.created_at) })}
                  </Typography.Text>
                </Flex>
              </Card>
            </Col>
          );
        })}
      </Row>
    </Flex>
  );
}
