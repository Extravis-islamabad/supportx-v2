# Lane A

This lane's own file (D-127): only this lane edits it, at every start and finish of a
work package. The index and the rules are in [`docs/LANES.md`](../LANES.md).

## Area

Incidents chain: incidents, service requests, problems, changes, SLA and automation (WP-048a);
dashboards and survey administration (D-195); organisation's and work items' report projections
(ADR-056).

## Current WP

**Release 1 (2026-12-07): WP-048a, SLA and automation R1.**
- S1 (SLA sites, breach reasons, pause switch; 0229): merged (#747).
- S2 (policy source, strictest on merge, re-apply a new version, pause detail; 0230): #757,
  draft, reviewed; waits for its migration turn.
- S3 (routing by site, failing-rule alerts, automation rights by area, live run log; 0231): #769,
  draft, reviewed; after #757.
- ADR-056 report projections for lane C's reports S6 (0233): #780, draft, approved by lanes B and
  C; waits for its migration turn.
- Polish: #787 (automation's shared 422 builder made public), queued. After #769: the routing
  badge and a record's run log for area admins.

Migration turns follow the coordinator's order (one migration PR in the queue at a time); each
PR's `down_revision` is re-pointed to main's head at its turn.

## Branch

`feat/wp-048a-s2-sla` (#757), `feat/wp-048a-s3-routing-rights` (#769), `feat/adr-056-projections`
(#780), `fix/lane-a-polish-r1` (#787)

## Worktree

`.claude/worktrees/w-s2`, `w-s3`, `w-proj`, `w-polish-r1`

## Claimed migration

Earlier ones merged (0038 … 0229). Open: 0230 (#757), 0231 (#769), 0233 (#780); each re-points
onto main's head before merge.

## Claimed decisions

D-105, D-115, D-129, D-132, D-133, D-138, D-140, D-143, D-144, D-204; ADR-039, ADR-040
