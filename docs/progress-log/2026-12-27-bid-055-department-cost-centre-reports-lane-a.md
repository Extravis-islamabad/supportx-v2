### 2026-12-27 — Asset reports by department and by cost centre (BID-055, lane A)

**Why.** BID-055 asks for asset reports by department, cost centre and the cost centre's owner.
Main had "Assets by financial owner" (money, for those who may see it) but nothing by department
or cost centre as counts. This is BID-055's non-location half, split out of the parked location
work so it needs no migration: the site and building reports follow with 0293/0294.

**Changed.**
- **Two built-in reports**, counts only, for everyone who may list assets: "Assets by department"
  and "Assets by cost centre". Money stays behind `assets.view_financials` (D-164): a technician
  without it runs both, and adding an amount to them is refused (403).
- **Asset report source:** groups by department (`department_id`, named by the organization's
  departments). The column was already in the report view `rpt_assets_asset` (0264), so no grant.
- **Empty groups in their own words:** an asset with no department or cost centre reads
  "No department" / "No cost centre", never a blank or an ID (`names.ts`).
- **Labels** in en, ar and ur for both reports and both empty groups.

**Tests.**
- DB: counts by department and by cost centre, with the empty group; a technician without money
  rights gets counts and is refused an amount; a site-scoped viewer counts only their sites.
- Vitest: an empty department or cost-centre group is named, never "Not set" or an ID.

**Not in this PR.** By site, and by site and building: with 0293/0294 (after 8 Jan).
