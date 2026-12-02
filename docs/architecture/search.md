# Search

WP-027 · ADR-029 · D-085 · REQ-INC-085. Code: `backend/app/shared/search`.

## How it works

| Piece | Where | What it does |
|---|---|---|
| Normalisation | `domain.py` and SQL `sx_search_normalize(text)` (migration 0020) | NFKD; drops Arabic and Urdu diacritics, Latin accents, tatweel and zero-width characters; folds case; unifies mixed-up letters (alef, yeh incl. ی and ے, kaf and keheh, heh incl. ہ, ھ and ة) and Arabic-Indic and Urdu digits |
| Document | SQL `sx_search_vector(title, body)` | The title (weight A) and body (weight B) as `simple`, `english` and `arabic` lexemes |
| Port | `ports.py`: `SearchDocument`, `Match`, `TextSearch` | A module names its columns and gets back a predicate and a rank |
| Engine | `postgres.py`: `PostgresTextSearch` (`ENGINE`) | Every typed word must match: by prefix, by its English or Arabic stem, or (three letters or more) by trigram similarity of 0.5 or more |

Searchable today:

| Records | Columns (generated) | Indexes | Used by |
|---|---|---|---|
| Work items | `search_vector` (subject and description text), `search_subject` | `ix_wi_search_vector` (GIN), `ix_wi_search_subject` (GIN trigram) | `GET /incidents/search`, the command palette, `IncidentPicker` |
| Users | `search_vector` (name and email words), `search_name` | `ix_users_search_vector`, `ix_users_search_name` | `GET /users?q=`, user pickers, the assignee picker, "incidents of requester" |

Search columns are `unmapped_column`s: part of the table (so the migration check sees them), but
never loaded into or returned with the ORM object. Queries reach them through
`Model.__table__.c`.

## Permissions

Search starts from the module's own scope-filtered list query (for work items, `staff_rows`) and
adds the match to it. It can therefore never show more than the list. `tests/db/test_search_api.py`
checks the results equal the list for every visibility rule (D-052, D-068), for IDs too. RLS still
applies underneath.

## Knowledge visibility port (AI retrieval, WP-060 S1)

Another module that keeps knowledge article IDs of its own (AI embeddings and citations,
WP-059b) asks the knowledge module which of them the person may read; it never reads knowledge
tables. Code: `backend/app/modules/knowledge/service/visibility.py`, exported from
`app.modules.knowledge`.

| Function | Returns | Use |
|---|---|---|
| `visible_article_ids(session, subject)` | a `Select` of article IDs, never a list | compose into your own query: `Chunk.article_id.in_(await visible_article_ids(...))` |
| `readable_article_ids(session, subject, ids)` | the readable subset of `ids` | citation checks before showing a source; more than 500 distinct IDs is refused (422 `too_many_values`) |
| `published_versions(session, subject, ids)` | `{article_id: [PublishedVersion(version_id, language), ...]}` for readable articles | every published language (en and ar both), ordered by language code, so each is indexed in its own language; same rules, cap on article IDs |
| `published_text(session, article_id, version_id)` | `PublishedText(title, body_plain)` or None | **index time only**, no subject: the AI worker's embedding text; None unless it is the article's current published version (never a draft, an older version, a withdrawn or deleted article, another tenant's) |
| `index_versions(session, tenant_id, ids)` | `dict[article_id, list[PublishedVersion]]` | **index time only**, no subject, the tenant named: each live (not deleted or withdrawn) article's current published version per language; at most 500 IDs; expiry is left to the visibility Select |
| `index_article_ids(session, tenant_id, *, after=None, limit=500)` | `list[article_id]` | **index time only**, no subject, the tenant named: a keyset page (by ID) of live articles with a published version, for a backfill; loop with `after` until a page is shorter than `limit` |

What the port promises:

- **One rule.** Both are built on `reader_predicate`, the rule the knowledge API uses for
  pages, lists, search and files, so they cannot drift from what the person sees there:
  technician audience by group (or scope `all`), requester audience by group, site or
  department, and nothing for requesters while requesters are switched off.
- **Only live, published knowledge:** not deleted, not withdrawn, with a published version.
  Drafts and versions in review never come out, whoever asks.
- **Expired articles are left out for everyone, staff included** (plan Q1). The knowledge
  base still shows them to staff, marked; an AI answer must not cite them.
- **Tenant:** RLS on the session, and the subject's tenant is named in the query too.
- **No right, no results:** without `knowledge.view`, or when the tenant's plan has no
  knowledge (`has_feature`), the port gives an empty `Select` or an empty set, never an error.
- **No side effects** beyond `reader_predicate`'s own: a requester's first read creates the
  tenant's knowledge settings row with its defaults, as the API does.

`published_text`, `index_versions` and `index_article_ids` apply no audience, rights or expiry: what it returns is never shown to a
person without passing through the visibility Select first.

The `knowledge.article.workflow` event carries `version_id` (optional, schema version still 1)
on the steps about one version (submitted, approved, rejected), so the index fetches an
approved version's text; article-wide steps (withdrawn, deleted, restored) leave it empty and
mean every language's published version.

`tests/db/test_knowledge_visibility.py` checks the port's IDs equal the API's published list
minus expired articles for a technician, a requester and an admin, and that two tenants never
see each other's IDs.

## Making a new record type searchable

1. In a migration, add generated columns to the module's table:
   `search_vector tsvector GENERATED ALWAYS AS (sx_search_vector(<title>, <body text>)) STORED`
   and, for typo tolerance, `search_<short> text GENERATED ALWAYS AS (sx_search_normalize(<title>))
   STORED`. Add the GIN indexes (`gin_trgm_ops` for the short text).
2. Declare the same columns in the model with `unmapped_column(..., Computed(...))`.
3. In the service: `match = await ENGINE.match(session, SearchDocument(vector=..., short_text=...),
   text)`, then `scoped_query.where(match.predicate).order_by(match.rank.desc(), ...)`.
4. Test word forms in Arabic and Urdu, a typo, and that results equal the list for each scope rule.

Custom fields (WP-026, ADR-030) feed their free text into the work item body through the
`work_items.custom_text` column: the app writes it in the same UPDATE as the values (text, long
text, email, phone and web address fields; choices and people are not text), and
`search_vector` appends it (migration 0021). A generated column cannot read the field
definitions, so the text is kept by the app, not computed by a SQL function. A removed field's
text leaves the record's search on its next save.

## Languages

| Language | Word forms | Spelling variants |
|---|---|---|
| English | Snowball stemmer (`printers` → `printer`), plus prefixes | Accents dropped |
| Arabic | Snowball stemmer (`الطابعات`, `طابعة` → `طابع`), plus prefixes | Diacritics, hamza and alef forms, teh marbuta and heh, alef maksura and yeh |
| Urdu | Prefixes (`کمپیوٹر` finds `کمپیوٹروں`); no Urdu stemmer exists in PostgreSQL or OpenSearch | Urdu and Arabic kaf, yeh and heh typed either way, ے, digits |

## Limits and later

- A query mixing subject words and a person's name ("printer ahmed") matches only when all words
  are in one of them.
- No facets and no highlighting yet.
- OpenSearch (scale-out, facets, global search) comes as another adapter behind the same port
  (ADR-029 §4).
- Meaning-based search (WP-038) will use pgvector in the same database (ADR-029 §5).
- Adding stored generated columns rewrites the table once. Large tables need expand/contract with
  a backfill instead.
