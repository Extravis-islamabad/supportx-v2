import { useQueryClient } from '@tanstack/react-query';
import { App, Card, Col, Flex, Row, Typography } from 'antd';
import { Link } from 'react-router';
import { useState, type ReactNode } from 'react';

import {
  useRefreshVendorScorecard,
  useVendorScorecard,
  vendorScorecardKeys,
  type VendorScorecard,
  type VendorScorecardPeriod,
} from '@supportx/api-client';
import { Chart, kitOption } from '@supportx/charts';
import { refreshQueries, useRecordEvents } from '@supportx/realtime';
import { WriteButton, reportError, useAppearance, useDateTime, useLabel } from '@supportx/ui';

import { CountText, PercentTag, PeriodSwitch, SpendText } from './ScorecardParts';
import { formatPercent } from './scorecardLook';

/**
 * A vendor's Scorecard tab (WP-065 B8, D-229): the four measures over the chosen period, each with
 * what it is counted from, a monthly trend (on-time delivery and incidents), when it was last
 * calculated, and "Recalculate now" for those who keep vendors. Live on the vendor's
 * `vendor_scorecard` channel: a recompute anywhere refetches it.
 */
export function VendorScorecardTab({ vendorId }: { vendorId: string }) {
  const t = useLabel();
  const dates = useDateTime();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [period, setPeriod] = useState<VendorScorecardPeriod>('this_year');
  const scorecard = useVendorScorecard(vendorId);
  const refresh = useRefreshVendorScorecard(vendorId);
  useRecordEvents(
    'vendor_scorecard',
    vendorId,
    (event) => {
      if (event.covered === true) return;
      refreshQueries(queryClient, vendorScorecardKeys.vendor(vendorId));
    },
    { covers: [vendorScorecardKeys.vendor(vendorId)] },
  );
  const card = scorecard.data?.periods.find((p) => p.period === period);
  return (
    <Flex vertical gap={16} data-testid="vendor-scorecard">
      <Flex justify="space-between" align="center" wrap gap={8}>
        <PeriodSwitch value={period} onChange={setPeriod} testId="vendor-scorecard-period" />
        <Flex align="center" gap={8} wrap>
          {card !== undefined && (
            <Typography.Text type="secondary" data-testid="vendor-scorecard-computed">
              {t('vendor_scorecard.computed_at', { when: dates.format(card.computed_at) })}
            </Typography.Text>
          )}
          {scorecard.data?.may_refresh === true && (
            <WriteButton
              loading={refresh.isPending}
              onClick={() => {
                refresh.mutate(undefined, {
                  onSuccess: () => void message.success(t('vendor_scorecard.refreshed')),
                  onError: reportError,
                });
              }}
              data-testid="vendor-scorecard-refresh"
            >
              {t('vendor_scorecard.refresh')}
            </WriteButton>
          )}
        </Flex>
      </Flex>
      {scorecard.isPending ? null : card === undefined ? (
        <Typography.Text type="secondary" data-testid="vendor-scorecard-not-computed">
          {t('vendor_scorecard.not_computed_help')}
        </Typography.Text>
      ) : (
        <Measures card={card} />
      )}
    </Flex>
  );
}

/**
 * D-229: each measure one click from its records. On-time and spend open the vendor's purchase
 * orders (`/purchasing?vendor=`); invoices have no list of their own yet and the incident list
 * can't be filtered by a vendor's items, so the others open the vendor's own page: its contracts
 * and the assets incidents count on (both waiting on Haider, via the coordinator, 12-29).
 */
function Measure({
  title,
  children,
  detail,
  vendorId,
  testId,
  orders = false,
}: {
  title: string;
  children: ReactNode;
  detail?: string;
  vendorId: string;
  testId: string;
  /** Its records are the vendor's purchase orders (the list filtered to the vendor). */
  orders?: boolean;
}) {
  const t = useLabel();
  return (
    <Card size="small" data-testid={testId} style={{ height: '100%' }}>
      <Flex vertical gap={4}>
        <Typography.Text type="secondary">{title}</Typography.Text>
        <div style={{ fontSize: 20 }}>{children}</div>
        {detail !== undefined && (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {detail}
          </Typography.Text>
        )}
        <Link
          to={
            orders
              ? `/purchasing?vendor=${encodeURIComponent(vendorId)}`
              : `/assets/vendors/${vendorId}`
          }
          data-testid={`${testId}-records`}
        >
          {t(orders ? 'vendor_scorecard.orders' : 'vendor_scorecard.records')}
        </Link>
      </Flex>
    </Card>
  );
}

