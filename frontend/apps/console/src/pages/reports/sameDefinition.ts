import { fromDsl, toDsl } from '@supportx/forms';
import type { ReportDefinition } from '@supportx/api-client';

/**
 * A definition with its filter written the one way the builder writes it. The server returns a
 * condition's `value` even where the operator takes none (`{"op": "last_month", "value": null}`),
 * and the builder leaves it out, so a report compared as sent always looked changed (QA P8-08).
 * A filter deeper than the builder shows stays as it is.
 */
function canonical(definition: ReportDefinition): ReportDefinition {
  const model = fromDsl(definition.filter);
  if (model === null) return definition;
  return { ...definition, filter: (toDsl(model) ?? null) as ReportDefinition['filter'] };
}

/** JSON with every object's keys in order: the same definition, whatever order it came in. */
function sorted(value: unknown): string {
  return JSON.stringify(value, (_key, inner: unknown) =>
    inner !== null && typeof inner === 'object' && !Array.isArray(inner)
      ? Object.fromEntries(
          Object.entries(inner as Record<string, unknown>).sort(([x], [y]) =>
            x < y ? -1 : x > y ? 1 : 0,
          ),
        )
      : inner,
  );
}

/** Whether two definitions say the same thing (unsaved changes, the "changed from" notice). */
export function sameDefinition(a: ReportDefinition, b: ReportDefinition): boolean {
  return sorted(canonical(a)) === sorted(canonical(b));
}
