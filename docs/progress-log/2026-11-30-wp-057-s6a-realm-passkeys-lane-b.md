### 2026-11-30 — WP-057 S6a: the realm part for passkeys and security keys (lane B)

**Scope:** lane B's part of S6a (Q4 of lane C's WP-057 S6 plan): the Keycloak realm, in
`tooling/keycloak_identity.py`, from lane C's step-0 capture on 26.8.1
(plans/spikes/s6a-keycloak-26.8.1-passkeys.json). No migration, no frontend.

**Built:**
- `_ensure_webauthn_actions`: `webauthn-register` and `webauthn-register-passwordless` are
  enabled (already so on 26.8.1; put back if switched off).
- `_enable_webauthn_step`: the browser flow's `webauthn-authenticator` goes from DISABLED to
  ALTERNATIVE on every run; a REQUIRED one is kept.
- `_ensure_passwordless_policy`: resident key "Yes", user verification "required", attestation
  "none" and RP ID "" (the host), set again on every run. The PUT carries only those four keys.
- `_ensure_amr_claim`: `oidc-amr-mapper` on both app clients, ID token only, put back exactly.
  It shares one helper (`_ensure_mapper`) with the `sx_idp` claim.

**Tests:** `tests/test_keycloak_passkeys.py` (4) runs against a fake Keycloak seeded from the
capture (`tests/fixtures/keycloak/s6a-26.8.1-capture.json`):
- a fresh realm gets everything once, and a second run writes nothing;
- whatever was switched off is put back;
- a REQUIRED step is kept, and only the policy keys are written;
- a Keycloak without the actions or the step is left alone.
The existing Keycloak tooling tests still pass.

**Open:**
- The passwordless browser alternative: `forms` has the username-and-password form as REQUIRED,
  and an ALTERNATIVE beside it is ignored by Keycloak, so it needs a browser-flow restructure.
  That's a decision for lane C and the coordinator.
- The `amr` values: a passkey sign-in on the private Keycloak (lane C's virtual authenticator)
  must show which values arrive, and whether executions need AMR reference configs.
