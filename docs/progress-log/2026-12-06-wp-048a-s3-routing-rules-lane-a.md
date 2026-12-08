### 2026-12-06 — WP-048a S3: routing by site, failing-rule alerts, automation rights by area (lane A)

**Built** (stacked on S2 #757; migration 0231 on 0230):
- REQ-ASG-013: routing's `site` step. With no rule, entry point or category match, a record with a
  site goes to the active group serving it, first by name. A category group that does not serve
  the site still wins, and the explain line says so. Organization exports `groups_serving_site`.
- REQ-RUL-031: the area rights `incidents.manage_automation`, `requests.`, `problems.` and
  `changes.`, with the same defaults as `automation.manage`, which stays "every area" plus the
  cross-area set-up. Every write decides the area from the stored row. `start_workflow` needs
  `automation.manage`. Routing rules now refuse conditions on fields the author cannot see, as
  rules and triggers already did. No role row changes on upgrade; lane B blocked the rights.
- REQ-RUL-027: three failures of one trigger within an hour tell its admins (the area's right and
  `automation.manage`) once an hour, naming the rule and the area only. A tenant-wide run log is
  filtered by the viewer's areas.
- REQ-RUL-008: a record-type picker in Admin › Automation (incident, request, problem, change).

**Not live:** the run log refreshes every 30 s; no event is published per run.
