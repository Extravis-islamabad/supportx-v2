### 2026-12-02 — D-200: the dev quick sign-in's own Keycloak client

**Scope:** D-200 (Haider, item 40): the dev quick sign-in (D-151) gets its own dev-only client,
`supportx-quick-sign-in`; the console and portal password grant is off on every install. Replaces
the #655 interim. No migration, no new dependency, no new route, no new label.

**Built:**
- Dev realm file: the new client (fixed ID, confidential, password grant only, the console's
  mappers plus `amr`, secret from `${SUPPORTX_KC_QUICK_SIGN_IN_SECRET}`); console and portal
  `directAccessGrantsEnabled: false`. The base realm and the chart's dev import leave it out.
- API: `SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_ID`/`_SECRET` (dev profile only, never the console's or
  portal's ID). The quick sign-in asks the new client; the session records `oidc_client`, and
  refresh and sign-out go to the issuing client; its tokens are accepted only while
  `dev_quick_sign_in` is on (`domain/quick_sign_in.accepted_client_id`).
- Drift baseline the same everywhere: `password_grant_shipped`, `Target.password_grant` and the
  `password_grant` parameters removed; the realm Job and address job never touch the new client.
- `make keycloak-dev-sync` adds the client to an older dev realm and turns the console and portal
  grant off (whole representations, read back, loopback only, idempotent).
- Docs: identity.md (D-200 section), dev-setup.md, D-200.md.

**Tests:** unit (baseline, settings, acceptance rule, realm Job never creates or touches the
client, dev-sync idempotent with a fake that ignores partial writes, realm files); DB and
integration tests updated but not run here (they need the coordinator's heavy slot).
