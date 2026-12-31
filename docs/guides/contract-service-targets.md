# Contract service targets and the vendor scorecard

A contract can state how quickly the vendor must respond to tickets and resolve them. The vendor
scorecard then shows how often they met those targets.

## Setting the targets

1. Open the contract and choose **Edit**.
2. Under **Service targets**, enter:
   - **Response target (calendar hours)**: the most hours allowed between a ticket being raised
     and its first response. The first response is the first reply or public note from a member
     of staff, never from the requester. Your administrator can change which of these count, for
     each kind of ticket. A ticket resolved before anyone responds counts as responded when it was
     resolved.
   - **Resolution target (calendar hours)**: the most hours allowed between a ticket being
     raised and it being resolved.
3. Save.

Both are optional. Leave a box empty when the contract sets no target for it; an empty target is
never read as zero. Each must be a whole number from 1 to 8,760 (one year), and the response
target can't be longer than the resolution target.

**Calendar hours** run day and night, at weekends and on holidays, and they don't pause while a
ticket is on hold. That's how the contract's own hours are counted, so the clock is different
from your SLA policies, which may use working hours.

A renewed contract keeps its targets.

## Which tickets count

The tickets **linked to the contract** count: incidents and service requests, linked from the
ticket's **Contracts** section. A ticket is counted in the period it was **raised** in.

Each ticket is measured twice, once for response and once for resolution:

| The contract… | The ticket is measured against… |
|---|---|
| sets that target | the contract's target, in calendar hours |
| doesn't set that target | the ticket's SLA policy, if it has one |
| …and the ticket has no SLA policy either | nothing: it's left out of that measure |

So a contract that sets only a resolution target still has its response measured by the
tickets' SLA policies.

A ticket is:

- **Met**, when it was answered or resolved within the target.
- **Missed**, when it was answered or resolved late, or when it's still open and the target
  has already passed. An ignored ticket counts against the vendor straight away; it doesn't
  wait to be closed.
- **Open**, when it's still within its target. Open tickets aren't counted yet.

A ticket that's paused under its SLA policy stays open.

A ticket that's cancelled, or closed without being resolved, is judged at the moment it ended,
whether it's measured by a contract target or by its SLA policy:

- if it had already passed its target, it counts as **missed**;
- if it was still within its target, it's **left out**, because the vendor never had the chance
  to miss or meet it.

A service request rejected while it waits for approval ends this way too.

For a ticket measured by its SLA policy, the same applies when a change to the ticket means the
policy no longer sets that target.

## On the vendor scorecard

Each vendor's scorecard shows:

- **Responded within target** and **Resolved within target**: the share of measured tickets that
  met their target. Under each, you'll see how many tickets were measured by contract targets
  (calendar hours), how many by SLA policy, and how many were left out.
- **Resolved within SLA (incidents)**, the existing measure: incidents on the vendor's assets,
  whether or not they're linked to a contract, measured by their SLA policy.

If a vendor has two contracts and a ticket is linked to both, the ticket counts once for the
vendor, against the stricter target.

A vendor with no measured tickets shows "No tickets measured", never 0% or 100%.

Scorecards are calculated every night. An administrator can choose **Recalculate now** on the
vendor's **Scorecard** tab.

## On the contract

The contract's **Service targets** panel shows the last 90 days for that one contract: met,
missed and open tickets for each target, and how many were measured by the contract's targets or
by SLA policy. It updates as soon as a ticket is linked or unlinked, or the contract's targets
change. A linked ticket's own progress (a reply, a resolution) shows the next time the page loads.

## Who can see what

Anyone who can view contracts sees the targets and the panel. The scorecard follows its own
rights, as it does today. The tickets themselves are never listed on the scorecard: it shows
counts only.
