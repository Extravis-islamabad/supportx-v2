### 2026-12-25 — D-245 part 1: the quick sign-in for QA tenants only, switched and audited (lane B)

**Scope.** D-245 (Haider, through the coordinator, 12-24 direction and 12-25 rulings), part 1 of
two; the coordinator approved the plan 12-25 with three conditions (below). Migration 0288
(booked; after #974's 0287, re-pointed at its queue turn).

**Built.**
- `SUPPORTX_QA_TENANT_IDS` (`Settings.qa_tenant_ids`): the explicit list of non-production tenant
  IDs. Dev profile only (other profiles refuse to start with it); the chart refuses to render it.
- `quick_sign_in_settings` (0288, RLS forced, actor audit): one row per tenant, `enabled` default
  false, and `credentials_sealed` for part 2 (empty until then).
- `service/quick_sign_in_settings.py`: the state, `enabled_for` (on the list AND switched on), and
  `set_enabled` with If-Match; turning it on is refused 422 `quick_sign_in_not_qa_tenant` for a
  tenant not on the list. `GET/PUT /api/v1/identity/quick-sign-in` (`identity.manage`, a recent
  sign-in for PUT, 404 unless the dev quick sign-in is on); every change audited
  (`identity.quick_sign_in_changed`, before and after), and `identity_settings.changed` keeps
  other admins' pages live.
- `bff/quick.py`: personas and sign-in answer 404 unless the tenant is on the list and switched on.
- Each process start with the quick sign-in on audits `identity.quick_sign_in_available` per QA
  tenant (best effort: a database not ready doesn't stop the dev stack).
- `/auth/me` `demo_session`; the shared header shows a "Demo session" tag (console and portal).
- Console: "Quick sign-in (QA only)" on Sign-in and security, shown only where the API answers,
  disabled with the reason for a tenant not on the list.
- `make qa-tenants` (run by `make dev-quick-sign-in`): looks the demo tenants up once, writes the
  ID list into backend/.env and switches them on through the same service and audit.
- Labels en/ar/ur; docs/dev-setup.md; `docs/decisions/D-245.md`.

**The coordinator's conditions.** (a) No persona button unless all four gates hold: the API 404s
and the page renders none (DB test for the switch off and for a tenant off the list; Vitest that
a 404 shows no button). (b) D-245.md names the ADR-048 key ring as "the encrypted secret store",
for Haider to veto. (c) Interim stated in the PR and D-245.md: until part 2, the personas' password
and key still sit in .env on dev stacks.

**Tests.** DB: `tests/db/test_quick_sign_in_switch.py` (404 when off, off by default, only a QA
tenant, audited with If-Match, off the list stops, RLS both ways, the start audit, the dev tool);
`test_quick_sign_in.py` (now with the showcase listed and switched on; a tenant switched off or off
the list offers nothing; `demo_session` true); `test_mfa_sign_in.py` (`demo_session` false for a real
sign-in). Unit: config and chart refusals; the hosts tests stand in for the switch. Vitest: the
card (hidden on 404, refused, If-Match), the Demo tag, the dev page with no button on 404.

**Lane C's review (12-25), both asks done.** (1) Switching a tenant off ends its personas' open quick
sign-in sessions now (`AuthService.end_quick_sign_in_sessions`: only sessions the quick sign-in's
client issued, never a normal sign-in of the same person, each ending like a listed session, its
Keycloak session too), counted in the audit entry (`sessions_ended`); and any quick session whose
tenant is off or off the list ends at its next request. (2) `make qa-tenants` turns on only a tenant
whose switch was never set: one switched off (the bank for the demo) stays off. DB tests for both.
