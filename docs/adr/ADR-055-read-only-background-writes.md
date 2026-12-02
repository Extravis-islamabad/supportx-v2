# ADR-055: Read-only licences stop background writes too

- **Status:** Accepted (D-201, 2026-12-02). The shape was approved by the coordinator on
  2026-12-01; the per-path behaviour was decided by Haider as D-201. The build is the shared PR
  first, then one PR per lane for its conversions.
- **Deciders:** Haider (Product Owner), through the coordinator; lane B builds the shared PR
- **Related:** architecture.md §13 (§13.6 licence states); D-201; ADR-017 (the monitoring
  boundary); REQ-AUD-016 (the system log); #660 (MonetX problems gated on the licence)

## Context

- architecture.md §13: read-only mode means "users can view and export their data; **no new
  tickets or changes**. Data is never locked away or deleted."
- Today that's enforced **for HTTP only.** `core/entitlements.py` `_guard` refuses non-GET
  requests when the licence state isn't writable (active or grace). Nothing outside HTTP checks
  it, and `EntitlementService.require_writable` was neither exported nor called.
- Lane B's sweep (2026-12-01) found background writes that a read-only or invalid tenant still
  makes:
  - inbound mail into tickets;
  - automation and workflow runs, and triggers;
  - SLA escalations;
  - directory sync;
  - auto-close, repeat incidents and bulk jobs;
  - jobs queued before the switch;
  - notification, report and loan schedules;
  - the MonetX topology import (gated in #660).
- **How background work finds tenants:** schedule handlers receive `(Database, Settings)` and
  list tenants themselves, about 50 of them with `SELECT audit_tenant_ids()`. Consumers get one
  tenant per event. The SLA and workflow timers run as Temporal activities.

## Decision

### 1. One exported check

`licensing.may_write(tenant_id, session=None) -> bool` (active or grace), plus
`licensing.writable_state(tenant_id, session=None)` for the state and a labelled reason, and
`licensing.require_writable(...)` (403 `read_only_mode`, params `reason`). They're exported from
the licensing package root, and module code never re-derives the rule. Monitoring's own
`writable.py` is removed.

### 2. One way for background work to walk tenants

`app/shared/tenants.py`: `each_tenant(database, *, purpose, when_read_only)`.

- It reads the platform tenant list (as `audit_tenant_ids()` does), closes that session, and
  applies the licence rule per tenant.
- `when_read_only` is **required** on this function, never defaulted. It takes one of three
  policies:
  - `Keep(reason)`, an explicit, reviewed exception whose reason names D-201 or ADR-055;
  - `Skip(PausedCategory)`, where the tenant is left out;
  - `Refuse(PausedCategory)`, for queued-job runners: every tenant comes back as a
    `TenantTurn(tenant_id, writable, state, reason, category)`, and the runner refuses a
    read-only tenant's jobs with `turn.refusal()` (code `read_only_mode`; re-runnable on
    restore).
- Shared code never imports a module (the layers contract), so licensing registers the check as
  a port at import. If no port is registered or no entitlement service is installed, every
  tenant counts as writable, with one warning per process.
- **Logging:** one line per state change per process (`read_only_tenant_skipped`,
  `read_only_tenant_resumed`), never once per run or per row. A metric,
  `supportx_read_only_skipped_runs_total{purpose,category}`, counts skipped tenant runs.
- **The categories** (`PausedCategory`) are reports, surveys, ai, automations,
  topology_import, reminders, queued_jobs and sla_actions. Each has a label in English, Arabic
  and Urdu.

### 3. Consumers

- `ConsumerSpec.when_read_only` is `Keep` or `Skip`.
- With `Skip`, the runner checks the envelope's tenant before the handler. A non-writable
  tenant's event is claimed in `processed_events` with the outcome `skipped_read_only` and its
  event type, recorded in the system log, acknowledged, and never redelivered or replayed.
- Only a transactional consumer can `Skip`, because the claim is the record.
- **One migration** adds `processed_events.outcome` (`applied` | `skipped_read_only`, default
  `applied`, CHECK) and `event_type`.

### 4. Temporal activities

`workers/read_only.py` `guarded(policy, *, purpose, tenant_of, when_skipped)` wraps an activity.

- A read-only tenant's call returns `when_skipped(...)`, a normal result the workflow already
  understands. Nothing fails and nothing retries in a storm, and the workflow code doesn't
  change (no `workflow.patched`).
- The workflow timers use it: `fire` answers False, and `next_wake` answers now + 15 minutes, so
  there's no hot loop.
