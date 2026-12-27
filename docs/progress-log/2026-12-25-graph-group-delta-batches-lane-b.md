### 2026-12-25 — Entra group delta: Graph's own filter, in batches of 50 (lane B)

**Scope.** Polish item from the D-243 audit (coordinator, 12-24): `groups/delta` was sent
`$filter=id in ('a','b')`, which Graph's group delta doesn't support; it takes `id eq 'a' or
id eq 'b'` with at most 50 IDs per request. A connector may name up to 200 groups (100 scope
groups and 100 mapped ones).

**Built.**
- `infra/graph_directory.py`: the `eq … or …` filter; more than 50 groups in one call is refused
  (ValueError); a batch with no real Graph ID sends nothing, because an empty filter would read
  every group in the directory.
- `domain/directory.py`: `group_batches` (sorted batches of 50, the same set always batches the
  same) and the per-batch delta links as JSON in the existing `groups_delta_link` text column, no
  migration. Anything unreadable, including the single link stored before, reads as no links: that
  batch reads in full once, which is safe (a member applied twice changes nothing).
- `service/directory_sync.py`: one round per batch with that batch's own link; a batch with no
  stored link (new groups, scope or mappings changed) counts as a full read for `mapped_groups`.
- The fake Graph now parses `id eq … or …` and refuses `in (…)` and more than 50 IDs.

**Tests.** Domain: batching and link round-trip. Client: 120 groups in three batches with Graph's
filter, over 50 refused, an ID-less batch sends nothing. DB (`test_directory_sync.py`, 17 passed):
100 scope groups sync in two batches with two stored links; a member leaving a group in the second
batch is disabled on the next run, one request per batch from its own link. tests/test_*.py 1387
passed.
