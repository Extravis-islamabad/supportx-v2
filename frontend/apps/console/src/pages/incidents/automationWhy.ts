import { useListFormat } from '@supportx/labels';
import { useLabel } from '@supportx/ui';

type People = Record<string, { display_name: string; email: string } | undefined>;

/** History entry kinds the save path writes (rules, routing, assignment, the matrix). */
export const SAVE_PATH_KINDS = new Set(['business_rule', 'routing', 'auto_assign', 'matrix']);

/**
 * Which automation made a change, and why (REQ-WI-004, WP-029): never a bare "automatic". Shared
 * by the History tab and the record's Automation tab (QA WP-029 C3).
 */
export function useAutomationWhy(): (
  automation: Record<string, unknown>,
  people: People,
) => string {
  const t = useLabel();
  const listFormat = useListFormat();
  const UNAVAILABLE = new Set(['inactive', 'away', 'not_in_group']);
  return (automation, people) => {
    const text = (value: unknown) => (typeof value === 'string' ? value : '');
    const step = stepWhy(automation, people);
    // D-154 "rules": the person the step names could not be put on it; say why.
    const unavailable = text(automation.unavailable);
    if (!UNAVAILABLE.has(unavailable)) return step;
    const name = people[text(automation.person_id)]?.display_name ?? t('automation.someone');
    const why = t(`automation.why.unavailable.${unavailable}`, { name });
    return step === '' ? why : `${step} · ${why}`;
  };
  function stepWhy(automation: Record<string, unknown>, people: People): string {
    const text = (value: unknown) => (typeof value === 'string' ? value : '');
    switch (automation.kind) {
      case 'business_rule':
        return t('automation.why.rule', { name: text(automation.rule) });
      // A trigger's change or note names the trigger, as rules are named (QA P4-08).
      case 'trigger':
        return t('automation.why.trigger', { name: text(automation.trigger) });
      case 'routing':
        if (automation.reason === 'rule') {
          return t('automation.why.routing_rule', { name: text(automation.rule) });
        }
        if (automation.reason === 'entry') return t('automation.why.routing_entry');
        // REQ-ASG-013: a group serving the record's site; a category group that does not serve
        // it is still the category's choice, and the line says so.
        if (automation.reason === 'site') return t('automation.why.routing_site');
        if (automation.reason === 'category') {
          return t(
            automation.serves_site === false
              ? 'automation.why.routing_category_other_site'
              : 'automation.why.routing_category',
          );
        }
        return t('automation.why.routing_fallback');
      case 'auto_assign': {
        const method = t(`assign_method.${text(automation.method)}`);
        const loads = automation.loads as Record<string, number> | undefined;
        const line =
          loads === undefined
            ? t('automation.why.assigned', { method })
            : t('automation.why.assigned_loads', {
                method,
                loads: listFormat(
                  Object.entries(loads).map(
                    ([user, load]) =>
                      `${people[user]?.display_name ?? t('automation.someone')} ${String(load)}`,
                  ),
                ),
              });
        // REQ-ASG-015 AC1: who was considered and why; the server sends it to automation admins
        // only (the coordinator), so for everyone else the line ends here.
        const considered = automation.candidates as
          { user_id: string; outcome: string }[] | undefined;
        if (considered === undefined || considered.length === 0) return line;
        const who = listFormat(
          considered.map(
            (c) =>
              `${people[c.user_id]?.display_name ?? t('automation.someone')} (${t(`assignment_candidate.${c.outcome}`)})`,
          ),
        );
        return t('automation.why.with_considered', { line, who });
      }
      case 'matrix':
        return t('automation.why.matrix');
      case 'manual_notification': // REQ-NTF-025: counts only, never who
        return t('automation.why.manual_notification', {
          requesters: typeof automation.requesters === 'number' ? automation.requesters : 0,
          technicians: typeof automation.technicians === 'number' ? automation.technicians : 0,
        });
      case 'auto_move':
        return autoMove(t, text(automation.rule), text(automation.action));
      case 'sla_escalation': // WP-025: an SLA escalation level's action
        return t('automation.why.sla_escalation', {
          target: t(`sla_target_kind.${text(automation.target)}`),
          level: typeof automation.level === 'number' ? automation.level : 0,
        });
      default:
        return '';
    }
  }
}

/** What the requester did, from history's `requester_action` change (WP-020f QA BUG-03). */
export const REQUESTER_ACTIONS = new Set([
  'requester_reply_resumed',
  'requester_reply_reopened',
  'requester_confirmed',
  'requester_rejected',
  'requester_canceled', // WP-046b S5: cancelled from the portal
]);

/**
 * Why the requester's own act moved the record (REQ-INC-051, 096, 098). It is theirs, not
 * automation, so history shows it as a person's change with this line (QA BUG-03).
 */
export function useRequesterActionWhy(): (action: unknown) => string {
  const t = useLabel();
  return (action) =>
    typeof action === 'string' && REQUESTER_ACTIONS.has(action)
      ? t(`automation.why.${action}`)
      : '';
}

/**
 * A status move the system made (WP-020f): nobody answered (auto-close) or the incident was
 * assigned (REQ-INC-096, D-107). Entries before the BUG-03 fix filed the requester's acts here too.
 */
function autoMove(t: ReturnType<typeof useLabel>, rule: string, action: string): string {
  switch (rule) {
    case 'requester_reply':
      return t(
        action === 'reopen'
          ? 'automation.why.requester_reply_reopened'
          : 'automation.why.requester_reply_resumed',
      );
    case 'requester_confirmed':
      return t('automation.why.requester_confirmed');
    case 'requester_rejected':
      return t('automation.why.requester_rejected');
    case 'auto_close':
      return t('automation.why.auto_closed');
    case 'assignment':
      return t('automation.why.assignment_move');
    case 'fulfilment': // WP-030 s3: the last required fulfilment task was done
      return t('automation.why.fulfilled');
    case 'first_task': // D-154c: its own people ticked the first fulfilment task
      return t('automation.why.first_task_started');
    default:
      return '';
  }
}
