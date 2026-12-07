### 2026-12-04 — INT-045 MonetX scope by site, Release 1 part (lane B)

**Built.** Sites only (the coordinator's ruling: there is no customer entity, so AC2 waits for
customers). Migration 0227 adds `monitoring_policies.default_site_id` (no FK: sites are
organization's, checked on save through `existing_unit_ids`). A problem's incident takes the
first mapped site of its devices' MonetX host groups, then of its own groups, else the policy's
default. Work items' entry point (lane A's `external_problems.py`, rule 8 OK from lane A) sets
the site on create only, after the same live-site check a normal create makes; a site gone
since is dropped with the note `external_problem.site_unknown`, never a refusal. A new
`GET /monitoring/connections/{id}/unmapped-groups` (`monitoring.manage`) lists MonetX groups with
no site, with device and problem counts; the MonetX admin screen shows them per connection with
"Map to site", and the policy form has a default site.

**Checks.** Unit tests for the site order and the unmapped list; DB tests (AC1 by site scope,
the default site's 422, incident sites, the gone-site note, updates keeping the site, the
unmapped list and its tenant isolation, the 0227 round trip) written for the coordinator's run.

**Open.** The unmapped list refreshes on the tenant's monitoring signal, not on each problem.
