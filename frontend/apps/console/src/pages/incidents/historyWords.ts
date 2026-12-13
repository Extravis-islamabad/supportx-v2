import { useMemo } from 'react';

import {
  useCustomFields,
  useIncidentCatalogue,
  useIncidentCategories,
  useIncidentHistory,
  useIncidentTemplates,
  useProblemCatalogue,
  useProblemCategories,
  useProblemTemplates,
  useStagedSettings,
  useUnits,
  type IncidentHistoryEntry,
} from '@supportx/api-client';
import { useListFormat } from '@supportx/labels';
import { useAccess, useAppearance, useDateTime, useLabel } from '@supportx/ui';

import { fieldName, useCustomValueText } from '../customFields/values';
import { listValueName, stageName } from '../staged/labels';
import { useAutomationWhy, useRequesterActionWhy } from './automationWhy';
import {
  categoryPath,
  closureCodeLabel,
  levelLabel,
  reasonValueLabel,
  scaleLabel,
  statusLabel,
  templateLabel,
} from './labels';
import { plainText } from './writingText';
import { slaStanding } from './slaWords';

// The words of an incident's history (REQ-WI-003/004), shared by the History tab and the
// conversation timeline's quiet event lines (UI pass 2): field names, values as labels, names
// and local times (never raw codes or IDs, rule d), and why it happened.

type Change = IncidentHistoryEntry['changes'][number];

/** The requester's own act: shown as the why-line, not as a changed field (QA BUG-03). */
export const REQUESTER_ACTION = 'requester_action';

const CODED: Record<string, string> = {
  priority_source: 'priority_source',
  channel: 'work_item_channel',
  follow_reason: 'follow_reason',
  conversation_entry: 'conversation_entry',
  note_visibility: 'visibility',
  'task.status': 'task_status', // WP-020e
  'task.priority': 'task_priority',
  first_response_sla_state: 'sla_target_state', // WP-025
  resolution_sla_state: 'sla_target_state',
  update_sla_state: 'sla_target_state', // REQ-SLA-006
  risk: 'risk_level', // QA-2026-11-11 F-03: a change's risk, as on its header
  risk_chosen: 'risk_level',
};
// A change's own pick lists (admins may add values with their own labels).
const OWN_LISTS = new Set(['change_type', 'change_reason']);
// Bookkeeping a person never needs to read (F-03): left out of the history entirely.
const INTERNAL = new Set(['risk_version', 'resume_stage', 'resume_status']);
// An ISO timestamp in any field (a change's schedule, an override's time): the reader's own
// date format and time zone, never UTC text (F-03).
// A task's details (WP-046a S1, REQ-INC-073): their history lines use the task form's names.
const TASK_DETAILS = new Set([
  'task_type',
  'scheduled_start',
  'scheduled_end',
  'actual_start',
  'actual_end',
  'estimated_minutes',
  'percent_complete',
  'extra_cost',
  'remind_before_minutes',
]);
const ISO_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/;
const TIMES = new Set([
  'resolved_at',
  'closed_at',
  'last_reopened_at',
  'first_responded_at',
  'resolution_notified_at',
  'task.due_at',
  'first_response_due_at', // WP-025
  'resolution_due_at',
  'update_due_at', // REQ-SLA-006
  'last_public_update_at',
]);
// Rich text and references with no words of their own: "changed", never the HTML or an ID.
// How much of a resolution's text history shows.
const RESOLUTION_WORDS = 200;

function clip(text: string, max: number): string {
  return text.length <= max ? text : `${text.slice(0, max - 1)}…`;
}

const CHANGED_ONLY = new Set([
  'description',
  'follows_id',
  'task.position',
  'sla_policy_id', // WP-025: the panel names the policy
  'risk_answers', // F-03: the Risk tab shows the answers
]);
const PEOPLE = new Set([
  'requester_id',
  'on_behalf_of_id',
  'technician_id',
  'follower',
  'follower_access',
  'task.owner_id',
  'task.done_by', // D-154d
  'freeze_override_by',
]);
// Flags: "not set" reads "No", not "(empty)".
const FLAGS = new Set(['handed_over_out_of_reach']);

export type HistoryActors = 'all' | 'people' | 'automation';

