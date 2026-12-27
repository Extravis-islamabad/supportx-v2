### 2026-12-26 — Folder pickup: import sources read files an operator lets arrive on the server (D-248, lane A)

**Why.** Bid item 47 (EPM intake without inbound internet). Haider's ruling D-248 (12-25): files
arrive by scheduled pickup from a local folder, such as a bank's share mounted on the node. Run
history is shown and files are checked first. Nothing depends on moving them: dedupe is by name
and checksum, and the archive is used only where the folder is writable. Nothing is deleted. The
coordinator approved the plan on 12-26 (named, tenant-bound folders; S3 store after 30 Jan; the
defaults), then chose option C: the API never touches the folder.

**Changed.**
- `discovery`: a third connector, `folder`. The pure rules (`domain/pickup.py`) cover the settings
  (a folder **name**, never a path), the operator's folder list (no climbing, absolute or
  overlapping paths), and which entries a run takes.
- The disk reads (`infra/pickup.py`):
  - the folder is opened part by part with O_NOFOLLOW below the root;
  - files are opened O_NOFOLLOW | O_NONBLOCK, and must be regular, with one link, within the size
    cap and unchanged since listed;
  - the archive only renames within the folder and never deletes.
- The service (`service/pickup.py`):
  - a claim per checksum in `import_pickup_files` (0292, RLS), made when a scheduled run starts or
    by the reader for "Run now";
  - the file drop's scan, sniff, decode and parse chain;
  - a consumer of `system.import_run.changed` that records the outcome, archives only when
    allowed, audits each file (`discovery.pickup_file`) and signals the page.
- Settings `SUPPORTX_IMPORT_PICKUP_*`. The API refuses to start with a bad folder list.
- API:
  - `GET /discovery/sources/pickup-folders` (names only);
  - `GET /discovery/sources/{id}/pickup-files`;
  - `folder` in the connector list.
- Helm `importPickup`: the volume goes only on the consumers worker, read-only unless the archive
  is on. A list without exactly one volume is refused at render.
- Console:
  - folder picker by name (an info note when none are set up);
  - no credential card for folder sources;
  - queued folder runs read "Waiting for the folder check";
  - a live "Files picked up" list.
- Labels en/ar/ur. ADR-059 gains "Folder pickup (D-248)".

**Tests.**
- Unit, no I/O: settings, the folder list, entry rules.
- Real-filesystem: symlinked folders and files, a swap after listing, FIFO, hard link, size cap, a
  file growing in the settle window, the 200-entry cap, the archive (read-only, clashes, symlinked
  `.archive`).
- 12 DB tests:
  - names only, and the tenant's own;
  - nothing offered without folders;
  - no credential;
  - claim, import and audit, where a replayed event changes nothing;
  - a renamed copy is a duplicate;
  - a file changed after its claim fails the run;
  - an infected file is never read again;
  - a dry run never uses the file up;
  - archive;
  - two starts make one run;
  - next tick when more files wait;
  - RLS.
- helm-template tests, run by the chart job.
- 8 console tests.

**Not in this PR.** The S3-prefix store (after 30 Jan, with D-248 part 2), and native SMB/SFTP.
