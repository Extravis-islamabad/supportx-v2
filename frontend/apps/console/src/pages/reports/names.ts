import {
  useCatalogItemNames,
  useCustomFields,
  useIncidentCatalogue,
  useIncidentCategories,
  useReportEntity,
  useSlaBreachReasons,
  useStructure,
  useTenantSettings,
  useUsers,
  type CustomField,
  type ReportField,
  type ReportGroup,
  type ReportMeasure,
  type ReportResult,
} from '@supportx/api-client';
import { i18n, useLabels } from '@supportx/labels';
import type { FilterChoice } from '@supportx/forms';
import { useAppearance, useDateTime } from '@supportx/ui';

import { choiceName, fieldName } from '../customFields/values';
import {
  categoryPath,
  closureCodeLabel,
  labelled,
  levelLabel,
  statusLabel,
} from '../incidents/labels';

/** Who has a record: an empty bucket of these is "Unassigned" (A-02). */
const UNASSIGNED_FIELDS = new Set(['technician_id', 'group_id']);

// Words for everything a report shows (rule d): grouping values (codes, admin values, records
// by name, date buckets), field names and measure values. Report results carry codes and ids;
// the names come from the lists the console already has, so no code ever reaches the screen.

// The empty group of a field that reads better in its own words than "Not set" (BID-055).
const NOT_SET_BY_FIELD: Readonly<Record<string, string>> = {
  department_id: 'reports.not_set_department',
  cost_centre_id: 'reports.not_set_cost_centre',
};

/**
 * The label of a shipped field: the record's own field name where it has one, otherwise the
 * report's (QA WP-035 BUG-01). Same rule as the server's `field_label` (exports, emails).
 */
export function fieldLabelKey(name: string): string {
  const own = `work_item.field.${name}`;
  return i18n.exists(own, { lng: 'en' }) ? own : `report_field.${name}`;
}
/** Each work item type's worklogs as a report source (REQ-RPT-017). */
export const WORKLOG_ENTITIES = [
  'incident_worklog',
  'service_request_worklog',
  'problem_worklog',
  'change_worklog',
  'release_worklog',
] as const;

/** Fields a report on incidents offers in its filter and grouping, in this order. */
export const INCIDENT_REPORT_FIELDS = [
  'status_category',
  'status',
  'priority',
  'impact',
  'urgency',
  'channel',
  'group_id',
  'technician_id',
  'site_id',
  'department_id',
  'requester_id',
  'category_id',
  'level',
  'created_at',
  'resolved_at',
  'closed_at',
  'first_responded_at',
  'reopen_count',
  'reassignment_count',
] as const;

/**
 * Each record type's own fields, after the shared ones (QA 2026-11-12 F-02): the server's
 * `TYPE_DIMENSIONS` in work_items/service/reporting.py. Without them a change report grouped by
 * risk showed the field's code, as the picker had no such option.
 */
const TYPE_REPORT_FIELDS: Readonly<Record<string, readonly string[]>> = {
  problem: [
    'problem_type',
    'root_cause_category',
    'known_error_at',
    'accepted_at',
    'root_cause_found_at', // REQ-PRB-073 AC1 (#820)
  ],
  change: [
    'stage',
    'stage_path',
    'change_type',
    'change_reason',
    'risk',
    'retrospective',
    'freeze_overridden',
    'implementation_outcome',
    'implementation_seconds',
    'planned_downtime_seconds',
    'actual_downtime_seconds',
  ],
  // Survey results (lane C, D-195): by survey, never by person or record.
  survey_invite: ['survey', 'answered', 'sent_at', 'answered_at'],
  survey_response: ['survey', 'survey_level', 'channel', 'answered_at'],
  survey_answer: ['survey', 'survey_question', 'survey_answer_value', 'answered_at'],
  // Worklogs (REQ-RPT-017; work_items/service/worklog_reporting.py): who, what kind, when,
  // billable, and the record's group, category and priority. Never the description.
  ...Object.fromEntries(
    WORKLOG_ENTITIES.map((entity) => [
      entity,
      ['owner_id', 'worklog_type', 'started_at', 'billable', 'group_id', 'category_id', 'priority'],
    ]),
  ),
};

/** Sources with no list to open: their results are not clickable (survey results, post-R1). */
const NO_DRILL_LISTS: ReadonlySet<string> = new Set(['survey_results', 'worklogs']);

/** Whether a report's rows open the records they count. */
export function drillable(listPath: string): boolean {
  return !NO_DRILL_LISTS.has(listPath);
}

/** The fields a report on `entity` offers: the shared ones, the type's own, custom fields. */
// Sources that are not work items (VMQA-76): the server lists each one's own fields for the
// viewer (money only with the right to see it), so every field it lists is offered.
const OWN_FIELD_SOURCES: ReadonlySet<string> = new Set([
  'asset',
  'cmdb_ci',
  'cmdb_relationship',
  'consumable_stock', // VMQA-87: stock levels
]);

