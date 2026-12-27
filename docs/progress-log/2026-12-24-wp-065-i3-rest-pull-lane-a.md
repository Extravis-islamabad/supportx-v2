### 2026-12-24 — WP-065 I3, the generic REST pull (lane A)

**Built on a documented shape, not a recording (D-243).** The bank has not named its endpoint-management product (D-233), so the pull is built and contract-tested on Microsoft Graph's publicly documented Intune device list. The fixtures are our own data written to that shape (hosts `*.example.test`, tokens marked for tests, documentation-range MAC addresses). The contract file is `app/modules/discovery/infra/contracts/rest_pull_graph_devices.md`. REQ-INT-074 and REQ-DSC-013 stay in the unverified list (partly done) until the bank's scrubbed samples pass the same contract test. The coordinator has asked Haider to get the samples from DIBPL.

**Before I3, no import source could create assets.** The assets import target refused every row whose actor was not a person (`import_person_needed`, left "until I1"). So no source, file drop or REST, could make an asset. I2's DB tests only ran dry runs and did not check failed counts, so it was missed. I3's apply-path tests found it.

**Built.**
- **Settings, a closed list** (lane B's Q1, Q2):
  - the list address, whose query takes only `$select`, `$filter`, `$top` (1 to 1,000), `$orderby` and `$count`;
  - the sign-in: an API key (sent as a bearer token or `X-API-Key`), or OAuth client credentials (token address, client ID, scope);
  - where the records are and where the next page's address is (lists of field names);
  - paging by next link or one page.
  - A REST source needs a match key.
- **The credential:**
  - It is forgotten on a new address origin, token address origin, sign-in kind or client ID (condition 7).
  - A value with a line break or NUL is refused when saved (`import_source_credential_invalid`), as well as by egress when sending.
- **The pull, only through `app/shared/egress`** (conditions 1 to 6):
  - Limits: 4 MiB a page, 25 MiB a run counted before each page is parsed, 200 pages, and a 10-minute deadline including waits.
  - A next link must keep the configured origin and pass the address rules, and is never followed twice.
  - An OAuth 401 gets one new token, with at most two token requests a run. An API key's 401 fails at once.
  - A 429 or 503 waits for its `Retry-After`, at most 30 s and 3 times a page. The wait stops when the run is stopped.
  - JSON is parsed with `RecursionError` caught, then its depth checked.
  - Failures are labelled codes only.
- **Restarts:** a pull is not replayable, so a dead run reads again from page 1 and the match key keeps it from making records twice. Lane C's #1075 makes the core clear the first attempt's undecided rows and refuse a restart with no match key.
- **A source applies as its identity** (lane B's review, six conditions):
  - The target compiles the run's actor (a person, or the source's service identity) with the same `subject_for` and import right, at run start and again for every batch.
  - Writes go through the same services, so D-157 money rules hold, and history and `created_by` name the identity.
  - The identity can't hold admin or identity rights and can't sign in (I1 and WP-048b guards). API keys for such identities are closed by lane B's own PR.
- **Console:** the REST fields on the source dialog (address, sign-in, paths, paging), with only the chosen sign-in's keys sent. Labels for every setting and run failure in en, ar and ur. The e2e journey now adds a REST source on a test host that never resolves and sees its labelled failure, live.

**Tests.**
- Units:
  - the settings rules (the closed query list including `sig=`, `apikey=` and `$expand`, the address and next-link rules, the credential rules);
  - the reader against httpcore's mock backend on the fixtures (OAuth with two pages, an API key, both 401 cases, bad token answers, `Retry-After` as seconds, date and garbage, retries, the deadline, a cancel during a wait, origin escape and loops, a 1 MiB `[[[[` body, bad pages, compressed bodies, the run's byte budget, too many pages and columns, flattening).
- DB (`tests/db/test_discovery_rest_pull.py`):
  - the closed query list over the API, the match key, a credential with a line break, the credential forgotten on a new client;
  - a dry run of two pages, a stored bad setting failing before any call, tenant B never asked;
  - a run killed after its first batch making nothing twice;
  - a cancel during a wait;
  - no role meaning nothing made, a role meaning records made by the identity with history naming it, money refused without its right, a role taken mid-run stopping the next batch.
- Also a file drop applied for real (2 made, 1 failed), and the I1 tests on REST settings.
- Results (Mac, own throwaways, `SUPPORTX_REQUIRE_DB_TESTS=1`):
  - discovery DB tests 45/45;
  - asset import, import core and discovery 67/67;
  - `tests/test_*.py` 1,387 passed, 86 skipped;
  - discovery units 161/161;
  - labels Vitest 77/77;
  - the console discovery tests 6/6.
