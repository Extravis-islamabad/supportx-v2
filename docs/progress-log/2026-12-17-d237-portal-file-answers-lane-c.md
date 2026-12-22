### 2026-12-17 — D-237: file answers on portal request forms (lane C)

D-237: requesters send files with a request form: attachment questions, and attachment
columns of table questions (lane A's point). Lane B's four rules for the files part:

- **The requester's own drafts.** `uploads.own_drafts` returns the actor's live drafts among
  the IDs (not deleted, not infected) and locks them `FOR UPDATE`. work_items calls it before
  writing the row. Anything else is the answer's `unknown_value`, worded like not found. The
  same file under two answers is the second answer's problem.
- **Claimed with the request.** `attach_drafts` runs in the request's own transaction after
  the insert. A guard checks the moved IDs equal the checked ones, else the whole save rolls
  back. The files-per-upload limit (`max_batch`) counts every answer file in the request
  (`too_many_files`).
- **Read through the record.** The files are the record's (`work_item` owner, no new owner
  type, no migration). Answers show only a count; the record's attachments list them.
- **Others' drafts stay theirs.** Tested for the same tenant and another tenant, plus a deleted
  draft. A file still being scanned is claimed but stays closed until clean.
- **A request waiting for answers** (`answers_completed`) follows the same rule, and also
  accepts a file already on that same request.
- **service_catalog:** `RequestItem.attachment_questions` and `attachment_columns`. Lane A's
  interim `not_available_yet` refusal is removed (with its label and `FIELD_PROBLEMS` entry),
  and its two tests are turned around.
- **Portal:** `FileAnswer`, a wrapper around the shared `Attachments` (drop zone, camera, scan
  state, the tenant's rules). Table cells get `renderFiles` too. Uploads that finish together
  never drop one another; a test fails without that fix.
- **Guide:** `docs/guides/portal-file-answers.md`.
