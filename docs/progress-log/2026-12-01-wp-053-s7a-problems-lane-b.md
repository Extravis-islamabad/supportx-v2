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

## D-194: Release 1's basic scope (same day)

The coordinator trimmed S7a to a basic scope; Haider approved the recovery rule (D-194).

- **Policy = two maps.** `rules` now holds exactly `priorities` (severity → p1–p4),
  `group_map` (MonetX host group → support group, ≤ 200), `fallback_group_id`, `template_id` and
  `resolve_on_recovery` (**true by default**). The API takes a typed `PolicyRules` (extra keys
  422); the service checks every group is a live support group of the tenant
  (`organization.active_groups`, `group_not_found` by map key). Screening (severity, kind, group,
  CI type) and simulate are out of the API and the handler; `domain/problems.Screen`, `screen`
  and `simulate` stay dormant with their unit test. The simulate route is gone.
- **Host groups from S6's data:** 0208 adds `monitoring_devices.host_group`, the topology import
  fills it; the handler picks the first mapped host group of the problem's devices, then of the
  problem's own groups, else the fallback.
- **Recovery:** untouched → resolved; worked → open with the note, assignee told (#647 decides
  "touched").
- **The #647 adapter** (`service/incident_adapter.py` + a unit test) is written and checked
  against #647 in a throwaway merge (mypy clean, 4 tests pass) but **not on the branch**: it
  imports #647's exports, so it lands (and registers) once #647 is on main. Kept as a patch.
- **The admin screen** is staged with its labels (frontend is heavy), backed up as a patch.

## After #647 merged (same day)

- Merged main; 0208 now follows #647's 0210 (one head). Its migration test downgrades to 0210.
- The adapter over #647's real API (`service/incident_adapter.py`) is registered at the module's
  startup; work items' `register_problem_kind_labels` is called directly. No drift from the
  patch checked against #647: the three calls, `ExternalSource`, `ExternalRecordRef` and
  `ExternalProblemRefused` are unchanged on main. The DB tests keep their stand-in (`FakeEntry`).
- Lane C's notes: the timing claim softened (a known connection costs a query and a decrypt);
  the webhook documents 400 for a body that isn't a problem list; the rotate dialog resets the
  mutation on close (Vitest). Note 1 (sign the delivery ID) is on the post-R1 list.
