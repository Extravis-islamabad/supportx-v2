### 2026-12-01 — WP-053 S7a: MonetX problems into incidents, backend (lane B, 0208)

**Scope:** the S7a section of plans/wp-053-s7-plan-lane-b.md, with the coordinator's approval
(0208, conditions 1–4) and lane A's agreed entry point (#647, D-050). ADR-017 / D-001: MonetX
decides what a problem is; SupportX only turns problems into incidents by the tenant's policy.

**Built:**
- **Migration 0208:** `monitoring_policies` and `monitoring_problems` (RLS, cross-tenant tests); the
  connection's webhook-secret references and catch-up cursor; `monitoring_webhook_tenant(uuid)`, a
  definer through `migrations/helpers.py` that returns only the tenant of a live, enabled
  connection (the webhook names only its connection). The downgrade refuses while any tenant has
  a policy, a problem or a webhook secret.
- **The signed webhook** `POST /monitoring/webhooks/{connection_id}`: public; at most 64 KB; the
  shared signer (`app/shared/crypto/signing.py`), two secrets during a rotation, ±5 minutes;
  delivery IDs kept a day (Valkey); bad signature, old timestamp, unknown, disabled or unlicensed
  connection all get the same 401 `monitoring_webhook_refused`; refusals on a known connection go
  to its system log (coalesced) for the security overview; limited per address and per connection.
- **The catch-up:** every 5 minutes per connection with an enabled policy, problems since the
  cursor (never more than 7 days back), the cursor kept per connection under RLS.
- **The handler:** idempotent by (connection, external ID, version); the policy's rules (severity,
  kind, groups, CI types) give a decision code; the incident goes through work items' entry point
  **as the policy's service account**; a problem with an incident is only ever updated or
  recovered (a hand-closed or deleted incident is never re-created); refusals are kept as codes.
- **Policies:** CRUD under `monitoring.manage`, audited; enabling needs a template and a service
  account that holds every right (`REQUIRED_RIGHTS`, lane A's final list); simulate writes nothing;
  recovery is note only unless `resolve_on_recovery` (the coordinator's Q2).
- **The webhook secret:** made by SupportX, shown once, kept in integrations' secret store under
  the connection (`api_token` type, roles `webhook_signing` / `webhook_signing_previous`); the
  previous one works one more day.
- **Closed lists** (problem kinds, severities, decisions) labelled en/ar/ur;
  `problem_kind_label(code, language)` exported (unknown reads `other`), registered with work
  items once #647 offers the hook.
- **Metrics:** `monitoring_problem_to_incident_seconds`, `monitoring_problems_cursor_age_seconds`.

**Until #647 lands** no entry point is registered: the webhook answers 503
`monitoring_incidents_not_available` after verifying, and the catch-up reads nothing.

**Tests:** domain unit tests (parse, versions, screening, simulate, rights, rules, the signer and
replay); DB tests for the webhook, the handler with a contract-shaped stand-in, catch-up, policies,
rate limits and RLS; the 0208 up/down/refuse test.
