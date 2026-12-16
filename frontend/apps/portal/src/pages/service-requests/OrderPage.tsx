import { useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Flex, List, Result, Skeleton, Typography } from 'antd';
import { useEffect } from 'react';
import { Link, useParams } from 'react-router';

import {
  ApiError,
  orderKeys,
  useServiceRequestOrder,
  type ServiceRequestOrder,
} from '@supportx/api-client';
import { refreshQueries, useRecordEvents } from '@supportx/realtime';
import { reportError, ToneTag, useDateTime, useLabel, type Tone } from '@supportx/ui';

type Part = ServiceRequestOrder['progress'][number]['part'];

// The same tones as a request's own status (PortalStatusTag), so an order reads like the rest
// of the portal (the coordinator's #981 review).
const STATUS_TONE: Record<ServiceRequestOrder['status'], Tone> = {
  open: 'purple',
  closed: 'default',
};
const PART_TONE: Record<Part, Tone> = {
  in_progress: 'purple',
  fulfilled: 'success',
  closed: 'default',
  rejected: 'error',
  canceled: 'default',
};

/**
 * One order of several catalogue items (WP-047b S4b; REQ-SR-013 AC2): its status, how its
 * requests stand, and those this person may see, each linking to its own page. Requests they
 * may not see are only counted, and only when the server says they may know that much.
 * Live on the order's channel: any of its requests changing refreshes it (§8.3).
 */
export function OrderPage() {
  const t = useLabel();
  const { id = '' } = useParams();
  const { format } = useDateTime();
  const queryClient = useQueryClient();
  const order = useServiceRequestOrder(id);
  useRecordEvents(
    'order',
    id,
    (event) => {
      if (event.covered === true) return; // the hook refreshed it (§8.3)
      refreshQueries(queryClient, orderKeys.detail(id));
    },
    { covers: [orderKeys.detail(id)] },
  );
  // A 404 is an answer (not theirs, or no such order); any other failure is reported once.
  const failure = order.error;
  useEffect(() => {
    if (failure && !(failure instanceof ApiError && failure.status === 404)) reportError(failure);
  }, [failure]);
  if (order.isLoading) return <Skeleton active />;
  if (order.error && !(order.error instanceof ApiError && order.error.status === 404)) {
    return (
      <Flex vertical gap={16}>
        <Alert
          type="warning"
          showIcon
          message={t('portal.order.load_failed')}
          action={
            <Button
              size="small"
              onClick={() => {
                void order.refetch();
              }}
              data-testid="portal-order-retry"
            >
              {t('portal.order.retry')}
            </Button>
          }
        />
        <Link to="/service-requests">{t('portal.service_requests.back')}</Link>
      </Flex>
    );
  }
  if (order.data === undefined) {
    return (
      <Result
        status="404"
        title={t('portal.order.not_found')}
        extra={<Link to="/service-requests">{t('portal.service_requests.title')}</Link>}
      />
    );
  }
  const o = order.data;
  const parts = o.progress.filter((p) => p.count > 0);
  return (
    <Flex vertical gap={16} data-testid="portal-order">
      <Link to="/service-requests">{t('portal.service_requests.back')}</Link>
      <Flex justify="space-between" align="center" gap={12} wrap>
        <Typography.Title level={1} style={{ margin: 0 }}>
          {t('portal.order.title')}{' '}
          <span dir="ltr" data-testid="portal-order-id">
            {o.display_id}
          </span>
        </Typography.Title>
        <ToneTag tone={STATUS_TONE[o.status]} testId="portal-order-status">
          {t(`order_status.${o.status}`)}
        </ToneTag>
      </Flex>
      <Typography.Text type="secondary">
        {o.closed_at != null
          ? t('portal.order.closed_on', { date: format(o.closed_at) })
          : t('portal.order.sent', { date: format(o.created_at) })}
      </Typography.Text>
      {parts.length > 0 && (
        <Flex gap={8} wrap data-testid="portal-order-progress">
          {parts.map((p) => (
            <ToneTag key={p.part} tone={PART_TONE[p.part]} testId={`portal-order-part-${p.part}`}>
              {t(`order_part.${p.part}`)}: {p.count}
            </ToneTag>
          ))}
        </Flex>
      )}
      <Card title={t('portal.order.requests')}>
        {o.requests.length === 0 ? (
          <Typography.Text type="secondary">{t('portal.order.none_shown')}</Typography.Text>
        ) : (
          <List
            dataSource={o.requests}
            renderItem={(r) => (
              <List.Item
                key={r.id}
                extra={<ToneTag tone={PART_TONE[r.part]}>{t(`order_part.${r.part}`)}</ToneTag>}
              >
                <Link to={`/service-requests/${r.id}`} data-testid="portal-order-request">
                  <span dir="ltr">{r.display_id}</span> · <bdi>{r.subject}</bdi>
                </Link>
              </List.Item>
            )}
          />
        )}
        {o.hidden != null && o.hidden > 0 && (
          <Typography.Paragraph type="secondary" data-testid="portal-order-hidden">
            {t('portal.order.hidden', { count: o.hidden })}
          </Typography.Paragraph>
        )}
      </Card>
    </Flex>
  );
}