function Measures({ card }: { card: VendorScorecard }) {
  const t = useLabel();
  const { intlLocale } = useAppearance();
  const count = (n: number | null) =>
    n === null ? '' : new Intl.NumberFormat(intlLocale).format(n);
  // B8 (9014): the contract service targets first, by contract target or SLA policy (plan §4).
  const targets = card.service_targets ?? null;
  const target = (measure: 'response' | 'resolution', title: string) => {
    const found = targets?.[measure];
    if (found == null) return null;
    const by = (counts: { contract: number; policy: number }, basis: 'contract' | 'policy') =>
      counts[basis];
    const contract = by(found.met, 'contract') + by(found.missed, 'contract');
    const policy = by(found.met, 'policy') + by(found.missed, 'policy');
    return (
      <Col xs={24} sm={12} xl={6}>
        <Measure
          title={title}
          vendorId={card.vendor_id}
          testId={`vendor-scorecard-${measure}-target`}
          detail={[
            t('vendor_scorecard.targets_detail', {
              contract: count(contract),
              policy: count(policy),
            }),
            ...(found.left_out > 0
              ? [t('vendor_scorecard.targets_left_out', { count: found.left_out })]
              : []),
          ].join(' · ')}
        >
          {found.pct === null ? (
            <Typography.Text type="secondary" data-tone="none">
              {t('vendor_scorecard.no_tickets')}
            </Typography.Text>
          ) : (
            <PercentTag value={found.pct} tone={found.tone} />
          )}
        </Measure>
      </Col>
    );
  };
  return (
    <Flex vertical gap={16}>
      {targets !== null && (
        <Row gutter={[16, 16]} data-testid="vendor-scorecard-targets">
          {target('response', t('vendor_scorecard.responded'))}
          {target('resolution', t('vendor_scorecard.resolved'))}
        </Row>
      )}
      <Row gutter={[16, 16]}>
        <Col xs={24} sm={12} xl={6}>
          <Measure
            title={t('vendor_scorecard.on_time')}
            vendorId={card.vendor_id}
            testId="vendor-scorecard-on-time"
            orders
            detail={
              card.lines_received > 0
                ? t('vendor_scorecard.on_time_detail', {
                    on_time: count(card.on_time_count),
                    lines: count(card.lines_received),
                  })
                : undefined
            }
          >
            <PercentTag value={card.on_time_pct} tone={card.on_time_tone} />
          </Measure>
        </Col>
        <Col xs={24} sm={12} xl={6}>
          <Measure
            title={t('vendor_scorecard.sla')}
            vendorId={card.vendor_id}
            testId="vendor-scorecard-sla"
            detail={
              card.incidents_with_sla !== null && card.incidents_with_sla > 0
                ? t('vendor_scorecard.sla_detail', {
                    within: count(card.incidents_within_sla),
                    decided: count(card.incidents_with_sla),
                  })
                : undefined
            }
          >
            <PercentTag value={card.sla_pct} tone={card.sla_tone} />
          </Measure>
        </Col>
        <Col xs={24} sm={12} xl={6}>
          <Measure
            title={t('vendor_scorecard.spend')}
            vendorId={card.vendor_id}
            testId="vendor-scorecard-spend"
            orders
          >
            <SpendText card={card} />
          </Measure>
        </Col>
        <Col xs={24} sm={12} xl={6}>
          <Measure
            title={t('vendor_scorecard.incidents')}
            vendorId={card.vendor_id}
            testId="vendor-scorecard-incidents"
            detail={
              card.incidents_resolved !== null && card.incidents_total !== null
                ? t('vendor_scorecard.incidents_detail', {
                    resolved: count(card.incidents_resolved),
                  })
                : undefined
            }
          >
            <CountText value={card.incidents_total} />
          </Measure>
        </Col>
      </Row>
      {card.trend.length > 0 && <Trend card={card} />}
    </Flex>
  );
}

/** On-time delivery (%) and incidents (a count, on its own axis: VMQA-56) month by month. */
function Trend({ card }: { card: VendorScorecard }) {
  const t = useLabel();
  const dates = useDateTime();
  const { intlLocale } = useAppearance();
  const months = card.trend.map((p) => dates.formatMonth(`${p.month}-15T12:00:00Z`));
  return (
    <Card size="small" title={t('vendor_scorecard.trend')} data-testid="vendor-scorecard-trend">
      <Chart
        height={220}
        ariaLabel={t('vendor_scorecard.trend_summary', {
          period: t(`vendor_scorecard_period.${card.period}`),
        })}
        option={kitOption({
          type: 'line',
          categories: months,
          series: [
            {
              name: t('vendor_scorecard.on_time'),
              values: card.trend.map((p) => p.on_time_pct),
              format: (v) => formatPercent(intlLocale, v) ?? '',
            },
            {
              name: t('vendor_scorecard.incidents_short'),
              values: card.trend.map((p) => p.incidents),
              secondary: true,
            },
          ],
        })}
      />
    </Card>
  );
}
