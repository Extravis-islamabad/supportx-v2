# ADR-059: Discovery import sources on the shared import core

- **Status:** Proposed (2026-12-21). The design was approved by the coordinator for Haider (12-21). Lane B approved the security parts (D-175 blocking read, 12-21; conditions in §7). This ADR becomes Accepted with the I1 PR. Migration 0283.
- **Deciders:** Haider (Product Owner), through the coordinator. Lane A builds it on lane C's core (ADR-061). Lane B reviews the credential, identity and egress parts.
- **Related:**
  - DSC-013 (a generic import from other tools), DSC-018 (each attribute's source);
  - D-233 (DIBPL: the bank's EPM tool through a generic import);
  - ADR-061 (the shared import core), ADR-043 §6 (run-as identities), ADR-055 (read-only);
  - WP-040 (service identities), WP-053 S6 (the connector secret store), §8 (the guarded HTTP client);
  - architecture.md §6.1 (`discovery` is a listed module).

## Context

- The DIBPL bid needs installed software and devices from the bank's own endpoint management tool. That tool is not named yet, so the import has to be generic (D-233).
- What is needed:
  - a file the tool drops on a schedule;
  - a REST API pulled on a schedule;
  - a review queue for matches that aren't clear;
  - the source of each attribute (DSC-013, DSC-018).
- ADR-061 already gives every module one import engine: runs, rows, untrusted-file handling, dry runs, batches, crash-resume, a Target port per module, one active run per source, and a system actor.
- ADR-061 §1 leaves to this ADR what an import *from a source* adds: the source itself, its schedule, its connectors and its identity.

## Decision

### 1. What discovery adds, and what it does not

- **Adds:**
  - `import_sources` (one table, 0283);
  - the source endpoints `/api/v1/discovery/sources`;
  - a schedule that queues each due source's run;
  - connectors that read rows: a file drop (I2) and a REST pull (I3);
  - the reconciliation queue's screen (I4).
- **Does not add:**
  - a run, row, problem or review model;
  - a run API.
- A source's runs are the core's `import_runs`, with:
  - `source_id` = the source's ID;
  - `trigger` = `scheduled`;
  - `source_kind` = the connector code;
  - `actor_type` = `system`.
- They are started through the core's `start_scheduled` and read through `runs_of_source` (ADR-061, #988).
- The rows go through the core's registered reader for that connector code (`register_reader`).
- A target (e.g. `assets.asset`) is the module's own Target. Discovery never writes another module's table.

### 2. A source

A source holds:
- a name, unique per tenant among live sources;
- a connector (`file_drop` | `rest`);
- a target code, registered with the core and licensed;
- a mode (`add` | `update` | `add_update`) and a match key;
- a mapping in the core's format (one target field per column, checked against the target's fields with the core's `mapping_problems`);
- a scope, opaque to discovery and enforced by the target (ADR-061 §6);
- the connector's non-secret settings;
- a schedule in minutes (60 to 10 080), or none for manual-only;
- `enabled` and `next_run_at`;
- its service identity;
- a reference to its credential.

Other rules:
- Edits take If-Match and creates take an Idempotency-Key.
- Removal is a soft delete.

### 3. Who a run acts as

- Each source has **its own service identity**, "Import: <name>", made with the source by `identity_access.create_service_identity(source="import")` (the ADR-043 pattern; one per connector instance).
- The identity is renamed with the source (`rename_service_identity`, `UserUpdated` with the field name only).
- It is disabled when the source is removed and enabled when the source is restored.
- It never signs in, takes no seat, and is never in people lists (WP-040).
- It holds only the roles an admin gives it, through `assign_service_identity_role` alone. That path's guards apply: the granter's own rights, and never tenant administration or a role that manages identities or roles.
- A run resolves the identity's **current** status and roles at run start. If the identity is disabled or missing, the run applies nothing and fails with `import_identity_inactive`.
- Each row is checked again by the target's services, as for a person.

### 4. The credential

- It is kept in the integrations secret store under the owner kind `import_source`.
- Reads are scoped to the owner: a reference belonging to another source opens nothing.
- Setting it again replaces it; a source never has two live secrets.
- Removing a source forgets its secret in the same transaction.
- It is never in an answer (`has_credential`, plus type and time only), an event, an audit detail, a history value (history says "set" or "replaced") or a log.

### 5. Licensing, rights, read-only

- **Licensing:** the licence feature `discovery` only, through `has_feature` and `require_feature` (rule f). The target's own feature is checked as well.
- **Rights:**
  - `discovery.view` lets a person read sources and their runs;
  - `discovery.manage` lets a person change them, set the credential and give the identity roles;
  - neither has a role default, so tenant admins hold both;
  - support access never gets either (`not_desk`).
- **Read-only (ADR-055):**
  - the source schedule queues nothing;
  - queued scheduled runs are skipped by the core and stay queued (`Skip`, ADR-061 §7).

### 6. Outbound reads

- A REST pull (I3) goes only through `app/shared/egress`, with the installation's allowance. No private ranges unless the installation allows them.
- A file drop (I2) is an untrusted file under the D-092 limits, with ClamAV and the zip-bomb check, like an upload.

### 7. Lane B's conditions (security, 2026-12-21)

- (a) One identity per source.
- (b) On removal: disable the identity and forget the secret in one transaction.
- (1) The identity is re-checked at run start, with a test.
- (2) `discovery.manage` is in no default role. Every steering change (connector, target, mode, match key, mapping, scope, schedule, settings, enabled) is audited by field name, never by value. The source screen shows the identity's roles.
- (3) Roles are given only through the guarded path.
- (4) `service_identities.py` names discovery as a caller.
- (5) Egress is reviewed with I3.
- Secret store:
  - "import_source" is accepted while integrations' own owner kinds stay refused;
  - reads are scoped to the owner, tested through discovery's service;
  - answers carry only metadata;
  - removal forgets the secret, with a test;
  - setting it again replaces it.

## Consequences

- One engine for uploads and sources. A fix to batching, limits or resume reaches both.
- Discovery depends on #988's `start_scheduled`, `runs_of_source`, `register_reader` and `ReaderRefused`. I1's PR opens after #988 is on main.
- A new connector is a reader registered for a new `source_kind` code, plus its settings check. The core is untouched.
- The identity's roles bound what any run of that source can change. An admin with `discovery.manage` steers a run through its mapping, which is why that right defaults to tenant admins only.

## I2: the file drop (2026-12-24)

Agreed with lane B (I2 conditions 1 to 8) and lane C (`cancel_source_runs`, the `prepare()` follow-up):

- **HTTPS only.** SFTP waits for the product owner: it needs an SSH library outside CLAUDE.md §3.
- **Settings per connector are a closed list with bounded values.** A file drop takes `url`, `format`, `header_row` and `encoding`; REST takes none until I3. No query string (a signed URL's token is a secret) and no user name or password in the address. The credential is the only place for a secret.
- **The credential is bound to the address's origin.** A new scheme, host or port, or a new connector, forgets it in the same transaction.
- **Fetches go only through `app/shared/egress`.** Internal hosts need the installation's allow-list (`egress_allow`), never a source-level exception. A download asks explicitly for more than egress's defaults (ceilings 25 MiB and 120 s; a file drop asks for the import's own 5 MiB and 60 s). No content coding is accepted.
- **The file is untrusted.** It is scanned first (fail closed), its kind sniffed, its text decoded strictly, and it is parsed only by `app/shared/sheets`. Failures are labelled codes only.
- **One run per source.** A removed source's runs stop between batches through the core's `cancel_source_runs`.
- **Known cost, with a follow-up:** the download happens inside the reader call, while the core holds the run's row lock (at most 60 s). A core `prepare()` step before the lock removes that (lane C).
