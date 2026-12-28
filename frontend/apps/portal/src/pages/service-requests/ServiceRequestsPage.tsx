import { useQueryClient } from '@tanstack/react-query';
import { PlusOutlined } from '@ant-design/icons';
import { Button, Card, Flex, Grid, Input, List, Segmented, Typography } from 'antd';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';

import {
  portalRequestKeys,
  usePortalRequests,
  type components,
  type PortalState,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { usePersonalChannel } from '@supportx/realtime';
import { CatalogIcon, EmptyText, reportError, useDateTime, useLabel } from '@supportx/ui';

import { useDebounced } from '../../useDebounced';
import { MyRequestsHeader } from '../requests/MyRequestsHeader';
import { PortalStatusTag } from '../requests/PortalStatusTag';
import { RequestTable } from '../requests/RequestTable';

const STATES: (PortalState | 'all')[] = ['open', 'closed', 'all'];

type Waiting = components['schemas']['PortalWaitingOut'];

/**
 * The requester's service requests (WP-030 D9, REQ-SR-062): plain statuses (waiting for
 * approval, not approved…), open or closed. Live: a change to one of their records reaches
 * their own channel and the list refetches through the API, where the reach rules apply again.
 */
export function ServiceRequestsPage() {
  const t = useLabel();
  const listFormat = useListFormat();
  const navigate = useNavigate();
  const { relative, format } = useDateTime();
  const queryClient = useQueryClient();
  // R-07: the console's table on a wide screen, the cards on a phone.
  const wide = Grid.useBreakpoint().md === true;
  const [state, setState] = useState<PortalState | 'all'>('open');
  // Searched as the Issues tab is (Haider, 12-15): words of the subject, or the ID.
  const [search, setSearch] = useState('');
  const words = useDebounced(search.trim());
  const list = usePortalRequests(state === 'all' ? undefined : state, words || undefined);
  usePersonalChannel(
    (event) => {
      if (event.covered !== true && event.type === 'work_items.changed') {
        void queryClient.invalidateQueries({ queryKey: portalRequestKeys.all });
      }
    },
    { covers: [portalRequestKeys.all] },
  );
  // Haider, 12-15: name what it waits on. Approvers by name (D-180), two then "+N"; a step by
  // its place and name, "Fulfilment" for an internal one (its name stays hidden, REQ-SR-051).
  // Haider 12-16: say what the requester needs, "Waiting for approval by Tariq Mehmood (step 1 of
  // 2)" or "With IT Service Desk", never a bare "Step 1 of 2".
  const waitingText = (w: Waiting) => {
    if (w.kind === 'approval') {
      const names = w.names ?? [];
      let text: string;
      if (names.length > 0) {
        const shown = listFormat(names.slice(0, 2));
        const more = names.length - 2;
        text = t('portal.requests.waiting_approval_by', {
          names: more > 0 ? t('portal.requests.names_more', { names: shown, more }) : shown,
        });
      } else {
        text = w.administrators
          ? t('portal.requests.waiting_approval_admins')
          : t('portal_waiting.approval');
      }
      return w.position != null && w.total != null
        ? t('portal.requests.with_stage', {
            text,
            n: String(w.position),
            total: String(w.total),
          })
        : text;
    }
    if (w.group != null) return t('portal.requests.with_group', { group: w.group });
    return t('portal.requests.step_named', {
      n: String(w.position ?? ''),
      total: String(w.total ?? ''),
      step: w.step ?? t('portal.requests.fulfilment'),
    });
  };
  if (list.error) reportError(list.error);
  const items = list.data?.items ?? [];
  return (
    <Flex vertical gap={16}>
      <MyRequestsHeader
        action={
          <Button
            type="primary"
            size="large"
            icon={<PlusOutlined />}
            onClick={() => void navigate('/catalog')}
            data-testid="portal-service-requests-new"
          >
            {t('portal.home.request')}
          </Button>
        }
      />
      <Flex gap={8} wrap align="center">
        <Segmented
          value={state}
          onChange={(value) => {
            setState(value);
          }}
          options={STATES.map((s) => ({
            value: s,
            label: s === 'all' ? t('portal.requests.all_states') : t(`portal_state.${s}`),
          }))}
          aria-label={t('portal.requests.state')}
          data-testid="portal-service-requests-state"
        />
        <Input.Search
          allowClear
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
          }}
          placeholder={t('portal.requests.search')}
          aria-label={t('portal.requests.search')}
          style={{ flex: '1 1 220px', maxWidth: 360 }}
          data-testid="portal-service-requests-search"
        />
      </Flex>
      {wide ? (
        <RequestTable
          rows={items}
          loading={list.isLoading}
          linkTo={(r) => `/service-requests/${r.id}`}
          lead={(r) =>
            r.item_icon != null && (
              <span style={{ marginInlineEnd: 8 }}>
                <CatalogIcon code={r.item_icon} />
              </span>
            )
          }
          below={(r) =>
            r.waiting_on != null && (
              <Typography.Text
                type="secondary"
                style={{ display: 'block' }}
                data-testid="portal-service-request-waiting"
              >
                {waitingText(r.waiting_on)}
              </Typography.Text>
            )
          }
          empty={<EmptyText>{t('portal.requests.empty')}</EmptyText>}
          testId="portal-service-requests"
          rowTestId={(r) => `portal-service-request-${r.display_id}`}
        />
      ) : (
        <List
          loading={list.isLoading}
          dataSource={items}
          locale={{ emptyText: <EmptyText>{t('portal.requests.empty')}</EmptyText> }}
          renderItem={(r) => (
            <List.Item key={r.id}>
              <Card
                style={{ width: '100%' }}
                data-testid={`portal-service-request-${r.display_id}`}
              >
                <Flex justify="space-between" align="center" gap={12} wrap>
                  <Flex gap={8} align="center">
                    {/* Haider 12-16: the item's icon, as its catalogue card shows it. */}
                    {r.item_icon != null && <CatalogIcon code={r.item_icon} />}
                    <Link to={`/service-requests/${r.id}`}>
                      <span dir="ltr">{r.display_id}</span> · <bdi>{r.subject}</bdi>
                    </Link>
                  </Flex>
                  <PortalStatusTag status={r.portal_status} />
                </Flex>
                {/* Haider's portal pass, fix 4: what it waits on, and when it was raised. */}
                {r.waiting_on != null && (
                  <Typography.Text data-testid="portal-service-request-waiting">
                    {waitingText(r.waiting_on)}
                  </Typography.Text>
                )}
                <Flex gap={12} wrap>
                  <Typography.Text type="secondary" title={format(r.created_at)}>
                    {t('portal.requests.raised', { when: relative(r.created_at) })}
                  </Typography.Text>
                  <Typography.Text type="secondary" title={format(r.updated_at)}>
                    {t('portal.requests.updated', { when: relative(r.updated_at) })}
                  </Typography.Text>
                </Flex>
              </Card>
            </List.Item>
          )}
        />
      )}
    </Flex>
  );
}
