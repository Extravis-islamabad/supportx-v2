### 2026-12-02 — WP-060 S7: knowledge article import, CSV/XLSX (lane B)

**Scope:** S7 of the approved WP-060 plan in its trimmed form (the coordinator, 2026-12-02):
CSV or XLSX only, HTML bodies, through the shared sheets reader; the zip/HTML package, the header
mapping step and Markdown are post-R1. Q3: 100,000 characters per cell for knowledge only.
Migration **0220** (assigned by the coordinator). Lane C reviews (blocking: file handling).

**Built:**
- `knowledge/domain/imports.py`: fixed headers (`display_id`, `title`, `language`,
  `topic_path`, `type`, `keywords`, `body_html`, `owner_email`, `review_on`, `expires_on`), the
  path parser (depth 6, no empty parts), the row validator, `read_rows` through
  `sheets.raw_rows` with `SheetLimits(max_rows=10_000, max_cell_chars=100_000)` (file size,
  columns and the xlsx zip check stay the shared ones).
- No `audience` column: an audience by names needs lookups and the "narrower than its topic"
  rule, so articles read with their topic's audience; a topic the import makes inherits its
  parent's. `type` is kept: it is the article type's code (empty: the first live type).
- `kb_imports` (0220): RLS, actor audit, no DELETE; the uploaded file is a stored file of the
  shared files service (owner `kb_import`, encrypted, quota, virus scan), kept for the history
  (AC4). `file_links.owner_type` gains `kb_import`. `knowledge.import` needs no seed rows: the
  built-in grants are computed from the PermissionSpec.
- `knowledge__imports` schedule (5 s): one transaction per batch of 100, a savepoint per row;
  a dry run rolls every row back and reports per row (outcome, new topics) and the topics it
  would make (AC1); the real run makes missing topics (AC3) and saves through `create_article`,
  `update_article`, `new_draft`/`save_draft`, `create_topic`, `submit`/`approve` (sanitising
  in the service, AC2). Drafts, or published with `knowledge.approve` at `all`, "publish"
  ticked and self-approval on. Updates match `display_id` (create_update mode). The job waits
  while the file is being scanned; a blocked file fails the import (`file_not_ready`).
  ADR-055: the tenant loop carries the SKIP comment.
- API: `POST /knowledge/imports` (raw body like the other imports, Idempotency-Key, audited
  `knowledge.import_started` with file name, mode and publish), `GET /knowledge/imports`
  (history), `GET /knowledge/imports/{id}`, `POST /knowledge/imports/{id}/run` (If-Match,
  audited); the file downloads through `POST /files/{id}/link`, importers only.
- `knowledge.import.progressed` to the importer's personal channel (IDs and counts).
- Shared files: `read_file` (an owner module's job reads its own upload, openable only).
- Console: Admin › Import articles (`/admin/knowledge-import`): sample CSV, mode, publish,
  upload, dry run with per-row results and problems in words, run, history with download.
  Labels in en, ar and ur.

**Tests:** domain unit tests (17); DB tests written and collected, **not run** (heavy slot):
`tests/db/test_knowledge_import_api.py` (10) and `tests/db/test_kb_imports_migration.py`;
Vitest `knowledgeImport.test.tsx` (6, incl. RTL in ar and ur).
