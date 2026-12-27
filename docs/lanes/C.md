# Lane C

This lane's own file (D-127): only this lane edits it, at every start and finish of a
work package. The index and the rules are in [`docs/LANES.md`](../LANES.md).

## Area

Reports, dashboards and knowledge (knowledge moved from lane B, D-108); the public API and admin
setup (WP-041, WP-042, moved from lane B); AI (WP-037, WP-038, moved from lane B, 2026-11-03);
WP-057 security hardening. Lane C blocks files, permissions, outbound calls, CI and dependencies
(D-175).

## Current WP

**Release 1 verify-and-cite pass, reports and survey admin (2026-12-16, branch
`test/r1-cite-reports-surveys`, no migration).** Each R1 row in the area gets a test that asserts
its acceptance criteria and cites the ID (a partial cite names the AC). Unbuilt criteria go to
the coordinator as sized gaps.

**Also in flight:**
- **WP-047b S4b-1, orders (#981, draft, migration 0251):** reviewed by lane A and the
  coordinator; it waits for its migration turn after lane B's demo chain.
- **WP-047b S4b-2, the portal cart:** plan approved 2026-12-16; built after #981 merges (no
  migration).
- **Portal polish drafts waiting on the product owner:** #966, #973, #974 (migration 0268 at
  its turn), #976.

**Next:** the same pass for people, groups and sites (ADM-001/007/031/032/037/039; the owning
lane reviews), then the AI deployment rows (AI-003/004/058).

## Branch

- `test/r1-cite-reports-surveys` (this pass)
- `feat/wp-047b-s4b1-orders-lanec` (#981)

## Worktree

- `../supportx-v2-cite`
- `../supportx-v2-portal`

## Claimed migration

- **Merged:** 0027, 0029, 0031, 0035, 0036, 0041, 0046, 0048, 0050, 0051, 0055, 0060, 0061,
  0066 to 0069 and 0071. Later ones are in each PR and in `backend/migrations/versions`.
- **Claimed:** 0251 (WP-047b S4b-1, #981) and 0268 (R5-UX-43, #974).

## Claimed decisions

D-100, D-101, D-108, D-110, D-114, D-117, D-119 to D-121, D-124, D-125, D-128, D-183 (merged);
ADR-033, ADR-034.
