### 2026-12-09 — REQ-NTF-025: send a notification by hand (lane A, Release 1 scope)

**Scope (the coordinator, 2026-12-09):** from problems and changes, to the requesters or
technicians of their linked incidents. No migration. Review: lane B (it sends mail). Post-R1
under REQ-NTF-025:
- followers and people-picker recipients on problems and changes (they need those types'
  notification sources);
- notify from requests and incidents;
- a dedicated `*.notify` permission.

**Built:**
- **`manual_notify`, one service:**
  - Only incidents the sender may see count, and each person is counted once.
  - **Requesters** get one public reply on one of their own incidents: their most recent open
    one, else their most recently resolved one, never a closed one (a reply would reopen it).
    A reply template is filled for that incident, in the requester's language; free text is
    sanitised like any reply.
  - **Technicians** get one `WorkItemManualNotice` (IDs only) on one of their incidents. It maps
    to the incident source's `incident.manual_notice` (required, recipients named in the
    event), so the engine checks access and the language, sends through lane B's
    `queue_mail` and writes the delivery log. The text is plain (markup stripped).
- **Routes:** `POST /{problems|changes}/{id}/notify/preview` (the counts to confirm) and
  `POST …/notify`.
  - Edit right; `expected_count` must match, else 409 `notify_count_changed`.
  - At most 500 people (409 `notify_too_many`).
  - 10 sends per person per 10 minutes, closed when the limiter is down.
- **AC1:** each linked incident's requester once, in their language (template).
- **AC2:** the problem's or change's history has an automation entry (`manual_notification`,
  sets and counts), so it lists under the History tab's system filter; problems have no
  conversation tab yet (the coordinator's Q1). The audit log has `work_item.notified` with the
  counts, never an address.
- **SLA-006 (#852):** a requester's reply is a staff public reply, so it counts as a public
  update and may meet a first response. It never changes the incident's status.
- **Console:** "Notify" on problems (the record actions) and changes (beside the moves). The
  dialog has the sets, a subject, and a reply template or free text; it previews the count and
  confirms it. History has a why-line; labels in en/ar/ur.

**Tests:**
- `tests/db/test_manual_notify.py`:
  - each requester once, on the open incident before a resolved one, with a resolved-only
    requester staying resolved;
  - a closed-only requester left out;
  - technicians one notice each (IDs only);
  - a moved count 409, the cap 409, a non-editor 403;
  - the history entry and the audit counts.
- Vitest: the preview-then-confirm flow sends `expected_count`.
