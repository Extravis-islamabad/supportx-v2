### 2026-12-26 — Asset reports by site, building, department and cost centre (BID-055, lane A, L-c)

**Why.** BID-055 (WP-065) needs asset reports by location, department, cost centre and the cost
centre's owner. Main had only "Assets by financial owner" and the book value by cost centre (both
money, for those who may see it). This is the location work's third PR (L-c), after L-a
(building/floor/room) and L-b (held by a location).

**Changed.**
- **Four built-in reports**, counts for everyone who may list assets: by site; by site and
  building; by department; by cost centre. "Assets by financial owner" stays, and its raw-code
  picker is fixed by #1120 (VMQA-76).
- **Asset report source:** groups by department and by the location holder (`held_at_site_id`).
  The list filters by the location holder too.
- **The report view** `rpt_assets_asset` carries `held_at_site_id`, internal, for grant
  conditions, in 0294 (still unmerged).
- **Labels** in en, ar and ur for the four reports and the field.

**Tests.**
- DB: the four built-ins run and count by site, and by site then building (named as typed); a
  location holder is a grouping.
- Unit: every grant-condition field is in the report view.

**Not in this PR.** Owners and sites on the seeds' assets follow separately: the asset seed's
follow-up only touches assets nobody has changed, so filling new fields there needs its own care.
