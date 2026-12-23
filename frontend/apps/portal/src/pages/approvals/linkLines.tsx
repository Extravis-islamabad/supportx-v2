import { Typography } from 'antd';

import { useSummaryLines, type SummaryLine } from '@supportx/ui';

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
  return (
    <>
      {linesOf(linesIn(lines)).map((line) => (
        <Typography.Paragraph key={line} style={{ margin: '8px 0 0' }} data-testid={testId}>
          <bdi dir="auto">{line}</bdi>
        </Typography.Paragraph>
      ))}
    </>
  );
}
