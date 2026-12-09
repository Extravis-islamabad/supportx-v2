### 2026-12-09 — WP-056 S2a: old notifications removed automatically (lane A)

**Built** (no migration; one review):
- REQ-NTF-003 AC3, REQ-NTF-028 AC3: the spec says "removed automatically", so the job deletes
  (coordinator's condition 4). Appendix A periods: notification-centre entries after 90 days,
  the delivery log after 180. A delivery still on its way (`queued`, or `waiting` for outgoing
  mail to be set up) is never removed by age alone; only sent, failed and suppressed ones go.
- `notifications/service/retention.py`: a daily `ScheduleSpec` (`notifications__retention`),
  every tenant in its own session (RLS) through `each_tenant`, kept running while the licence is
  read-only (D-201 housekeeping). 5,000-row batches, each its own transaction, so a large tenant
  never holds one long lock (lane B). Work item history is never touched.
- A run that removed anything writes one audit entry per tenant
  (`notification.retention_purged`, DATA) with the counts and the periods, as `ai.calls_purged`
  does (D-131). Labels in English, Arabic and Urdu.

**Tests:** `tests/db/test_notification_retention.py`: the age boundaries (89/91 and 179/181
days), finished vs queued and waiting deliveries, another tenant untouched, the audit entry's
counts, and no entry for a run that removed nothing.

**Lane B's review (#841):** rule c: a run that removed entries records `NotificationsPurged`
(counts only, no IDs) in the same transaction as the audit entry, routed to a coalesced tenant
broadcast `notifications.purged`; the console's notification centre refetches its list and badge
(Vitest). One tenant's failing purge is logged (tenant and error type) and the others still run
(unit test).
