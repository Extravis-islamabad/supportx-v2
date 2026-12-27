### 2026-12-14 — D-224: an update target can follow its resolution calendar (lane A)

Haider's item 91 (D-224), WP-048a; migration **0245** on 0243. It was built on D-223's 0244;
the coordinator re-ordered the line on 12-15 (D-223 waits on Haider and does not hold it), so
0245 now follows #898's 0243 directly. Lane B reviews the migration, lane C the editor.

- **Domain:** `TargetRow.source` may be None on an update row ("same as resolution");
  `targets_for` gives such a row its priority's resolution row's source and fixed calendar (else
  the all-priorities row, else the site). Saving None on another kind is refused
  (`same_as_resolution_update_only`).
- **Clock:** unchanged beyond that; each window's `sla_targets.calendar_id` records the calendar
  it ran on.
- **API and editor:** `source: null` on update rows; the console editor offers "Same as
  resolution", the default for a new update row (labels in English, Arabic and Urdu).
- **0245:** `sla_policy_targets.source` nullable, its checks adjusted, no data step (existing
  rows keep their source); the downgrade is refused while a row follows resolution.

**Tests:** domain (4), SLA unit tests (212), the policy editor (39), DB tests for the clock and
the refusal, and the migration's up, down, up and refusal (run in the slot).
