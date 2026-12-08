# Figures about individual people in reports and dashboards

What changed with REQ-DSH-040 (parity 09): reports and dashboards protect figures that say how
one named person performed.

## What is protected

A report or widget shows figures about people when it groups or filters by a person (the
technician, the requester, a release's manager or engineer) **and** shows how they performed:

- SLA breaches, compliance and "at risk";
- times to assign, respond and resolve, and reopens;
- a change's success and implementation time, a release's timeliness and approval turnaround;
- survey scores.

A plain count of work, such as "open incidents by technician", is not protected.

## Who sees them

The right **See per-person measures** (`reports.view_people_measures`) decides:

- **All:** everyone's figures.
- **Group:** the figures on the **records of your own support groups**. The group is the
  record's, not the person's: a technician from another group who worked one of your groups'
  records appears with those records only, and nothing of other groups' records shows. With no
  group, you see none. The built-in Service desk manager role holds it at Group.
- **Without it:** only your own figures, in a report filtered to yourself.

Administrators hold it at All. Releases and CIs have no group, so there Group works like not
holding the right.

## What people without the right see

- The report library and the widget catalogue leave out reports and widgets of other people's
  figures.
- A widget of them on a shared dashboard says **Not available to you**.
- An export of such a report is refused.
- A scheduled report is not mailed to a recipient without the right (the schedule's owner is
  told who was left out). If the owner loses the right, the schedule pauses with that reason.
