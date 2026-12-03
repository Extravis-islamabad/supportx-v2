import { useListFormat } from '@supportx/labels';

import type { CatalogQuestion } from '@supportx/api-client';

import { useLabel } from '../appearance';
import { lookupIds } from './table';

// A lookup answer on the record (WP-047b S2c; lane C's #659 review): the chosen records by
// name, as the server names them for this reader; a record they may not see reads as "a record
// you can't view", never its name or ID (the coordinator's condition).

export function LookupAnswer({
  question,
  value,
  names,
}: {
  question: CatalogQuestion;
  value: unknown;
  /** The server's answer-names: name by ID, null when hidden from this reader. */
  names: Record<string, string | null | undefined> | undefined;
}) {
  const t = useLabel();
  const list = useListFormat();
  const ids = lookupIds(value);
  if (ids.length === 0) return null;
  const words = ids.map((id) => names?.[id] ?? t('catalog.answer.hidden_record'));
  return (
    <bdi dir="auto" data-testid={`sr-answer-${question.key}`}>
      {list(words)}
    </bdi>
  );
}
