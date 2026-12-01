### 2026-11-30 — WP-057 S6a: the realm part for passkeys and security keys (lane B)

**Scope:** lane B's part of S6a (Q4 of lane C's WP-057 S6 plan): the Keycloak realm, in
`tooling/keycloak_identity.py`, from lane C's step-0 capture on 26.8.1
(plans/spikes/s6a-keycloak-26.8.1-passkeys.json). No migration, no frontend.

**Built:**
- `_ensure_webauthn_actions`: `webauthn-register` and `webauthn-register-passwordless` are
  enabled (already so on 26.8.1; put back if switched off).
- `_enable_webauthn_step`: in the realm's **bound** browser flow (`browserFlow`; a custom one is
  skipped and logged), `webauthn-authenticator` goes from DISABLED to ALTERNATIVE on every run;
  a REQUIRED one is kept.
- `_ensure_amr_references` (lane C's review): each step's `default.reference.value`, password
  `pwd`, OTP `otp`, WebAuthn second step `hwk`, set and put back, keeping the config's other
  settings. A refused config is logged and the deploy goes on. The passwordless value is pinned in
  the pair run.
- `_ensure_passwordless_policy`: `webAuthnPolicyPasswordlessResidentKey` "required", user
  verification "required" and attestation "none", set again on every run. **Lane C's pair run
  found a real bug:** 26.8.1 ignores a partial realm PUT of these keys, so the first version
  wasn't idempotent and never set them. Now the whole realm representation is written with only
  these keys changed, and read back; a key that didn't take fails the step loudly with
  `RealmSettingIgnoredError` (its name only). **The RP ID is set only when absent** and never changed after,
  since a passkey is bound to it. A different value is logged by key name and kept.
- `_ensure_amr_claim`: `oidc-amr-mapper` on both app clients, ID token only, put back exactly.
  It shares one helper (`_ensure_mapper`) with the `sx_idp` claim.

**Tests:** `tests/test_keycloak_passkeys.py` (10) runs against a fake Keycloak seeded from the
capture (`tests/fixtures/keycloak/s6a-26.8.1-capture.json`):
- a fresh realm gets everything once, and a second run writes nothing;
- whatever was switched off is put back;
- a REQUIRED step is kept, and only the policy keys are written;
- a Keycloak without the actions or the step is left alone;
- the RP ID is set on the first run, and an operator's value survives with a warning (no value
  logged);
- the `amr` references are set, put back, and idempotent;
- a refused config warns and the rest runs;
- a custom bound flow is skipped and logged;
- the fake drops partial passwordless writes as 26.8.1 does (the previous code fails these
  tests), so the whole-write path is proven, and a second run changes nothing;
- a setting Keycloak ignores even in a whole write fails the run, naming the key.
The existing Keycloak tooling tests still pass.

**Open:**
- The passwordless browser alternative: `forms` has the username-and-password form as REQUIRED,
  and an ALTERNATIVE beside it is ignored by Keycloak, so it needs a browser-flow restructure.
  That's a decision for lane C and the coordinator.
- The `amr` values: a passkey sign-in on the private Keycloak (lane C's virtual authenticator)
  must show which values arrive. It must also prove that 26.8.1 accepts configs on steps it lists
  as `configurable: false`, and pin the passwordless step's value.
