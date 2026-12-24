### 2026-12-24 — WP-065 I2, scheduled file drops (lane A)

**Built.**
- **Connector `file_drop`, HTTPS only.** SFTP needs an SSH library outside CLAUDE.md §3 (asyncssh or paramiko); the question is with the product owner, and the screen offers no SFTP option meanwhile.
- **Settings:** a closed list per connector (lane B's I2 conditions 3 and 4): `url` (https, at most 2,048 characters, no user name, password, query string or fragment), `format` (csv or xlsx), `header_row` (1 to 1,000), `encoding` (utf-8, utf-8-sig, windows-1256, iso-8859-1). A REST source still takes none until I3. The shared sheet reader reads an Excel file's first sheet and finds a CSV's separator, so there is no sheet or delimiter setting.
- **The credential follows the address** (condition 1): an edit that moves the address to another scheme, host or port, or changes the connector, forgets the stored credential in the same transaction, recorded in history by state only. Only an API token is sent (as a bearer header).
- **The fetch** (conditions 2 and 5): only through `app/shared/egress`, so private addresses need the installation's allow-list (`egress_allow`), never a per-source exception. It asks for no content coding and refuses one, so a compressed bomb is never inflated. The size cap is the import's own file limit (5 MiB). `send()` gained an explicit download ceiling (25 MiB) and `total_seconds` (up to 120; a file drop takes 60); asking past either raises; every other caller keeps 1 MiB and 10 s (a commit of its own, lane B's review).
- **The file** (condition 6): scanned before it is parsed, failing closed when the scanner is installed but unreachable (with none installed, read as an attachment is, unless scanning is required); its kind sniffed from its bytes; CSV text decoded strictly; parsed only by `app/shared/sheets` with the zip-bomb check. Every failure is a labelled code, never the response's body, headers or the address.
- **Runs** (condition 7): one per source (the core's rule). Removing a source asks its active runs to stop at their next batch: `scheduling.cancel_source_runs` in the import core (lane C's review: per run, version bumped, the live update sent, idempotent).
- **Console:** the file's address, type, header row and encoding on the source dialog, with help text; labels in en/ar/ur.

**Tests.**
- Units: the settings rules, the origin rule, the fetch against httpcore's mock backend (identity coding, the bomb, a refused status never shown, the cap, the allow-list), the scan, strict decoding (Arabic in windows-1256, an invalid byte), the kind sniffed, the header row; egress's ceilings and total time; `cancel_source_runs`.
- DB (`tests/db/test_discovery_file_drop.py`): the settings over the API, a query string never stored, the credential forgotten on a new origin and kept on a new path, a dry run read as the source, infected or unscannable or mis-encoded files failing labelled, two starts making one run, removal mid-run stopping after the first batch, a queued run never fetched, tenant B never asked.
- Vitest: the file fields, and a REST source sending no settings.

**Follow-up.** The file is downloaded inside the reader call, while the core holds the run's row lock (60 s at most). Lane C asks for a reader `prepare()` step before that lock (to a temp file under the files limits); recorded in PROGRESS.
