# Lane B

This lane's own file (D-127): only this lane edits it, at every start and finish of a
work package. The index and the rules are in [`docs/LANES.md`](../LANES.md).

## Area

Assets, CMDB, software, purchase and contracts (file 07): WP-049, 050, 051, 052, 053, 054; the
licence core and the offline installer (WP-013, WP-014c); knowledge V1 (WP-060, D-195); the
platform: identity, sign-in, sessions, MFA, secrets, mail and CI. Lane B blocks the review of
every PR, in any lane, that touches identity, sign-in, sessions, MFA, secrets or security (D-149,
D-175). Notifications V1 moved to lane A, and sign-in, security and audit V1 to lane C (D-149);
WP-064 S3-S4 moved to lane A (D-175).

## Current WP

**WP-054, purchase and contracts (approved 2026-12-14):**
- S1 = migration 0246, the contract record. S1a, the backend, is draft #934; S1b, the frontend,
  follows once S1a is on main.
- S2 = 0247: renewals, notifications, templates, contracts on work items and on CIs (REQ-CMDB-022).
- S3 = 0248: cost centres and GL codes, in organization.
- Plan: `~/Extravis/plans/wp-054-plan-lane-b.md`.

**WP-053 (CMDB):** closed out on 2026-12-14. Every V1 requirement is built except REQ-CMDB-022,
which goes into WP-054 S2. The requirements no QA round has covered yet are with lane C for its
round 5.

**After WP-054:** WP-052 (software assets), then WP-050 and WP-051 (discovery, remote assistance).

**Merged on 2026-12-14:** #922 (secrets off the command line).

**In the queue, or waiting for it (12-14):**
- #924: a deleted key field told apart from a corrupt key;
- #925: an earlier run's activation Job ignored;
- #926: image references with a registry port;
- #923: `up`'s licence wording;
- #929: an imported licence no longer "refused" at start;
- #931: the covers bundle;
- this R4 polish bundle.

## Branch

- `feat/wp-054-s1-contracts` (#934)
- `fix/lane-b-r4-polish-1214` (this bundle: R4-15, 18, 19 and 25, the WP-053 close-out, this file)

## Worktree

- `../supportx-v2-contracts`, `../supportx-v2-r4polish`

## Claimed migration

0246, 0247, 0248 (WP-054 S1-S3; each at its turn after lane A's 0243 → 0244 → 0245).

## Claimed decisions

None open. Past ones are in `docs/DECISIONS.md`.
