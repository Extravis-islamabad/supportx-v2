### 2026-12-29 — Installed software from imports and discovery (BID-002, lane A)

**Why.** The bid QA code check found nothing fed installed software in by import or discovery:
`software_installations.source` had "import", but nothing wrote it. Plan approved by the
coordinator on 29 Dec (sync a per-source setting, default off; two safeguards for it; the
title cap reported on the run).

**S1: the `assets.installation` target.** One row is one title on one device, from an upload
or any discovery source.
- The device is an asset by tag or serial (ignoring case) among those the actor may see; none
  or more than one holds the row for a person (D-246). A decision applies it to the asset they
  pick; "add as new" is refused in words: a software row never makes an asset.
- The title is matched by name and maker, or made "unidentified" (REQ-SAM-001 AC1), so the
  Unidentified view lists what discovery found; a new maker only for an actor who may configure
  the catalogue. At most 500 new titles per job: past that a row fails with
  `import_title_cap_reached`, shown on the run, never dropped silently.
- An installation already there, by hand or by an earlier run, is left as it is (REQ-SAM-005
  AC2); new ones carry source "import". Writes go through the assets services with the actor's
  subject (software.manage). Labels en/ar/ur.

**Tests.** DB: what a run finds is recorded and a second run changes nothing; a manual
installation stays manual; an unknown device is held, "add as new" refused, a decision applies
it; past the cap a row fails in words; without software.manage nothing is recorded, and another
tenant's run never finds this tenant's asset.

**S3.** The installations list and an asset's Software tab already show the source ("Imported" /
"Added by hand"); the target is labelled "Installed software" in the import source picker. E2e
`installation-import.spec.ts` (an uploaded file: on the asset as imported, in the Unidentified
view) runs at PR time.

**Not in this item: S2 (sync), after 30 Jan** (the coordinator, 29 Dec): uninstalling
import-sourced installations a finished run no longer reports, a per-source setting, default
off, with its two safeguards. It needs a "last seen" mark on installations, a consumer of the
run's finished event, a source setting in discovery, and a review row for held removals in the
core (lane B).
