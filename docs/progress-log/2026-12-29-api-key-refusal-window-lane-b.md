### 2026-12-29 — A refused API key no longer floods the Security audit (lane B)

**Scope.** Lane C's note on #1077: each refused API-key use wrote one `api_key.refused` entry
(a refused address, the tenant's network rules, a service account's owner-managed key), so a client
retrying a refused key filled the Security audit.

**Built.** At most one entry per key and reason every 10 minutes; the next one carries
`repeats_since_previous`, how many refusals came in between (audit entries are never changed, so
the count rides on the next). The refusal itself is never skipped. A Valkey gate (SET NX) decides;
without Valkey every refusal is written, so the audit never loses one.

**Tests.** Unit: one entry per window, the next counting the repeats; each key and reason its own
window; no Valkey writes every one. DB: a key refused three times in a row is written down once.
