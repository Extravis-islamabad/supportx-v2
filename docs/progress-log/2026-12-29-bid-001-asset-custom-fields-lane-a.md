### 2026-12-29 — Asset custom fields defined on screen (BID-001, lane A)

**Why.** Lane B's bid QA script found that asset custom fields could only be made through the
API: the backend has had them since WP-049a (REQ-AST-004), but no admin screen offered them.
BID-001 was marked "QA passed"; corrected to partial. Landing after 9 Jan.

**Changed.**
- Admin › Assets gains a "Custom fields" tab: the shared custom fields editor for `asset`
  (`CustomFieldsTab entity="asset"`), behind the catalogue page's existing gate.
- The editor's help reads for assets (their form, record, lists and reports), and it offers no
  "sensitive" switch for an asset or CI field: those are never sealed (the server refuses,
  `NEVER_SENSITIVE`), so the switch would only ever fail.
- Labels in en, ar and ur.

**Tests.** Vitest: the asset tab lists the asset fields, asks for `entity=asset` and shows the
assets' help; an asset field's editor has no sensitive switch. The existing custom field tests
(incidents, changes, CMDB type fields, sensitive) pass unchanged.

**Not yet.** The planned e2e (add a field on the tab, see it on the asset form and record) needs
the shared stack; it follows with the PR.
