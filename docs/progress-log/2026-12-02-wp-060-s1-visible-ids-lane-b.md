### 2026-12-02 — WP-060 S1: the knowledge visibility port for AI retrieval (lane B)

**Scope:** S1 of the approved WP-060 plan (`~/Extravis/plans/wp-060-basic-knowledge-plan.md`;
Q1: expired articles are left out for staff too), plus lane C's three additions agreed through
the coordinator. Backend only: no migration, no new table, no new dependency, no new event type.
Lane C reviews (blocking, security-critical).

**Built** (`backend/app/modules/knowledge/service/visibility.py`, exported from
`app.modules.knowledge`):
- `visible_article_ids(session, subject)`: a `Select` of article IDs to compose into the
  caller's query, never a list. Built on `reader_predicate` (the API's one reading rule), plus:
  not deleted, not withdrawn, a published version, not expired (for everyone), and the
  subject's tenant named on top of RLS.
- `readable_article_ids(session, subject, ids)`: the readable subset; more than 500 distinct IDs
  refused (422 `too_many_values`, existing label).
- `published_versions(session, subject, ids)`: `{article: [PublishedVersion(version_id,
  language), ...]}` for readable articles: every published language (an article in English and
  Arabic gives both, for indexing each in its own language), ordered by language code; same
  rules, cap on article IDs.
- `published_text(session, article_id, version_id)`: index-time text (title, plain body via the
  module's `plain_text`), no subject; None unless the version is the article's current published
  one and the article is neither withdrawn nor deleted.
- No right, no results: without `knowledge.view`, or without the `knowledge` feature
  (`has_feature`), empty results, never an error.
- `KbArticleWorkflow.version_id` (optional, schema version 1, additive): set on submitted,
  approved and rejected; article-wide steps leave it empty. `event-schemas.json` regenerated.
- Docs: `docs/architecture/search.md`, "Knowledge visibility port".

**Tests:**
- Unit (`app/modules/knowledge/tests/test_visibility.py`, 6): the 500 cap (distinct IDs), no
  right and no feature give empty results without a query.
- DB (`tests/db/test_knowledge_visibility.py`, 10; **written and collected, not run: they need
  the heavy slot**): parity with the API's published list minus expired for the admin, two
  technicians and two requesters over a mix (published, future expiry, expired, draft, in
  review, withdrawn, deleted, group topic, own GB audience, S2 requester site); the readable
  subset; two tenants through both functions, and a subject of another tenant in the session;
  no view right; requesters switched off; no plan; the 500 cap; `published_versions` (an
  article published in en and ar gives both);
  `published_text` (current, older, draft, withdrawn, deleted, other tenant); the approve event's
  `version_id`.

**Checks:** ruff, ruff format, mypy --strict (knowledge module and the DB test), import-linter
(23 kept), knowledge unit tests, `make events-check` (also against main's export: no breaking
change), event/error label tests.

**Notes for lane C:** a requester's first call creates the tenant's knowledge settings row
(as the API does, through `reader_predicate`). `published_text` does not check expiry; the
Select does at read time.
