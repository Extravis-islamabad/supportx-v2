import { Segmented, Tooltip, Typography } from 'antd';

import type {
  VendorScorecard,
  VendorScorecardPeriod,
  VendorScorecardTone,
} from '@supportx/api-client';
import { ToneTag, useAppearance, useLabel } from '@supportx/ui';

import { formatMoney } from './look';
import { PERIODS, formatPercent, scorecardTone } from './scorecardLook';

// A scorecard's measures on screen (WP-065 B8): see scorecardLook.ts for the rules.

/** A percentage measure as a toned tag, or "No data" in words. */
export function PercentTag({
  value,
  tone,
  testId,
}: {
  value: number | null | undefined;
  tone: VendorScorecardTone | null | undefined;
  testId?: string;
}) {
  const t = useLabel();
  const { intlLocale } = useAppearance();
  const text = formatPercent(intlLocale, value);
  if (text === null) {
    return (
      <Typography.Text type="secondary" data-testid={testId} data-tone="none">
        {t('vendor_scorecard.no_data')}
      </Typography.Text>
    );
  }
  // The tone in words beside the number, never by colour alone (WCAG 1.4.1; lane C's #1135
  // review): what keyboard and screen-reader users get too, with no hover needed.
  return (
    <ToneTag tone={scorecardTone(tone)} testId={testId}>
      <bdi dir="auto">{text}</bdi>
      {tone != null && <> · {t(`vendor_scorecard_tone.${tone}`)}</>}
    </ToneTag>
  );
}

/** Spend in the base currency, or "Not shown" (with why) for a reader without the cost right. */
export function SpendText({ card, testId }: { card: VendorScorecard; testId?: string }) {
  const t = useLabel();
  const { intlLocale } = useAppearance();
  if (card.spend_hidden || card.spend === null || card.currency === null) {
    return (
      <Tooltip title={t('vendor_scorecard.spend_hidden_help')}>
        <Typography.Text type="secondary" data-testid={testId} data-hidden="true">
          {t('vendor_scorecard.spend_hidden')}
        </Typography.Text>
      </Tooltip>
    );
  }
  const excluded = card.spend_excluded ?? 0;
  return (
    <span data-testid={testId}>
      <bdi dir="ltr" style={{ whiteSpace: 'nowrap' }}>
        {formatMoney(intlLocale, card.currency, card.spend)}
      </bdi>
      {/* D-253: never a silent zero. Invoices in another currency are counted, never added. */}
      {excluded > 0 && (
        <Typography.Text
          type="secondary"
          style={{ display: 'block', fontSize: 12 }}
          data-testid={testId === undefined ? undefined : `${testId}-excluded`}
        >
          {t('vendor_scorecard.spend_excluded', { count: excluded })}
        </Typography.Text>
      )}
    </span>
  );
}

/** A count, or "No data" when it was not counted. */
export function CountText({ value, testId }: { value: number | null; testId?: string }) {
  const t = useLabel();
  const { intlLocale } = useAppearance();
  if (value === null) {
    return (
      <Typography.Text type="secondary" data-testid={testId}>
        {t('vendor_scorecard.no_data')}
      </Typography.Text>
    );
  }
  return <span data-testid={testId}>{new Intl.NumberFormat(intlLocale).format(value)}</span>;
}

/** The period switch (last 90 days, this year, last year). */
export function PeriodSwitch({
  value,
  onChange,
  testId,
}: {
  value: VendorScorecardPeriod;
  onChange: (period: VendorScorecardPeriod) => void;
  testId?: string;
}) {
  const t = useLabel();
  return (
    <Segmented<VendorScorecardPeriod>
      aria-label={t('vendor_scorecard.period')}
      value={value}
      onChange={onChange}
      options={PERIODS.map((p) => ({ value: p, label: t(`vendor_scorecard_period.${p}`) }))}
      data-testid={testId}
    />
  );
}
