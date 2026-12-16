# ADR-061: One shared import core (`app/shared/imports`)

- **Status:** Accepted (2026-12-16): approved by lane A (blocking) and by lane B for files and
  security (conditions B1–B6 in §10); accepted by the coordinator for Haider. Migration 0269.
- **Deciders:** Haider (Product Owner), through the coordinator; lane C builds the core; lane A
  builds discovery (ADR-059) on it.
- **Related:** REQ-ADM-085..088 (import into every module; map, check and try first; duplicates;
  large imports in the background); REQ-AST-053 (the asset import, the seed); D-092 (untrusted
  spreadsheets); D-233 and ADR-059 (discovery: sources, connectors, reconciliation); ADR-055
  (read-only); ADR-043 §6 (run-as identities); architecture.md §6.1, §6.5, §8.

## Context

- Four imports exist, each inside its own module: people (WP-021, `identity_access`), assets,
  consumables and vendors (WP-049b S4b/S4c, `assets/service/imports.py`), CMDB, and knowledge.
  The asset import is the most complete: a queued job, a dry run in an always-rolled-back
  savepoint, a column mapping with a preview, add / update / both, rows applied through the
  module's own services (permissions, history, outbox, audit kept), batches with short locks,
  live progress.
- REQ-ADM-085..088 need the same for every module (people, groups, sites, incidents, requests,
  changes, assets, CIs, knowledge…), with one admin screen.
- Discovery (DIBPL, due 30 Jan; ADR-059, lane A) needs runs that start from a source, not an
  upload (a scheduled file drop, a REST pull), a system actor with a scope, a review queue for
  ambiguous matches, and a per-attribute source (DSC-018). As planned, ADR-059 has no
  generic target side.
- Two engines would duplicate the hard parts: untrusted-file handling, dry run, batching and
  progress. Modules can't depend on each other's internals (rule 5e), so the shared part can't
  live inside a module.

## Decision

1. **Where it lives.** `app/shared/imports`, shared infrastructure like `app/shared/files`: it
   imports no module (import-linter contract). Modules plug in through a **Target port**
   registered at import time. Discovery adds sources, schedules, connectors and reconciliation
   on top (ADR-059); WP-062b adds the per-module targets and the admin screen.