export function reportFieldOffered(entity: string | undefined, name: string): boolean {
  if (OWN_FIELD_SOURCES.has(entity ?? '')) return true;
  return (
    // Survey results and worklogs have their own fields only, never the records'.
    (!(entity ?? '').startsWith('survey_') &&
      !(entity ?? '').endsWith('_worklog') &&
      (INCIDENT_REPORT_FIELDS as readonly string[]).includes(name)) ||
    (TYPE_REPORT_FIELDS[entity ?? ''] ?? []).includes(name) ||
    name.startsWith('custom.') ||
    isRelated(name)
  );
}

/**
 * A related record's field, "<relation>.<field>" (ADR-056, reports S6a): the server lists only
 * the ones this viewer may use, so each one it lists is offered.
 */
export function isRelated(name: string): boolean {
  return name.includes('.') && !name.startsWith('custom.');
}

export interface ReportWords {
  /** A field's name: custom fields by their label, others by the shipped label. */
  field: (name: string) => string;
  /** One grouping value as people read it ("not set" for empty). */
  key: (group: ReportGroup, key: unknown) => string;
  /** A measure's name and help text. */
  measure: (entity: string, code: string) => { name: string; help: string };
  /** A value in the measure's unit (count, duration, percent, number, money), in the UI language. */
  value: (measure: Pick<ReportMeasure, 'unit'>, value: number | null | undefined) => string;
  /**
   * The values a filter on `field` offers, named; undefined when the field has no fixed list
   * (people are picked by grouping, not typed as ids).
   */
  choices: (field: ReportField) => FilterChoice[] | undefined;
  /** Records of these kinds can be named (people, units, categories): their lists are loaded. */
  ready: boolean;
  customFields: CustomField[];
}

function userIds(result: ReportResult | undefined): string[] {
  return referenceIds(result, 'user');
}

/** The IDs a result's groups of one reference kind name (top-N reports fit in 100). */
function referenceIds(result: ReportResult | undefined, kind: string): string[] {
  if (result === undefined) return [];
  const ids = new Set<string>();
  result.groups.forEach((group, index) => {
    if (group.reference !== kind) return;
    for (const row of result.rows) {
      const key = row.keys[index];
      if (typeof key === 'string') ids.add(key);
    }
  });
  return [...ids].sort().slice(0, 100); // the filter DSL takes 100 values; top-N reports fit
}

