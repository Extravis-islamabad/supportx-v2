import { Typography } from 'antd';
import { useEffect, useState } from 'react';

import { isNamespaceLoaded, loadNamespaces, NAMESPACES, type Namespace } from '@supportx/labels';
import { useAppearance, useSummaryLines, type SummaryLine } from '@supportx/ui';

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
  const [loaded, setLoaded] = useState(here);
  const key = `${locale}:${wanted.join(' ')}`;
  useEffect(() => {
    if (here()) return undefined;
    let live = true;
    const locales = locale === 'en' ? (['en'] as const) : (['en', locale] as const);
    void Promise.all(locales.map((one) => loadNamespaces(wanted, one))).then((done) => {
      if (live && done.every(Boolean)) setLoaded(true);
    });
    return () => {
      live = false;
    };
    // `key` stands for `wanted` and `locale` (a new array each render).
    // eslint-disable-next-line react-hooks/exhaustive-deps -- see above
  }, [key]);
  if (!loaded && !here()) return null;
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
