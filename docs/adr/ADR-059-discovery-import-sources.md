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
- Each row is checked again by the target's services, as for a person. The target compiles the identity's subject (the same `subject_for` and import right a person's import uses) at run start and again for every batch, so a role taken away mid-run stops the next batch (I3, lane B's review).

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
- **Settings per connector are a closed list with bounded values.** A file drop takes `url`, `format`, `header_row` and `encoding`; REST has its own list (I3). No query string (a signed URL's token is a secret) and no user name or password in the address. The credential is the only place for a secret.
- **The credential is bound to the address's origin.** A new scheme, host or port, or a new connector, forgets it in the same transaction.
- **Fetches go only through `app/shared/egress`.** Internal hosts need the installation's allow-list (`egress_allow`), never a source-level exception. A download asks explicitly for more than egress's defaults (ceilings 25 MiB and 120 s; a file drop asks for the import's own 5 MiB and 60 s). No content coding is accepted.
- **The file is untrusted.** It is scanned first (fail closed), its kind sniffed, its text decoded strictly, and it is parsed only by `app/shared/sheets`. Failures are labelled codes only.
- **One run per source.** A removed source's runs stop between batches through the core's `cancel_source_runs`.
- **Known cost, with a follow-up:** the download happens inside the reader call, while the core holds the run's row lock (at most 60 s). A core `prepare()` step before the lock removes that (lane C).

## I3: the REST pull (2026-12-24)

**Built on a documented shape, not a recording (D-243).** The bank has not named its endpoint-management product (D-233), so the pull is built and contract-tested on Microsoft Graph's publicly documented Intune device list. The fixtures are our own data written to that shape. The contract is `app/modules/discovery/infra/contracts/rest_pull_graph_devices.md`. REQ-INT-074 and REQ-DSC-013 stay partly done until real, scrubbed samples pass the same contract test.

Agreed with lane B (Q1, Q2, conditions 1 to 9) and lane C (#1075, the restart):

- **Settings, a closed list:**
  - `url`, `auth` (`api_key` with `api_key_header`, or `oauth_client_credentials` with `token_url`, `client_id`, `scope`);
  - `items_path` and `next_link_path`, as lists of field names;
  - `paging` (`next_link` or `none`).
  - The address's query takes only `$select`, `$filter`, `$top` (1 to 1000), `$orderby` and `$count`. That is a list of what is allowed, never a list of names to refuse: a secret's parameter name is anyone's guess.
- **The credential:** an API key, or the OAuth client secret, through the write-only credential only. It is forgotten when the address's origin, the token address's origin, the sign-in kind or the client ID changes. A value with a line break or NUL is refused when saved; egress refuses it when sending, too.
- **Every call through `app/shared/egress`:**
  - Limits: 4 MiB a page, 25 MiB a run counted before each page is parsed, 200 pages, and 10 minutes for the whole pull, waits included.
  - A next link must pass the address rules and keep the configured origin, and is never followed twice. Its query is the server's paging state and is never stored or shown.
  - A 401 asks for a new token once, for OAuth only, with at most two token requests a run. An API key's 401 fails at once.
  - A 429 or 503 waits for its `Retry-After` (seconds or a date; a missing or bad value counts as 30 s, never more than 30 s), at most 3 times a page. A wait stops when the run is stopped.
  - JSON is parsed with `RecursionError` caught, then its depth is checked (32).
  - Failures are labelled codes only.
- **Columns:** the first page's records, flattened. Nested objects become `a.b`, lists become JSON text. At most 200 columns of up to 200 characters each.
- **Not replayable:** a run that dies reads again from the first page. A REST source therefore needs a match key, checked when it is saved and again at run start. Lane C's #1075 clears the first attempt's undecided rows and refuses a restart with no match key.
- **A source applies as its identity.** Before I3, the assets target refused every row whose actor was not a person (`import_person_needed`), so no source, file drop or REST, could make an asset. Now it compiles the run's actor, a person or the source's identity, with the same rules, again for every batch. Writes go through the same services, so money (D-157) and field rules hold, and history and `created_by` name the identity. API keys for such identities: lane B's own fix.


## Folder pickup (D-248, 2026-12-26)

Haider's ruling D-248 (12-25): files arrive without inbound internet, by scheduled pickup from a folder on the server, a bank's share mounted on the node. Run history is shown. Files are checked first. Nothing depends on moving files: deduplication is by name and checksum, the archive is used only where the folder is writable, and nothing is deleted. Native SMB/SFTP comes later; until then an operator mounts the share as a folder. The coordinator approved the plan on 2026-12-26 with option C, so the API never touches the folder. Lane B's security read follows.

- **A third connector, `folder`.** After the bytes are read, a file goes through exactly the file drop's chain: scan (fail closed), sniff, strict decode, `app/shared/sheets`, then the core's column check. Only the transport differs. A folder source never has a credential (`import_pickup_no_credential`).
- **Where files may be read from is the operator's alone.**
  - The operator sets `SUPPORTX_IMPORT_PICKUP_ROOT` and `SUPPORTX_IMPORT_PICKUP_FOLDERS`: named folders `{name, tenant, path}`, each bound to one tenant, with the path relative to the root. In Helm this is `importPickup`.
  - A source's `folder` setting is a **name** from `GET /discovery/sources/pickup-folders`, which lists the caller's tenant's names only. No path comes from the API or the UI, and none is shown.
  - A list whose paths climb out of the root, are absolute, or overlap between folders stops the API at start-up. Workers then offer nothing.
  - No folders listed means nothing is offered. That is configuration, never a deployment-mode branch.
- **Reading a hostile folder.**
  - The root is resolved once, as the operator's. Below it, the folder is opened one part at a time with `O_NOFOLLOW | O_DIRECTORY`, each part relative to the one before.
  - Entries are listed through that descriptor. Only regular files with a single link, a finished name of the source's kind, and an mtime older than the settle time (60 s) are taken.
  - A file is opened with `O_NOFOLLOW | O_NONBLOCK` and checked again by `fstat`. Its size is capped by the import's own limit before and during the read.
  - A file that changed between listing and reading waits for the next run.
- **Limits:** 200 entries looked at and 5 files read per run, and 50 files per source per day. A folder with more files waiting is due again a minute later.
- **One import per content.**
  - `import_pickup_files` (0292, RLS) holds one claim per (source, sha256). The claim is made in the transaction that starts a scheduled run, or by the reader for a run someone started with "Run now". The API only queues that run, so the folder is mounted where the worker runs and nowhere else.
  - The same content under a new name is a `duplicate`. A file seen before unchanged is skipped without being read. A refused file is recorded with its code.
  - A dry run's file ends `checked` and is not used up. No new file ends the run with `import_pickup_no_file`.
  - The reader reads the claimed file again and refuses one whose checksum moved (`import_pickup_changed`).
- **After the run:** a consumer of `system.import_run.changed` does three things, and a replayed event changes nothing.
  1. It records the outcome (`imported`, `failed` with the run's code, or `checked`).
  2. It moves an imported file into `.archive/<day>/` only when `importPickup.archive` is on. Then the mount is read-write. The move is an atomic rename within the folder, never a delete, and a failed move leaves the file in place.
  3. It writes one tenant audit entry per file, `discovery.pickup_file`, holding the name, size, checksum, outcome, run and whether it was archived. The sources page hears `discovery.pickup_file.changed`, which carries IDs and the outcome only.
- **Deployment:**
  - Helm mounts the volume (`hostPath` or `existingClaim`) only into the consumers worker at `/var/lib/supportx/pickup`. It is read-only unless the archive is on. The pod keeps the chart's non-root user, read-only root filesystem and dropped capabilities.
  - `hostPath` is one node's folder, so it suits a single node only. On several nodes (HA), use `existingClaim` (a ReadOnlyMany or ReadWriteMany claim), or pin the consumers worker to the node that holds the share (#1108 review).
  - Dev runs workers on the host, so a local folder in `SUPPORTX_IMPORT_PICKUP_*` is all it needs. Compose has no app containers.
  - Air-gapped installs need nothing new.
  - A `PickupStore` port with an S3-prefix store waits until after 30 Jan (the coordinator, 12-26). It is useless before D-248's part 2, which decides how files reach the prefix.
