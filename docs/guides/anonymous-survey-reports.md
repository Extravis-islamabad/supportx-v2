# Reports on anonymous surveys

An anonymous survey promises the people who answer it that their answers are not traced back to
them. Reports on survey results keep that promise in three ways (D-199, D-202):

- **Small groups are hidden.** A group (a row of a report, a slice of a chart) that holds fewer
  responses to an anonymous survey than the minimum is not shown, and neither are the report's
  totals then, as they would give it away. The minimum is 5 by default; a survey admin can raise it,
  or lower it to 3, in the survey settings. A report says when something was hidden.
- **Dates come in whole weeks or longer.** Reports that can include an anonymous survey filter
  dates only by this week, last week, this month or last month, and group dates by week, month,
  quarter or year. Other date filters (the last N days, a single day, chosen dates) are refused
  with an explanation. A report that keeps to surveys that are not anonymous has no such limit.
- **Every run is audited.** Running such a report on screen, exporting it, or receiving it as a
  scheduled or e-mailed report records who ran it, over which surveys, and with which filters and
  groupings, in the audit log (`report.anonymous_survey_run`). The entry never holds an answer.

Records exports never list an anonymous survey's responses.

## What this does not cover

Anonymity protects against casual identification, not against a determined manager comparing
overlapping reports:

- **Comparing runs.** Two reports that overlap (an ungrouped total against grouped runs, or the
  same week before and after a response arrives) can still be subtracted from each other to
  narrow down a small group. The audit log shows who ran which reports.
- **Time zones.** Week and month groupings follow the viewer's time zone. Running the same report
  in two time zones moves the boundaries by a few hours, which can narrow a group in the same way.

Keep the people who may see survey results (`surveys.view_results`) to those who need them.