/** Names for one report result (and for the field pickers). */
export function useReportWords(result?: ReportResult, entityName?: string): ReportWords {
  const t = useLabels();
  // Related fields' names ("Requester: Name") come with the entity's fields (ADR-056).
  const entity = useReportEntity(entityName ?? result?.entity);
  // Labels by `locale`; numbers and months by `intlLocale` (digits pinned, D-135).
  const { locale, intlLocale } = useAppearance();
  const dates = useDateTime();
  const catalogue = useIncidentCatalogue();
  const categories = useIncidentCategories();
  const custom = useCustomFields('incident');
  const groups = useStructure('groups', true, true);
  const sites = useStructure('sites', true, true);
  const departments = useStructure('departments', true, true);
  const desks = useStructure('desks', true, true);
  const ids = userIds(result);
  const users = useUsers(
    { filter: { field: 'id', op: 'in', value: ids }, limit: 100 },
    ids.length > 0,
  );
  const people = new Map(
    (users.data?.pages ?? []).flatMap((page) => page.items).map((u) => [u.id, u.display_name]),
  );
  // WP-047b S1 (lane C's condition 1): items by ID, retired and deleted ones too, per language.
  const itemIds = referenceIds(result, 'catalog_item');
  const itemNames = useCatalogItemNames(itemIds);
  const items = new Map((itemNames.data ?? []).map((i) => [i.id, i.names]));
  // REQ-SLA-021 AC3: breach reasons, disabled ones too (they still name old records').
  const breachReasons = useSlaBreachReasons(referenceIds(result, 'sla_breach_reason').length > 0);
  const customFields = custom.data ?? [];
  const number = new Intl.NumberFormat(intlLocale, { maximumFractionDigits: 1 });
  const percent = new Intl.NumberFormat(intlLocale, { style: 'percent', maximumFractionDigits: 1 });
  // VMQA-77: money reads as its code and amount, "PKR 391,720" (D-251): thousands separators,
  // decimals only when the amount has them, never a symbol; isolated so right to left keeps
  // the code and the number together.
  const currency = useTenantSettings().data?.base_currency;
  const moneyText = (value: number) => {
    const amount = moneyAmount(intlLocale, currency, value);
    return currency ? `\u2068${currency} ${amount}\u2069` : amount;
  };

  const named = (rows: { id: string; name: string }[] | undefined, id: string) =>
    rows?.find((row) => row.id === id)?.name;

  const reference = (kind: string | null | undefined, id: string): string | undefined => {
    switch (kind) {
      case 'group':
        return named(groups.data, id);
      case 'site':
        return named(sites.data, id);
      case 'department':
        return named(departments.data, id);
      case 'desk': {
        const desk = desks.data?.find((d) => d.id === id);
        return desk ? labelled(desk.labels, locale, () => t(`desk.${desk.code}`)) : undefined;
      }
      case 'category':
        return categories.data?.some((c) => c.id === id)
          ? categoryPath(t, categories.data, id, locale)
          : undefined;
      case 'user':
        return people.get(id);
      case 'sla_breach_reason': {
        const found = breachReasons.data?.find((r) => r.id === id);
        return found === undefined ? undefined : (found.labels[locale] ?? found.labels.en);
      }
      case 'catalog_item': {
        const names = items.get(id);
        if (names === undefined) return undefined;
        // An item named only in English shows that, never a blank (the server's rule too).
        const own = names[locale];
        return own !== undefined && own !== '' ? own : names.en;
      }
      default:
        return undefined;
    }
  };

  const bucket = (group: ReportGroup, key: string): string => {
    switch (group.bucket) {
      case 'age':
        return t(`age_bucket.${key}`);
      case 'day':
        return dates.formatDay(key.slice(0, 10));
      case 'week':
        return t('reports.week_of', { day: dates.formatDay(key.slice(0, 10)) });
      case 'month':
        return new Intl.DateTimeFormat(intlLocale, {
          month: 'long',
          year: 'numeric',
          timeZone: 'UTC',
        }).format(new Date(`${key.slice(0, 10)}T00:00:00Z`));
      case 'quarter': {
        const month = Number(key.slice(5, 7));
        return t('reports.quarter_of', {
          quarter: Math.floor((month - 1) / 3) + 1,
          year: key.slice(0, 4),
        });
      }
      case 'year':
        return key.slice(0, 4);
      // S4b: an hour of the day (0 to 23) and an ISO weekday (1 Monday to 7 Sunday), named in
      // the viewer's language and clock (12 or 24 hours) by the browser, never as a number.
      case 'hour_of_day':
        return new Intl.DateTimeFormat(intlLocale, {
          hour: 'numeric',
          minute: '2-digit',
          timeZone: 'UTC',
        }).format(new Date(Date.UTC(2026, 0, 5, Number(key))));
      case 'day_of_week':
        return new Intl.DateTimeFormat(intlLocale, { weekday: 'long', timeZone: 'UTC' }).format(
          new Date(Date.UTC(2026, 0, 4 + Number(key))), // 2026-01-05 is a Monday (ISO 1)
        );
      default:
        return dates.formatDay(key.slice(0, 10));
    }
  };

  const key = (group: ReportGroup, value: unknown): string => {
    if (value === null || value === undefined || value === '') {
      // A-02 (Haider 12-17): nobody on it reads "Unassigned" (the empty technician or group
      // bucket), never "Not set"; only the words change, the bucket's own value (null) still
      // drives its drill-down (lane A). BID-055: an asset with no department or cost centre
      // says so in its own words.
      if (UNASSIGNED_FIELDS.has(group.field)) return t('work_item.unassigned');
      const own = NOT_SET_BY_FIELD[group.field];
      return t(own ?? 'reports.not_set');
    }
    const text = typeof value === 'string' ? value : JSON.stringify(value);
    if (group.kind === 'datetime') return bucket(group, text);
    if (group.kind === 'code') return t(`${group.label_prefix ?? group.field}.${text}`);
    if (group.kind === 'boolean') return t(value === true ? 'filter.yes' : 'filter.no');
    if (group.kind === 'number') return number.format(Number(value));
    // A name is its own words (TEXT, ADR-056): shown as it is, never through a label.
    if (group.kind === 'text') return text;
    if (group.kind === 'reference')
      return (
        reference(group.reference, text) ??
        // Other modules' records (asset states, products, vendors ...): named by the server.
        result?.names?.[group.field]?.[text] ??
        t('reports.unknown_value')
      );
    // Admin-defined codes: statuses, levels and custom choices carry their own labels.
    if (group.field === 'status') return statusLabel(t, catalogue.data, text, locale);
    if (group.field === 'level') return levelLabel(t, catalogue.data, text, locale);
    if (group.field === 'closure_code') return closureCodeLabel(t, catalogue.data, text, locale);
    const customField = customFields.find((f) => `custom.${f.key}` === group.field);
    return customField ? choiceName(t, customField, text, locale) : t('reports.unknown_value');
  };

  const field = (name: string): string => {
    if (name.startsWith('custom.')) {
      const customField = customFields.find((f) => `custom.${f.key}` === name);
      return customField ? fieldName(customField, locale) : t('reports.unknown_value');
    }
    if (isRelated(name)) {
      const found = entity.data?.fields.find((f) => f.name === name);
      if (!found?.relation_label) return t('reports.unknown_value');
      const relation = t(found.relation_label);
      // A figure per record over a one-to-many relation (S6b): "Tasks (count)".
      if (found.figure === 'count') return t('reports.related_count', { relation });
      if (!found.field_label) return t('reports.unknown_value');
      const field = t(found.field_label);
      if (found.figure === 'latest') return t('reports.related_latest', { relation, field });
      if (found.figure === 'earliest') return t('reports.related_earliest', { relation, field });
      return t('reports.related_field', { relation, field });
    }
    // VMQA-76 (rule d): a field with no label (a saved report's old field, say) never shows
    // its code.
    const key = fieldLabelKey(name);
    return i18n.exists(key, { lng: 'en' }) ? t(key) : t('reports.unknown_value');
  };

  const duration = (seconds: number): string => {
    const minutes = Math.round(seconds / 60);
    const days = Math.floor(minutes / 1440);
    const hours = Math.floor((minutes % 1440) / 60);
    const rest = minutes % 60;
    // VMQA-55: no zero trailing unit ("12 d", never "12 d 0 h"); the PDF writes the same.
    if (days > 0) {
      return hours > 0
        ? t('reports.duration_days', { days, hours })
        : t('reports.duration_days_only', { days });
    }
    if (hours > 0) {
      return rest > 0
        ? t('reports.duration_hours', { hours, minutes: rest })
        : t('reports.duration_hours_only', { hours });
    }
    return t('reports.duration_minutes', { minutes: rest });
  };

  const choices = (input: ReportField): FilterChoice[] | undefined => {
    const group = input.dimension;
    if (input.values.length > 0) {
      const asGroup: ReportGroup = group ?? {
        field: input.name,
        kind: 'code',
        label_prefix: input.name,
        reference: null,
        bucket: null,
      };
      return input.values.map((value) => ({ value, label: key(asGroup, value) }));
    }
    if (group?.kind !== 'reference') return undefined;
    const rows: { id: string; disabled?: boolean }[] | undefined = {
      group: groups.data,
      site: sites.data,
      department: departments.data,
      desk: desks.data,
      category: categories.data,
    }[group.reference ?? ''];
    return rows?.map((row) => ({ value: row.id, label: reference(group.reference, row.id) ?? '' }));
  };

  return {
    field,
    key,
    choices,
    measure: (entity, code) => ({
      name: t(`measure.${entity}.${code}`),
      help: t(`measure.${entity}.${code}.help`),
    }),
    value: (measure, value) => {
      if (value === null || value === undefined) return t('reports.no_value');
      switch (measure.unit) {
        case 'seconds':
          return duration(value);
        case 'percent':
          return percent.format(value / 100);
        case 'money':
          return moneyText(value);
        default:
          return number.format(value);
      }
    },
    ready: !groups.isLoading && !sites.isLoading && !categories.isLoading && !users.isLoading,
    customFields,
  };
}

