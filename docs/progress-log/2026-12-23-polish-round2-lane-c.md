### 2026-12-23 — Polish round 2: the portal request page and summary lines on approval links (lane C)

Round 2 of Haider's 12-17 UI tickets. R-07, R-11 and R-16 follow in round 2b.

## What changed

- **R-09:** the request's approvals are a white card with one row each:
  - the state;
  - who decided, or who it waits for;
  - when it was decided or asked;
  - the comment, never one marked private.

  Replaced and no-longer-needed rows are left out.
- **R-10:** the steps are a list of done, in progress (the first open step, only while in
  progress) and next, then "N of M steps done".
- **R-12:** the reply box uses the requester's basic toolbar. Attaching files to a portal reply is
  a separate feature (portal replies take no files today).
- **Summary lines on approval links** (lane B, 12-23): the link summary for another kind's
  approval (a purchase order) carries every line the kind's summary port gives, only when this
  person may decide it. Both portal link pages show them. A `date` day is written in the reader's
  format through the new session-free `useDayFormat()`, so the no-sign-in page never asks for a
  session (D-132). The inbox cards and the PO panel are unchanged.
- New labels in en/ar/ur:
  - `portal.approvals_card.asked`
  - `portal.approvals_card.decided`
  - `portal.service_requests.step_now`
  - `portal.service_requests.step_next`
  - `portal.service_requests.steps_done`
