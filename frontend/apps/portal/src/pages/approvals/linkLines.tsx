import { Button, Flex, Typography } from 'antd';
import { useEffect, useState } from 'react';

import { isNamespaceLoaded, loadNamespaces, NAMESPACES, type Namespace } from '@supportx/labels';
import { useAppearance, useLabel, useSummaryLines, type SummaryLine } from '@supportx/ui';

/** The summary's lines when the server sent them as lines (key + text params), else none. */
function linesIn(value: unknown): SummaryLine[] {
  if (!Array.isArray(value)) return [];
  return value.filter(
    (line): line is SummaryLine =>
      typeof line === 'object' &&
      line !== null &&
      typeof (line as { key?: unknown }).key === 'string' &&
      typeof (line as { params?: unknown }).params === 'object',
  );
}

/**
 * Another record's facts on an approval link (lane B, 12-23: a purchase order's vendor and needed
 * by). A link's approver may not open the record, so these are what they decide on; a `date` is
 * written as the reader writes dates.
 */
export function LinkLines({ lines, testId }: { lines: unknown; testId: string }) {
  const t = useLabel();
  const linesOf = useSummaryLines();
  const { locale } = useAppearance();
  const shown = linesIn(lines);
  // WP-066: a line's key is its kind's label ("procurement.approval_summary.vendor"), which the
  // no-sign-in page (outside the portal's routes) loads here first: never a key turned into words.
  const wanted = [
    ...new Set(
      shown
        .map((line) => line.key.split('.')[0] ?? '')
        .filter((name): name is Namespace => (NAMESPACES as readonly string[]).includes(name)),
    ),
  ];
  const here = (): boolean =>
    wanted.every(
      (name) =>
        isNamespaceLoaded(name, 'en') && (locale === 'en' || isNamespaceLoaded(name, locale)),
    );
  // A chunk that could not be fetched (offline, a deploy mid-session): the approver is told the
  // order's details are missing and may try again, never left deciding without them (the
  // coordinator's #1062 review). A failure is never cached, so a retry fetches again.
  const [attempt, setAttempt] = useState(0);
  const [failed, setFailed] = useState<number | null>(null);
  const [, setArrived] = useState(0);
  const key = `${locale}:${wanted.join(' ')}:${String(attempt)}`;
  useEffect(() => {
    if (here()) return undefined;
    let live = true;
    const locales = locale === 'en' ? (['en'] as const) : (['en', locale] as const);
    void Promise.all(locales.map((one) => loadNamespaces(wanted, one))).then((done) => {
      if (!live) return;
      if (done.every(Boolean)) setArrived((n) => n + 1);
      else setFailed(attempt);
    });
    return () => {
      live = false;
    };
    // `key` stands for `wanted`, `locale` and `attempt` (`wanted` is a new array each render).
    // eslint-disable-next-line react-hooks/exhaustive-deps -- see above
  }, [key]);
  const state = here() ? 'ready' : failed === attempt ? 'failed' : 'loading';
  if (state === 'failed') {
    return (
      <Flex gap={8} align="center" wrap style={{ marginTop: 8 }} data-testid={`${testId}-failed`}>
        <Typography.Text type="warning">{t('portal.approvals.details_failed')}</Typography.Text>
        <Button
          size="small"
          onClick={() => {
            setAttempt((n) => n + 1);
          }}
          data-testid={`${testId}-retry`}
        >
          {t('actions.retry')}
        </Button>
      </Flex>
    );
  }
  if (state !== 'ready') return null;
  return (
    <>
      {linesOf(shown).map((line, n) => (
        // Two lines may read the same: the index keys them (lane B's #1059 nit).
        <Typography.Paragraph key={n} style={{ margin: '8px 0 0' }} data-testid={testId}>
          <bdi dir="auto">{line}</bdi>
        </Typography.Paragraph>
      ))}
    </>
  );
}
