### 2026-12-09 — Lane A polish: SLA warning through a pause, re-apply count, the IT desk's code

From the Chrome QA rounds of 2026-12-08 (reports in supportx-daily). No migration. Reviews: lane B
for the desk part (organisation), one review for the rest (coordinator).

**Built:**
- **F4 (SLA, REQ-SLA-019):** a target already past its warning point lost "warning" on any pause
  or resume (`clock._store` cleared `warned_at` whenever `warning_moment()` was None, which it also
  is past the point), so lists and counts of at-risk records missed it until the breach. A warning
  given now stays given through pauses (`_warning_after_change`); one not yet given past the point
  comes once, from the timer, when the clock runs. No second warning event is ever sent (the only
  sender, `timers._fire_clock`, needs `warned_at` empty): DB tests for both cases.
- **F3 (SLA, REQ-SLA-031):** the re-apply confirmation says how many open records would move and
  to which version, counted when it opens (`GET …/policies/{id}/reapply-count`, `sla.manage`,
  the same selection the job uses, nothing runs). With none behind, it says so and offers no
  start. Labels in English, Arabic (all six plural forms) and Urdu.
- **Default desk 500 (organisation):** a tenant whose live desks already held the code "it" (made
  by hand before the default existed) got a 500 on first need of the IT desk: the insert did
  nothing on the code clash. The IT desk now takes the first free code (`it_2`, `it_3`, …). Two
  first reads at once still make one desk (the second insert waits on the unique index and does
  nothing). Not widened into follow-up 14 (reads that write), per lane B.

**Checks:** ruff, mypy, console tsc, labels and console Vitest for the touched screens; DB tests
`test_default_desk.py`, `test_sla_timers.py`, `test_sla_s2.py` in the heavy slot.
