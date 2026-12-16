import { useQueryClient } from '@tanstack/react-query';
import { Card, Flex, List, Result, Skeleton, Tag, Typography } from 'antd';
import { Link, useParams } from 'react-router';

import { orderKeys, useServiceRequestOrder } from '@supportx/api-client';
import { refreshQueries, useRecordEvents } from '@supportx/realtime';
import { useDateTime, useLabel } from '@supportx/ui';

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
  if (order.isLoading) return <Skeleton active />;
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
        <Tag data-testid="portal-order-status">{t(`order_status.${o.status}`)}</Tag>
      </Flex>
      <Typography.Text type="secondary">
        {o.closed_at != null
          ? t('portal.order.closed_on', { date: format(o.closed_at) })
          : t('portal.order.sent', { date: format(o.created_at) })}
      </Typography.Text>
      {parts.length > 0 && (
        <Flex gap={8} wrap data-testid="portal-order-progress">
          {parts.map((p) => (
            <Tag key={p.part} data-testid={`portal-order-part-${p.part}`}>
              {t(`order_part.${p.part}`)}: {p.count}
            </Tag>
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
              <List.Item key={r.id} extra={<Tag>{t(`order_part.${r.part}`)}</Tag>}>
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
