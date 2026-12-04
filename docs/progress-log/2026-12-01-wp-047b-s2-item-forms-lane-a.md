### 2026-12-01 — WP-047b S2: item forms (lane A)

Plan approved by the coordinator (migration 0215, three conditions); lane B asked to build the
notification table under seven conditions and reviews it.

## Built
- **S2a, rules and sections (REQ-CAT-011):** the template form-rule engine moved to
  `app/shared/form_rules.py`; item `form_sections` and `form_rules` (0215); the server applies
  them in `answer_problems` (hidden answers refused as `not_shown`, required after the rules,
  rule-set answers stored); requesters get only the rules over their questions; the browser
  twin `ruledItemForm` and the shared item-form vectors; portal and console forms and the admin
  editor.
- **S2b, repeating rows (REQ-CAT-010):** the `table` question kind; the table on both request
  pages; `TableValue` notification variables (HTML table, text lines, one-line summaries) and
  `service_request.answers` on the approval-requested and received notices, per recipient
  (requester, person it is for, the approval's approver only).
- **S2c, lookups (REQ-CAT-009):** asset, CI, site and department questions; server visibility
  checks through the owning modules; chosen assets and CIs linked through the link services.

## Tests
Domain: item form vectors, rules, sections, tables, lookups; notifications table conditions.
DB: item form rules API and migration 0215, the answers notice, lookups (run in a heavy slot).
Vitest: the shared vectors, the portal sections and table, the admin sections.

## Follow-ups
Price-setting rules (S4, a D-192 material edit); the D-192 materiality test for lookups after
#656; per-cell table errors in the forms.