2. **Tables (0269, expand only, RLS on both, tenant_id first in every index):**
   - `import_runs`: target code (`assets.asset`), trigger (`manual` | `scheduled`), source
     kind (`upload` | `file_drop` | `rest` | …, registered codes) and an opaque `source_id`
     (discovery's source row), actor type (`user` | `system`) and actor ID, `scope` (JSONB,
     opaque to the core, handed to the target), mode (`add` | `update` | `add_update`), match
     key, mapping (JSONB), `dry_run`, status (`queued` → `reading` → `checked` | `running` →
     `done` | `failed` | `cancelled`), counts (total, nullable: a REST pull may not know it;
     processed, created, updated, unchanged, skipped, failed, needs_review, awaiting_review),
     `resume_after` (the last row number committed; see 4), failure code, an uploaded file's ID (files module, owner
     type `import_run`), the usual timestamps and `version`.
   - `import_rows` (with `version`): one row per file row that is not simply applied: run,
     row number,
     outcome (`failed` | `needs_review` | `skipped`, and `created`/`updated` only when the
     target asks to keep them), the record's ID, problems (column, code, params; never the
     cell's text), a target-defined `review` payload (JSONB, for I4's queue), its decision
     (`accepted` | `rejected` | `merged_into`, who, when), and `sources` (which attribute each
     source set, kept here only for the run's report). Labels render every code (rule 5d).
   - **The record's own sources (DSC-018) are the target's, stored durably on the record** (its
     module's table or field history), because `import_rows` is purged: the core hands each
     row's sources to the target in `context`, and the target keeps them for the record's life.
   - **Retention as a setting:** `imports_row_retention_days` (default 90) and
     `imports_run_retention_days` (default 365), purged by a daily schedule. A row in review is
     kept until it is decided.

3. **Readers: where rows come from.** A run reads rows from a `RowReader` (an async iterator of
   (row number, {column: text})) that the caller supplies:
   - the core's `UploadReader`: a file the person uploaded, stored by the files module and
     **scanned (ClamAV) before it is read**; refused while scanning or if infected;
   - discovery's own readers (a file drop, a REST pull), fetched through `app/shared/egress`
     (SSRF rules), never by the core.
   Every reader goes through the core's `limited(reader, limits)`: the D-092 limits (file size,
   rows, columns, cell length; openpyxl read-only and values-only; the zip-bomb check from
   `app/shared/sheets.py`) apply whatever the source. A target may lower them, never raise
   them past the core's caps.

4. **The flow.** `preview` (the first rows, plus a mapping suggested from the target's field
   labels; nothing stored) → **map** → **check** (a dry run in batches, each batch through the
   target inside its own savepoint that is always rolled back, so no record, number, history,
   event or audit remains and no transaction stays open long; the core tracks duplicate match
   keys within the file across batches, since a rolled-back batch can't show the next one a
   row it "added"; the run ends `checked` with its counts) → **run** (the same rows for real,
   in batches: one transaction per BATCH rows or BATCH_SECONDS, so locks stay short) → `done`.
   **Crash-resume:** each batch's commit sets `resume_after` in the SAME transaction, so a worker
   that dies mid-run restarts after the last committed row and nothing is created twice.
   That holds only for a reader that gives the same rows in the same order again: a reader
   declares `replayable` (uploads and file drops yes, a REST pull of a live system no). A
   non-replayable run that dies restarts its read from the start and relies on its match key
   (discovery's REST runs are `add_update`, so rows already applied come back `unchanged`).
   **One active run per source:** a run for a `source_id` that already has one queued or running
   is not started (a labelled skip, `import_source_busy`); manual uploads have no source and
   never block each other.
   Runs execute in the worker (a schedule picks queued runs, as the people and asset imports
   do today), never in the request. Progress is the outbox event `system.import_run.changed` (IDs and
   counts only) per batch, published to the run's channel and the actor's own channel.
   Cancelling stops after the current batch.

5. **The Target port** (each module, in its own service layer):
   - `code`, `feature` (the entitlement that must be on), `permission` (the right to import);
   - `fields(session, actor)`: key, label key, type, required, whether it can be a match key;
   - `prepare(session, actor, run)`: lookups once per job (names to IDs), never shared;
   - `check(session, actor, rows)`: problems without writing;
   - `apply(session, actor, rows, mode, context)`: through the module's own services, one record
     at a time or batched as the asset import does, returning per row `created` | `updated` |
     `unchanged` | `skipped` | `failed` (problems) | **`needs_review`** (with its `review`
     payload), plus the attributes this source set (`sources`, DSC-018). `context` carries the
     trigger, source kind and ID, scope, and each attribute's source for the target to keep;
   - **`resolve(session, actor, row, decision, context)`**: a person decides a reviewed row
     (accept as new, merge into a named record, reject); applied through the module's services
     like any row; `awaiting_review` goes down by one.
   Every record keeps its own permission check, history (source `import`), outbox event and
   audit entry: the core never writes a module's table.

6. **Who it runs as.**
   - A manual run runs as the person who started it (their Subject), checked again per row by
     the module's services.
   - A scheduled run (discovery) runs as the source's system identity with the source's scope
     (the ADR-043 §6 run-as pattern). Without an identity it applies nothing and fails with
     a labelled reason.
   - `scope` and `source_id` are set only by the scheduler (a system actor); a person's run is
     refused if it sends either. The core checks this, not each target.
   - Duplicates: the mode and match key decide (add only refuses a match, update only refuses a
     miss). An ambiguous match is the target's `needs_review`, never a guess.

7. **Read-only (ADR-055):** a manual run is `Refuse(QUEUED_JOBS)`; a scheduled run is
   `Skip(TOPOLOGY_IMPORT)` for discovery, or `Skip(QUEUED_JOBS)`; the purge is `Keep`.

8. **API:** `/api/v1/imports`: the targets the caller may import into (feature and permission),
   preview, create a run (an upload, with an Idempotency-Key), read a run, its rows by outcome,
   start, cancel, and **decide a reviewed row** (`POST …/rows/{id}/decision`, If-Match on the
   row's version). Reading rows applies the target permission and ADR-047 field access to the
   review payload: a field the reader may not see is left out of it. The run channel is authorised for its actor and holders of the target's
   permission (§8.2). Discovery's source endpoints are its own (ADR-059).

9. **The existing imports (target-first; lane A, 2026-12-16).** S1 adds the **assets Target** on
   the core (assets, consumables, vendors), built on the SAME row functions the asset import
   already uses (one copy of every row rule: its lookups, row checks and writes are called by
   both, never copied), with `concerns` (by owner) and `out_of_scope`. The old `/assets/imports`
   job and screen keep running unchanged until **S2**, when Admin › Data import replaces the
   asset import screen and the old run loop is retired; a later migration then contracts
   `asset_imports`. Until then both paths write through the assets services with their version
   checks (If-Match), so a run on each never overwrites the other unseen; they share no lock.
   People, CMDB and knowledge move later, each by its owner; until then they keep their own
   code.

10. **Security and personal data (lane B's conditions, 2026-12-16; blocking for S1).**
    - **B1, the uploaded file (lane B accepted the stronger form, 2026-12-16):** there is no
      file-ID parameter at all. The file's bytes come in the create request
      (`POST /imports/runs`) and go through the files module's store path exactly like the
      knowledge import's (quota, ClamAV, encryption, the size cap enforced while the request
      body streams in, never after), stored to owner `import_run`, created in the same
      transaction as the run. A preview reads the request's own bytes and stores nothing. It parses them before any
      virus scan (the scan runs on stored files only), which D-092's parser limits make
      acceptable: size, rows, columns and cells capped, values only, no formulas or macros run,
      a zip-bomb check (lane B's #988 review).
      Upload-then-map in two steps (S2's screen) creates a dry run and reuses it, keeping one
      path; there is no draft-takeover path. Tested: no file parameter exists, an oversized body
      is cut at the cap, the file opens for its actor or scope `all` only, anyone else gets 404.
    - **B2, the file's owner check:** an `import_run` owner-access check is registered with the
      files module: the run's actor, or the target permission at scope `all`; always private,
      since the file holds the raw personal data. It is registered through the files module's
      owner-access registry (as `kb_import` is) from the system module beside the API (shared
      code can't import identity), and a missing registration answers 404, never allows.
    - **B3, rows, review payloads and decisions:** readable by the run's actor or the target
      permission at scope `all`. A narrower scope goes through the port's
      `visible(session, actor, rows)`, then ADR-047 field access. A decision (and start and
      cancel) is made as the deciding PERSON, never the system identity: `merge_into` must be
      a record they may edit, and stays inside the source's scope for a scheduled run.
    - **B4, scope enforced:** the port's contract says `apply` and `resolve` refuse a record
      outside the scope (`out_of_scope`), with a test per target. The scheduler loads the scope
      from the source row on the server, never from a request.
    - **B5, the byte cap holds while reading:** the upload's stored size (files) and a streamed
      cap for file drops and REST pulls (egress), never after buffering. CSV matches XLSX:
      UTF-8 (with or without a BOM) only, a bounded sniff, `csv.field_size_limit` set to the
      cell cap, and a maximum line length. Tested.
    - **B6, personal data:** review payloads, the mapping's header names and the file itself
      hold incoming text. The file is deleted `imports_file_retention_days` (default 30) after
      the run ends. A row awaiting review expires to `expired` after 90 days. GDPR erasure
      (D-171) reaches them both ways. As a run's ACTOR, the erasure port finds their runs and
      blanks their files, review payloads and problems. As a SUBJECT (lane B: an import is
      mostly about other people), it (a) blanks the review payload and problems of any
      `import_rows` whose `record_id` is the person, or that a target reports concern them,
      and (b) deletes any still-kept file of a run that created or updated their record (a
      file can't be partly edited; the 30-day retention bounds the cost). To find those runs,
      the port gains an optional `concerns(session, person_id) -> run ids`, implemented by
      person-bearing targets: assets (by owner) in S1, people when its target lands.
      An import's records themselves are erased by their own modules as usual.
    - **Also (non-blocking, planned in S1):**
      - the core audits run create, start, cancel and each decision;
      - the entitlement is checked again when the worker picks a run;
      - header names are cut to the cell cap, and in S2's problems export a formula lead is
        escaped;
      - a cap on queued runs per tenant and per actor;
      - the tenant is set per batch from the run row, with a two-tenant test.

## Slices

- **S1 (merged by ~5 Jan; 0269):** the tables, readers and limits, the flow (batched check,
  crash-resume, one run per source), the Target port with `resolve`, progress and realtime, the
  API with the decision endpoint, retention, and the **assets Target** on
  the core (target-first, §9) **as its own commit**, with an equivalence test against the old
  path (outcomes, rows and history) over the existing fixture files. Tests: RLS on both tables; a dry run leaving no trace; batched checks with a
  duplicate key across batches; kill-and-rerun creating nothing twice; one run per source;
  cancel; a scan refusal; the limits; `needs_review` → decide → resolve through a test target;
  field access on review payloads; scope refused from a person; the asset import suites
  unchanged. **§10 tests:** B1, a run from someone else's draft file (same tenant and another)
  is refused as not-found and the file still opens only for its uploader, and a preview reads
  only your own draft; B2, the run's file opens for its actor and scope `all` only; B3, rows
  and payloads for a narrower scope go through `visible`, and a decision is made as the
  person; B4, `out_of_scope` per target (assets); B5, the byte cap stops a read mid-stream,
  and CSV with a bad encoding, an over-long field or an over-long line is refused; B6,
  erasure as actor and as subject (`concerns`, record_id), and the file and review expiry.
- **S2 (WP-062b):** the admin screen (Admin › Data import: pick a target, upload, map, check,
  run, follow live, download the problems), the people, sites and groups targets, and the
  **old asset import run loop retired** (its screen replaced; `asset_imports` contracted later).
- **S3+ (WP-062b):** the other modules' targets, each reviewed by its owner.
- **Discovery (ADR-059, lane A):** sources, schedules, connectors and reconciliation on S1.

## Consequences

- One engine for files, dry runs, batching and progress. Each module owns only what its records
  mean.
- `app/shared/imports` becomes a dependency of every importing module and of discovery:
  changes to the port need lane A's and the target owners' review.
- The move of the asset import is the riskiest part of S1. It is a move behind the existing
  tests, not a rewrite.
