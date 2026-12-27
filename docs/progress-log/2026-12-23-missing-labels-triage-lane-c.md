### 2026-12-23 — Four missing labels fixed, and tests fail on any label missing everywhere (lane C)

WP-066 S2b triage of labels in no English file: the catalogue item's priority picker, a P5
in incident quick create, a report's filter words before its fields loaded, and the IMAP
mailbox editor's OAuth intro. The console test setup now fails a test that renders a label
missing from every file; fixtures that used codes the server never sends use real ones.
