### 2026-12-29 — Leaving a changed page always asks: one router blocker (QA-BID-010, lane C)

The coordinator asked about a flaky console test (#1152's run): "REQ-RPT-040 … AC2 leaving asks first"
waited 10 s for a question that never came. The test was not the problem. Its log showed React
Router's warning "A router only supports one blocker at a time". Filed as QA-BID-010 (High:
unsaved edits silently lost).

## What changed
- **Cause:**
  - The console's guard (`unsaved.tsx`, for drawers and dialogs) holds one router blocker. Pages
    added their own:
    - `admin/useLeaveGuard` on the report page and on four settings pages (branding, instance,
      knowledge settings, files);
    - the article editor's local guard.
  - React Router asks only the last blocker registered. When the page mounted in the same commit
    as the console layout (a direct link, a reload), the layout's blocker came last. It knew
    nothing of the page's changes and let the move through without a word.
- **Fix:** one blocker.
  - Pages report into the console guard's registry (`useReportUnsaved`) with a rule:
    - `allow`, read as a move starts (the page's own move after a save);
    - the page's own question (label keys, the wording unchanged).
  - The guard asks the page's question first, else "Discard your changes?".
  - It also asks the browser before the tab closes while anything is unsaved, so the editor's own
    listener went.
  - Knowledge is lane B's module (D-195); lane B agreed to the editor change first (rule 8). The
    editor now asks on path changes only, like every other guard, and its Leave button is red.

## Tests
- Vitest:
  - `unsaved.test.tsx`: a page mounted in one commit with the guard asks its own question, with
    no "one blocker" warning; its own move after a save goes through; a dirty drawer over it asks
    once, with the page's question.
  - `qa-wp033-s3b.test.tsx`: a changed new article asks with the knowledge wording and blocks the
    tab closing; saving first and then opening the editor never asks (kept).
- The reports, settings, assets and knowledge tests that ask before leaving.
