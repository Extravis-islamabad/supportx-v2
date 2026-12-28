### 2026-12-29 — ADR-060 follow-ups: the final decider, and a kind's own refusal audit (lane B)

**Scope.** Two gaps found while building WP-065 B9 (disposal approval), in the subject-approvals
engine (ADR-060). Lane C reviews the engine and the audit side; shape agreed with them first.

**Built.**
- `work_items.approval.decided` carries `decided_by` (additive, default null; an ID only): the
  person whose vote completed the round. All: the last approval or the first rejection; any: the
  first vote either way; majority: the vote that reached it or made it unreachable, and on an
  even split (no tie chair for subject kinds yet, D-146) the vote that made the split; across
  stages, the last stage's deciding vote; an administrators' row, the administrator. Null when no
  person's vote closed it (a cancel). Consumers treat a missing field as null (old events).
- A money kind's own-side decision refused (`approval_own_side`) is audited under the kind's
  own action (`purchase_order.approval_own_side`; B9 registers the disposal one), outcome
  refused, as ONE entry written by the error observer after the rollback, the route's action
  kept as `route_action`. An action missing from the catalogue keeps the generic entry, naming
  it. Every other refusal is logged exactly as before.
- ADR-060 §3 names `decided_by` (detail only; the decision is unchanged).

**Tests.** DB: the decider under each rule, across stages, for an administrator and a cancel;
one audit entry under the PO action, read after the 403; other refusals unchanged; the PO
consumer with an old event without the field, twice. Unit: the action swap and its fallback.

**Next.** B9's disposal consumer reads `decided_by` once both are on main.
