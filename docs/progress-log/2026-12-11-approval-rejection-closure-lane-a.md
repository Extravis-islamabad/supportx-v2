### 2026-12-11 — An approval rejection closes with a code of its own (lane A, Major)

Found while building 0243. With the default closure rules (a closure code required to close), a
change's acceptance or CAB rejection was refused (422 `closure_rules`): the system move into the
closed `submission_rejected` or `cab_rejected` asked for a code no decision can give, so a change
could not be rejected. A request's rejection closed it with no code at all.

- **Seed v8** (on #883's v7) adds the closure code "approval_rejected" to changes and requests
  where it is missing. It is not "rejected", which is a release's own code that people choose.
- **The move:** a change's rejection carries it through `system_stage_move` (a `MoveInput` flag,
  as `requester_confirmation` guards "confirmed_by_requester"), so the closure rules still run and
  are met. A request's rejection sets it in `decided_move`, with a history line. Both work even
  where an admin retired the code.
- **Never chosen:** a person who sends it gets 422 `system_only` (labels in en/ar/ur). The close
  dialog and bulk close don't offer it; the record, history and reports show "Rejected at
  approval".
- **Not affected:** a release's approval rejections land in open statuses; an incident's approval
  never moves its status. Merge and convert keep no code (PROGRESS known gap). The change success
  rate counts implementation outcomes only.
- **Tests:** 4 DB tests (`tests/db/test_approval_rejection_closure.py`) with the default closure
  rules, and a console unit test.
