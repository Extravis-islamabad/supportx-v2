### 2026-12-09 — WP-056 S2c: a group's own notifications (lane A)

**Built** (migration **0240**, at the coordinator's turn; reviews: lane B blocking, plus lane B
for the 3-line mount in its organisation drawer):
- REQ-NTF-026: a support group subscribes its members, or only its head (its lead), to "new
  record in the group" and "record in the group updated", for incidents and problems.
  - Each group has one row in `notification_group_subscriptions` (RLS; an event-to-audience map;
    one version, If-Match). The API is `GET/PUT /notifications/groups/{id}/subscriptions`,
    behind `notifications.manage`, audited and broadcast live.
- AC1: the engine adds the group's subscribers beside the rule's own recipients, even while the
  event's shipped rule is off, so there is no hidden switch. The actor is still left out unless
  the rule says otherwise.
- AC2: only a tenant rule saved as **off** stops a subscription. The group's section shows the
  event as off, with the reason.
- The coordinator's conditions: "updated in group" is off by default and the section warns that
  every update reaches the whole audience. It counts only saves that left a history entry, never
  a system field or version bump (`saved_with_history`).
- Lane B's notes:
  - a burst of edits within 10 minutes sends one message per person; the rest are logged as
    `coalesced`;
  - the head is resolved through organization's public interface (`unit_heads`);
  - a removed group is skipped when its people are resolved, and organization's group-changed
    event clears its row;
  - the console section (`GroupNotificationsSection`) has its own save and version, apart from
    the group's form, hides itself without `notifications.manage`, and is mounted only for an
    existing group.
- New events `incident.updated_in_group` and `problem.updated_in_group`, each with its shipped
  message. `RecordContext.group_id` lets sources name the record's group. Labels are in English,
  Arabic and Urdu.

**Tests:** `tests/db/test_group_subscriptions_api.py`:
- AC1, the members told with no other setting;
- head only;
- updates with history notify once per burst;
- a removed group is skipped and cleared;
- AC2, a rule turned off blocks the subscription and says so;
- If-Match and unknown events refused;
- RLS.

Console Vitest covers the save with If-Match, the "turned off" case, and the section hidden
without the permission.