// D-251 rule 2: currencies written without decimals in practice (PKR), beside those ISO gives
// no minor unit (Intl knows them: JPY, KRW, …). Replaced by VMQA-60's one money helper.
const WHOLE_CURRENCIES = new Set(['PKR']);

/**
 * An amount as D-251 writes it: thousands separators; no decimals for a currency used without
 * them; otherwise exactly two, and only when the amount has a fraction ("1,350", "1,350.50").
 */
export function moneyAmount(locale: string, currency: string | undefined, value: number): string {
  const isoDigits =
    currency === undefined
      ? 2
      : (() => {
          try {
            return (
              new Intl.NumberFormat('en', { style: 'currency', currency }).resolvedOptions()
                .maximumFractionDigits ?? 2
            );
          } catch {
            return 2; // a code the browser doesn't know: as most currencies
          }
        })();
  const whole =
    (currency !== undefined && WHOLE_CURRENCIES.has(currency)) ||
    isoDigits === 0 ||
    Number.isInteger(Math.round(value * 100) / 100);
  const digits = whole ? 0 : 2;
  return new Intl.NumberFormat(locale, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** A count as a share of the total, one decimal place; a dash when there is no share to give. */
export function percentOf(
  value: number | null | undefined,
  total: number | null | undefined,
): string {
  if (value === null || value === undefined || !total) return '–';
  return `${((value / total) * 100).toFixed(1)}%`;
}