- The SLA timers are `Keep`.

### 5. Per-path behaviour: D-201 (Haider, 2026-12-02)

- **Keep running:**
  - **Intake:** inbound mail is fetched and creates records, and MonetX alerts create and
    update incidents (the webhook and the problems catch-up). The read-only state blocks people's
    edits, not what arrives.
  - **SLA:** timers keep measuring and their notifications (escalation mails) keep going.
    Automatic actions beyond notifications are skipped, recorded in the record's history as
    "skipped while read-only" (the coordinator's answer 3; no held state).
  - Backups, audit and integrity jobs (sealing, verification, retention), and security jobs
    (session and key rotation, lockouts, sign-in address checks).
  - Security and account mail (sign-in, MFA, password, security notices).
  - **Directory sync, all of it.** It's a security path: leavers must still be disabled (the
    coordinator's answer 2).
  - **Consistency consumers**, which would otherwise drift permanently (answer 4).
- **Pause** (`Skip`):
  - scheduled reports;
  - survey sending;
  - AI (summaries, suggestions, indexing);
  - automations and workflows that change records;
  - knowledge reminders, and the other reminders and notices (work items, asset loans and
    warranty; answer 6);
  - the MonetX topology import. It changes CI records in the background, so it's record-changing
    automation, not intake (the coordinator's ruling, 2026-12-02). It catches up on restore at
    its normal rate.
  - Anything else not on D-201's keep list.
- **Refuse:** queued jobs (imports, bulk, merges) are refused **at run time** with a labelled
  reason the admin sees, and can be re-run after restore (answer 1).
- **Public exempt routes** (unsubscribe `/stop`, invitation accept, vendor grant open) stay
  allowed.

### 6. No burst on restore

When writes return:

- an automation or SLA action that came due during read-only, and whose moment passed **more
  than 24 hours ago** (`RESTORE_WINDOW`, `stale_on_restore`), is not run. It's recorded in the
  record's history as "skipped while read-only" (a labelled code, with the due time);
- one still inside the window runs as normal;
- mail fetch and the topology import catch up **at their normal rate limits**, never all at once.

### 7. Skipped events stay findable

- Each consumer skip keeps its **event ID, event type, consumer, tenant and time** on its
  `processed_events` claim, for the claims' retention (30 days by default; the coordinator's
  answer 5: no new table).
- The system log (REQ-AUD-016) gets one entry per consumer, event type and state per hour,
  carrying the first skipped event's ID (`licensing.read_only.events_skipped`, IDs and codes
  only).
- Skipped events are **not replayed** on restore. Replaying a stale "ticket updated" or
  "approval due" event after days would act on a world that has moved on.

### 8. Visibility

- Admins (`licence.manage`) see **one banner** listing what is paused:
  `GET /api/v1/entitlements/paused` answers `{writable, state, state_reason, paused}`, and the
  read-only banner shows the list.
- Metrics count skipped tenant runs per schedule and skipped events per consumer.

### 9. The trim (the coordinator, 2026-12-02)

- `when_read_only` **defaults to Keep** on `ConsumerSpec` and `ScheduleSpec` for existing code.
  Only the paused and refused paths are converted, one PR per lane.
- The guard test (`backend/tests/test_read_only_guard.py`) makes **new** schedules and consumers
  declare a policy. Existing ones sit on an allow-list that counts as Keep, with no ratchet.
- The Temporal wrapper is used only for workflow automations.

## Consequences

- One rule everywhere, and new background code can't forget it: the guard test, plus the
  required `when_read_only` on `each_tenant`.
- Restore is safe and lossless: mail is fetched, sync and automation catch up, and cursors
  weren't moved.
- Existing schedules and consumers stay Keep until their lane converts them, so until then
  §13's rule is enforced only where a conversion has landed. The per-lane PRs follow this one.
- Read-only tenants still use some compute (the per-run check), which is negligible next to
  the work skipped.
- The "24 hours on restore" rule can't tell a read-only gap from an outage, because licensing
  doesn't record when read-only started. It applies to the actions converted under it only.

## Alternatives rejected

- **Each path checks for itself:** that's how we got here (`has_feature` alone looked right).
- **A database-level write block** (a role or a trigger): it can't tell a person's action from
  an allowed exception (security mail, measuring clocks), and it fails with raw errors, not
  labelled reasons.
- **A `skipped_events` table** kept as long as the system log: rejected for extending
  `processed_events` (answer 5).
- **Do nothing for background work:** that contradicts §13's "no new tickets or changes".
