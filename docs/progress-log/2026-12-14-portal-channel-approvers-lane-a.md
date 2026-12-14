### 2026-12-14 — R4-1: the portal record channel follows the portal's read rule (lane A)

**Bug (lane C's QA round 4, Major):** an approver could open the request they were asked about in
the portal, but its live channel (`t:{tenant}:portal_wi:{id}`) refused them (403), so the page
said "live updates paused" and retried about twice a minute.

**Fix (the coordinator's option a; lane B blocks the review):**
- `portal.readable()` is the portal's one read rule, used by the record's GET and by the channel
  (§11.2): the requester-side reaches (own, reports, department, site), then a named approver,
  then reach `all`, and it says when only `all` reached the record.
- The channel admits whoever reads the record on the requester's side, including named
  approvers. Staff, who read it only through reach `all`, stay on the record channel (WP-028 D4).
- **Behaviour change:** an approver whose row was replaced (REQ-SR-042), or whose stage was
  skipped, no longer counts as named: they lose the read, the channel and attachments.

**Tests:** `tests/db/test_portal_channel_approvers.py` (requester, approver, replaced approver,
unrelated requester, other tenant; reports, department and site viewers with and without their
reach; staff refused; payloads IDs, field names and version only, and a private note publishes
nothing). The portal incidents, changes and approver-view suites, modify-approvers, requester file
access and the work_items unit tests pass.
