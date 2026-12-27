### 2026-12-14 — Panel and releases follow-ups, QA 12-14 (lane C)

Lane C's follow-ups from QA round 4 and the UI/UX pass (R5-UX), on the panel and releases side.
One bundle PR, as the work cycle sets out.

- **R4-28, announcement window:** "Shown from / until" goes through the shared date-time
  formatter ("14 Dec 2026, 22:00"), never the browser's default ("Dec 14, 2026, 10:00 PM").
- **R5-UX-14, reminders on the incident panel:** the panel draws the card and its title, as for
  every other section. It was a card of its own with a 12 px title, 2 px out of line.
- **R4-5, the SR panel's catalogue item:** a placeholder while the item loads, never the cart
  icon with no name. A request with no item doesn't wait on one.
- **R4-21, count charts:** the charts kit ticks in whole numbers when every value is whole
  (`minInterval: 1`): no "0.5 releases".
- **R4-20, release on-time rate:**
  - A deployment with no scheduled end can't be judged. A new reporting field,
    `deployed_late`, makes the denominator "on time or late", so unplanned deployments stay out.
    With only those, there's no rate (none, never 0%). On the stack, REL-3 and REL-5 ran with no
    schedule and read as "0% on time".
  - A report or widget chart whose every value is empty says "Nothing to show yet" instead of
    drawing a made-up 0–1% axis.
- **No change:**
  - R5-UX-15: the quiet "No summary yet" line is deliberate (D-155).
  - R5-UX-37: a requester-only session is sent to the portal by design (D-129; lane B traced it).
  - R5-UX-21: deferred to lane A's shared-table work (R5-UX-18).

**Tests:**
- console: announcements, incidents checklists, requests and reports;
- the charts kit;
- the release reports DB test (`test_r4_20_…`).