/** The history of incident `id` and how to say each change. */
export function useHistoryWords(
  id: string,
  actors: HistoryActors = 'all',
  base: 'incidents' | 'problems' | 'service-requests' | 'changes' = 'incidents',
  enabled = true,
) {
  const t = useLabel();
  const listFormat = useListFormat();
  const { locale } = useAppearance();
  const dates = useDateTime();
  const { can } = useAccess();
  // A problem's history reads its own type's lists (WP-044c); both hooks run, one enabled.
  const isProblem = base === 'problems';
  const history = useIncidentHistory(id, actors, enabled, base);
  const incidentCatalogue = useIncidentCatalogue(!isProblem);
  const problemCatalogue = useProblemCatalogue(isProblem);
  const catalogue = isProblem ? problemCatalogue : incidentCatalogue;
  const incidentCategories = useIncidentCategories(!isProblem);
  const problemCategories = useProblemCategories(isProblem);
  const categories = isProblem ? problemCategories : incidentCategories;
  const incidentTemplates = useIncidentTemplates(!isProblem);
  const problemTemplates = useProblemTemplates(isProblem);
  const templates = isProblem ? problemTemplates : incidentTemplates;
  const changeSettings = useStagedSettings('changes', base === 'changes' && enabled);
  // Removed fields too: their old values stay in the history (REQ-INC-014 AC4).
  // A service request reads the incident lists (they share them) and its own custom fields.
  const customFields = useCustomFields(
    isProblem ? 'problem' : base === 'service-requests' ? 'service_request' : 'incident',
    true,
  );
  const customText = useCustomValueText();
  const customField = (name: string) =>
    name.startsWith('custom.')
      ? customFields.data?.find((f) => `custom.${f.key}` === name)
      : undefined;
  const fieldText = (name: string) => {
    // A task's details (WP-046a S1) are named as on the task form.
    const detail = name.startsWith('task.') ? name.slice('task.'.length) : '';
    if (TASK_DETAILS.has(detail)) return t(`task.field.${detail}`);
    if (!name.startsWith('custom.')) return t(`work_item.field.${name}`);
    const found = customField(name);
    return found === undefined ? t('custom_fields.unknown_field') : fieldName(found, locale);
  };
  const sites = useUnits('sites', can('sites.view'));
  const groups = useUnits('groups', can('groups.view'));
  const units = useMemo(
    () => new Map([...(sites.data ?? []), ...(groups.data ?? [])].map((u) => [u.id, u.name])),
    [sites.data, groups.data],
  );
  const entries = history.data?.pages.flatMap((page) => page.items) ?? [];
  // People named in changed values, from every page (QA BUG-03).
  const people = useMemo(
    () =>
      Object.assign({}, ...(history.data?.pages.map((page) => page.people) ?? [])) as Record<
        string,
        { display_name: string; email: string } | undefined
      >,
    [history.data],
  );

  const why = useAutomationWhy();
  const requesterWhy = useRequesterActionWhy();
  /** Why it happened: the automation that did it, or what the requester did (QA BUG-03). */
  const whyText = (entry: IncidentHistoryEntry) =>
    entry.automation !== null
      ? why(entry.automation, people)
      : requesterWhy(entry.changes.find((c) => c.field === REQUESTER_ACTION)?.new);

  const valueText = (change: Change, value: unknown): string => {
    if (FLAGS.has(change.field) && (value === null || value === undefined)) return t('history.no');
    if (value === null || value === undefined || value === '') return t('history.empty');
    const custom = customField(change.field);
    if (custom !== undefined) {
      return (
        customText(custom, value, people as Record<string, { display_name: string }>) ||
        t('history.empty')
      );
    }
    if (change.field.startsWith('custom.')) return t('history.changed');
    if (change.field === 'status' && typeof value === 'string') {
      return statusLabel(t, catalogue.data, value, locale);
    }
    if (
      (change.field === 'priority' || change.field === 'impact' || change.field === 'urgency') &&
      typeof value === 'string'
    ) {
      return scaleLabel(t, catalogue.data, change.field, value, locale);
    }
    if (change.field === 'level' && typeof value === 'string') {
      return levelLabel(t, catalogue.data, value, locale);
    }
    if (change.field === 'closure_code' && typeof value === 'string') {
      return closureCodeLabel(t, catalogue.data, value, locale);
    }
    if (change.field === 'template_id' && typeof value === 'string') {
      const found = templates.data?.find((x) => x.id === value);
      return found === undefined ? t('history.changed') : templateLabel(t, found, locale);
    }
    // Haider, 2026-11-10: where a target stood when the record was restored ("resolution:overdue:10800").
    if (change.field === 'sla_on_restore' && typeof value === 'string') {
      const [kind = '', state = '', seconds = '0'] = value.split(':');
      return slaStanding(t, kind, state, Number(seconds));
    }
    // WP-025: an escalation level that ran ("resolution:2").
    if (change.field === 'sla_escalation' && typeof value === 'string') {
      const [target = '', level = ''] = value.split(':');
      return t('history.sla_escalation', {
        target: t(`sla_target_kind.${target}`),
        level: Number(level),
      });
    }
    // D-201: a level that ran while the licence was read-only: its actions were skipped.
    if (change.field === 'sla_actions_skipped' && typeof value === 'string') {
      const [target = '', level = ''] = value.split(':');
      return t('history.sla_actions_skipped', {
        target: t(`sla_target_kind.${target}`),
        level: Number(level),
      });
    }
    const prefix = CODED[change.field];
    if (prefix !== undefined && typeof value === 'string') return t(`${prefix}.${value}`);
    // A staged record's stage, by its name (QA-2026-11-11 re-check), never its code.
    if (change.field === 'stage' && typeof value === 'string') return stageName(t, value);
    // The fields whose change sent it back for approval again: their names, in a list.
    if (change.field === 'reapproval_restarted' && Array.isArray(value)) {
      return listFormat(value.map((name) => fieldText(String(name))));
    }
    if (OWN_LISTS.has(change.field) && typeof value === 'string') {
      const list = change.field;
      const found = changeSettings.data?.own_lists?.[list]?.find((v) => v.code === value);
      return listValueName(t, locale, list, found, value);
    }
    if (
      (change.field === 'status_reason_code' || change.field === 'assignment_reason') &&
      typeof value === 'string'
    ) {
      return reasonValueLabel(
        t,
        catalogue.data,
        value,
        locale,
        change.field === 'assignment_reason' ? 'reassign' : null,
      );
    }
    if (TIMES.has(change.field) && typeof value === 'string') return dates.format(value);
    if (change.field === 'category_id' && typeof value === 'string') {
      return categoryPath(t, categories.data ?? [], value, locale) || t('history.changed');
    }
    // WP-020e parts: a worklog as person, type and time; a link by its kind only (the other
    // record may be one this reader cannot see, REQ-INC-084 AC3).
    if (change.field === 'worklog' && typeof value === 'object') {
      const log = value as { owner_id?: string; worklog_type?: string; minutes?: number };
      return t('incidents.worklogs.line', {
        person: people[log.owner_id ?? '']?.display_name ?? t('incidents.unknown_value'),
        type: t(`worklog_type.${log.worklog_type ?? 'other'}`),
        duration: t('incidents.worklogs.minutes', { minutes: log.minutes ?? 0 }),
      });
    }
    if (change.field === 'link' && typeof value === 'object') {
      return t(`link_kind.${(value as { kind?: string }).kind ?? 'related'}`);
    }
    if (
      (change.field === 'site_id' ||
        change.field === 'group_id' ||
        change.field === 'task.group_id') &&
      typeof value === 'string'
    ) {
      return units.get(value) ?? t('history.changed');
    }
    if (PEOPLE.has(change.field) && typeof value === 'string') {
      return people[value]?.display_name ?? t('history.changed');
    }
    if (CHANGED_ONLY.has(change.field)) return t('history.changed');
    // The fix in words (QA9-F-05): its text, never the HTML, kept short.
    if (change.field === 'resolution' && typeof value === 'string') {
      const words = plainText(value);
      return words === '' ? t('history.empty') : clip(words, RESOLUTION_WORDS);
    }
    if (typeof value === 'boolean') return t(value ? 'history.yes' : 'history.no');
    if (Array.isArray(value))
      return value.length === 0 ? t('history.empty') : listFormat(value.map(String));
    if (typeof value === 'string' && ISO_TIME.test(value)) return dates.format(value);
    if (typeof value === 'string' || typeof value === 'number') return String(value);
    return t('history.changed');
  };

  /** One change in words: "field: old → new", or "field changed" when neither side has words
   * of its own (QA10-P1-19: never "SLA policy: changed → changed"). */
  const changeText = (change: Change): string => {
    const old = valueText(change, change.old);
    const now = valueText(change, change.new);
    const vague = t('history.changed');
    if (old === vague && now === vague) {
      return t('history.field_changed', { field: fieldText(change.field) });
    }
    return t('history.change', { field: fieldText(change.field), old, new: now });
  };
  const empty = (value: unknown) => value === null || value === undefined || value === '';
  const minutesText = (minutes: number) => {
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return hours > 0
      ? t('incidents.worklogs.hours_minutes', { hours, minutes: rest })
      : t('incidents.worklogs.minutes', { minutes: rest });
  };
  /**
   * One change as a sentence with who did it (Haider, 2026-11-10): "Omar Farooq logged 30 min
   * (Fix)", "Omar Farooq changed Status from New to Assigned"; never a raw "Worklog: (empty) → …".
   * Null for a line that says nothing on its own (a task's title repeated for its changes).
   */
  const sentence = (change: Change, who: string, task?: string): string | null => {
    if (change.field === 'worklog') {
      const log = (change.new ?? change.old) as {
        owner_id?: string;
        worklog_type?: string;
        minutes?: number;
      } | null;
      const type = t(`worklog_type.${log?.worklog_type ?? 'other'}`);
      const duration = minutesText(log?.minutes ?? 0);
      if (change.new == null) return t('work_item.history.unlogged', { who, duration, type });
      const owner = people[log?.owner_id ?? '']?.display_name;
      return owner === undefined || owner === who
        ? t('work_item.history.logged', { who, duration, type })
        : t('work_item.history.logged_for', { who, duration, type, person: owner });
    }
    // Commands written in a mail were set aside (WP-046a S6, lane B): say so, and why.
    if (
      (change.field === 'mail_commands' ||
        change.field === 'mail_cc' ||
        change.field === 'external_problem') && // WP-053 S7a: a monitoring problem's note
      typeof change.new === 'string'
    ) {
      return t(`work_item.history.${change.field}.${change.new}`);
    }
    // D-192: a material edit refused once fulfilment started; the keys, never their values.
    if (change.field === 'edit_refused') {
      return t('work_item.history.edit_refused');
    }
    // D-192: earlier stages' decisions kept into a new round by the system, never re-decided.
    if (change.field === 'approval_kept' && change.new !== null && typeof change.new === 'object') {
      const kept = change.new as { round?: number; stages?: number[] };
      return t('work_item.history.approval_kept', {
        round: kept.round ?? 0,
        stages: listFormat((kept.stages ?? []).map(String)),
      });
    }
    // Sent back for approval again (REQ-CHG-053): one sentence, naming what changed.
    if (change.field === 'reapproval_restarted') {
      return t('work_item.history.reapproval_restarted', {
        who,
        fields: valueText(change, change.new),
      });
    }
    if (change.field === 'link') {
      const kind = valueText(change, change.new ?? change.old);
      return t(change.new == null ? 'work_item.history.unlinked' : 'work_item.history.linked', {
        who,
        kind,
      });
    }
    if (change.field === 'task') {
      if (change.old === change.new) return null; // the task named, its changes follow
      const named = change.new ?? change.old;
      const title = typeof named === 'string' ? named : '';
      return t(
        change.new == null ? 'work_item.history.task_removed' : 'work_item.history.task_added',
        { who, title },
      );
    }
    // An entry added to the conversation (a trigger's note, REQ-RUL-010): "added", never "set
    // Conversation to Private note" (QA P4-08).
    if (change.field === 'conversation_entry' && change.old == null && change.new != null) {
      return t('work_item.history.entry_added', { who, entry: valueText(change, change.new) });
    }
    // A task's own field says which task (its title is the entry's `task` line).
    // Values that are not the reader's to see (a task's extra cost, lane B's #398 review):
    // only that the field changed, never "(empty)".
    // Nothing changed: an item or checklist re-saved as it was read "from X to X" (QA P2-02).
    if (change.old != null && JSON.stringify(change.old) === JSON.stringify(change.new)) {
      return null;
    }
    // Recorded without its values (the major incident's reason and who declared it may be
    // personal data, lane B): that it changed, never "(empty)" (QA P2-10).
    if (change.hidden || (change.old == null && change.new == null)) {
      const named =
        change.field.startsWith('task.') && task !== undefined
          ? t('work_item.history.task_field', { field: fieldText(change.field), title: task })
          : fieldText(change.field);
      return t('work_item.history.changed_only', { who, field: named });
    }
    const field =
      change.field.startsWith('task.') && task !== undefined
        ? t('work_item.history.task_field', { field: fieldText(change.field), title: task })
        : fieldText(change.field);
    const old = valueText(change, change.old);
    const now = valueText(change, change.new);
    const vague = t('history.changed');
    if (old === vague && now === vague) return t('work_item.history.changed_only', { who, field });
    if (empty(change.old) && !FLAGS.has(change.field)) {
      return t('work_item.history.set', { who, field, new: now });
    }
    if (empty(change.new) && !FLAGS.has(change.field)) {
      return t('work_item.history.cleared', { who, field });
    }
    return t('work_item.history.changed', { who, field, old, new: now });
  };
  /** Every change of one entry as sentences, the task they are about named where it matters. */
  const sentences = (entry: IncidentHistoryEntry, changes: Change[] = entry.changes): string[] => {
    const who = entry.actor_name ?? t(`actor_type.${entry.actor_type}`);
    const named = entry.changes.find((c) => c.field === 'task' && c.old === c.new);
    const task = typeof named?.new === 'string' ? named.new : undefined;
    return changes
      .filter((c) => c.field !== REQUESTER_ACTION && !INTERNAL.has(c.field))
      .map((c) => sentence(c, who, task))
      .filter((line): line is string => line !== null);
  };
  return {
    history,
    entries,
    people,
    fieldText,
    valueText,
    changeText,
    sentence,
    sentences,
    whyText,
  };
}
