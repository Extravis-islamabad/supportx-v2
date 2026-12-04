# Reports on anonymous surveys

An anonymous survey promises the people who answer it that their answers are not traced back to
them. Reports on survey results keep that promise in four ways (D-199, D-202, D-203):

- **Small groups are hidden.** A group (a row of a report, a slice of a chart) that holds fewer
  responses to an anonymous survey than the minimum is not shown, and neither are the report's
  totals then, as they would give it away. The minimum is 5 by default; a survey admin can raise it,
  or lower it to 3, in the survey settings. A report says when something was hidden.
- **Dates come in whole weeks or longer.** Reports that can include an anonymous survey filter
  dates only by last week, this month or last month, and group dates by week, month, quarter or
  year. Other date filters (this week, the last N days, a single day, chosen dates) are refused
  with an explanation. A report that keeps to surveys that are not anonymous has no such limit.
- **Only finished weeks count.** Such a report counts only what was answered (or, for response
  rates, sent) before the start of the current week: the tenant's first day of the week, in the
  tenant's time zone. This week's answers appear once the week is over, so two runs in the same week
  never differ by one new answer. "This month" therefore means the month's finished weeks, and the
  built-in survey reports show last month. Whether an earlier sending has been answered is counted
  as of now: it says that someone answered, never what.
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
- **Time zones are not a way round it.** For reports that can include an anonymous survey, every
  date boundary (the finished-weeks cut-off, last week and the months, and week or month
  groupings) is in the tenant's time zone (UTC when none is set), whatever the viewer's own time
  zone, so running the same report from another time zone gives the same result.

Keep the people who may see survey results (`surveys.view_results`) to those who need them.
