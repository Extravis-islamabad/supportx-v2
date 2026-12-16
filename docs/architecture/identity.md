# Identity: sign-in settings, single sign-on, passwords and invitations

WP-039 (REQ-SEC-005..008, 013, 017..020, 029, 031, 035), ADR-036, D-089, D-094, D-098, D-099,
D-103. Session 1: the Keycloak service account, sessions per tenant, people creation, single
sign-on. Session 2: the password policy and breached list, invitations, password reset, mail
(docs/architecture/mail.md). Session 3: lock-out, two-step sign-in (MFA) and recovery codes,
My account, the idle warning, the Security administrator role.

Admins use **Admin › Sign-in and security** (`identity.manage`). Nothing is set in Keycloak's
console by hand.

## Pieces

| Piece | Where | Notes |
|---|---|---|
| Realm-settings account | `supportx-realm` client, same step | `manage-realm` only (the password policy is a realm setting). Its secret goes to the consumers worker alone, never to the API |
| Service account | `supportx-identity` client, made by `tooling/keycloak_identity.py` | Client credentials only; `manage-users`, `manage-identity-providers`, `manage-organizations`, `view-events`. Chart Job `keycloak-identity` per revision; `make keycloak-identity` on the Compose stack. Also turns login events on (7 days), raises the realm's SSO session to SupportX's longest, turns refresh-token rotation on, declares `sx_department` / `sx_site` in the user profile, and keeps undeclared attributes for admins only (`unmanagedAttributePolicy` ADMIN_EDIT, D-187) |
| Admin API client | `identity_access/infra/keycloak_admin.py` | Organizations found by their `tenant_id` attribute, confirmed by alias |
| Settings | `identity_settings` (RLS) | Session idle and absolute limits per app; people creation on first sign-in |
| Set-ups | `sso_providers` (RLS) | Mirror of a Keycloak identity provider (`sx-<slug>-<random>`), never the client secret |
| Test sign-ins | Valkey, encrypted, 15 minutes | `service/sso_test.py` |
| API | `/api/v1/identity/settings`, `/api/v1/identity/sso…` | Every write audited (`identity.settings_changed`, `sso.*`) |
| Live | list channel `identity` | Other admins' screens refetch on `identity_access.identity_settings.changed` and `.sso_provider.changed` |

## Sessions (REQ-SEC-029, REQ-SEC-031)

- Defaults and caps (Appendix A): console 60 minutes idle, 12 hours absolute, at most 7 days;
  portal 30 minutes idle, 12 hours absolute, at most 30 days; idle 5 minutes to 24 hours.
- A session takes its tenant's limits when it begins (sign-in, tenant switch); a change applies
  to sessions begun afterwards.
- Keycloak's SSO session is at least SupportX's longest, so SupportX decides. After a SupportX
  session timed out, the next sign-in asks for the password again (`prompt=login`): Keycloak's
  own session never signs the browser back in silently.
- Refresh tokens rotate (audit row 26): the realm has `revokeRefreshToken` on with
  `refreshTokenMaxReuse` 0 (import files, and the `keycloak-identity` Job on upgraded realms), so
  each refresh token works once. The BFF stores the new token after every refresh; a request
  that finds another one refreshing answers with what it read and never saves it, and one that
  takes the lock after another's refresh uses the stored token, never its spent copy.
- Deactivating a person ends their sessions in the tenant (the "ended at" marker, WP-021) and
  closes their live connection at once. Their Keycloak sessions stay, because one Keycloak user
  serves all of a person's tenants; signing in again here is refused.

## The mobile app policy (REQ-SEC-047; WP-057 S6b, migration 0206)

Set on Admin › Sign-in and security › Mobile app, saved on its own (If-Match on the settings'
version, so a stale card gets 409 and never overwrites another card's save) and audited.

**Enforced by the server:**
- **Allowed** (on by default). Off: the app's sign-in is refused before anyone is provisioned or
  any session exists, logged in the sign-in log (`mobile_not_allowed`), and the app is sent back
  with `auth_error=mobile_not_allowed` plus `auth_message`, the organisation's own text in the
  person's language (else the tenant's default; else none, and the app shows its label). The
  text is plain, one line, at most 500 characters, cleaned on save and again on the way out.
  Switching it off ends every mobile session of the tenant at once (a tenant marker checked for
  mobile sessions only); web sessions carry on.
- **Two-step sign-in on mobile:** someone without a second factor enrols before the app opens,
  with no grace period.
- **Session limits:** the mobile session's idle and absolute limits (idle 5 minutes to 24 hours,
  absolute up to 30 days); none set, the person's web app's limits.

**Enforced by the app, on the device (client-enforced):** the server states these through
`GET /api/v1/auth/mobile/policy` (a mobile session only, policy only, no secrets) and cannot
prove the device applied them:
- asking for the phone's PIN or biometrics after the app was in the background longer than the
  set time (1 to 60 minutes);
- clearing the app's local data at sign-out (on by default).

## Single sign-on (REQ-SEC-007, REQ-SEC-008)

Life cycle: **draft → tested → on ⇄ off**, removable at any time.

1. **Add.** Microsoft Entra ID, Okta, Google, any OpenID Connect provider, or SAML 2.0.
   - OpenID Connect: SupportX reads the issuer's discovery document; its issuer must be the one
     typed. With a secret, it asks the provider whether it accepts the client (only
     `invalid_client`, or Keycloak's "Invalid client credentials", means no).
   - SAML: metadata uploaded or fetched from its address, read by Keycloak's import endpoint;
     or the sign-in address and certificate by hand. The certificate must be valid now.
   - The provider is created hidden, linked to the tenant's organization, with its mappers
     (email, names, department, site). Its email domains become the organization's domains,
     routed to it. Public mail domains are refused; a domain another organization has is refused
     by Keycloak; two set-ups of a tenant never share one.
   - Fetches go through the one guarded client (`app/shared/egress`, ADR-043 §8; WP-057 S1,
     audit #3): the host is resolved once and the connection is pinned to the checked address;
     never link-local (cloud metadata), multicast or unspecified addresses; private ranges, CGNAT
     and loopback only where the installation lists them in `SUPPORTX_EGRESS_ALLOW` (an on-prem
     provider on a private network is listed there), loopback also with
     `SUPPORTX_SSO_FETCH_ALLOW_LOOPBACK=true` in the dev and test profiles only; any port; no
     redirects, 1 MB.
2. **Test**, in a private window. The admin copies the link; the private window goes straight
   to the provider (`kc_idp_hint`), lands on `/sso-test-done` (no session needed), and the admin's
   screen shows who signed in and what came for department and site. No SupportX session and no
   person are created; the tested Keycloak session ends at once. In the admin's own browser
   Keycloak refuses (`different_user_authenticated`): it never switches people in one session.
   A refusal Keycloak records is shown in plain words; a SAML signature that does not match is
   not recorded, so after a minute the screen says the other window's error is the reason.
3. **Switch on.** Shown on the tenant's sign-in page. If chosen, people whose email is in its
   domains go straight to it (`autoRedirect` on the domains, only while on). A first sign-in
   creates the person (if people creation is on) with the department and site the provider sent,
   matched by code or name.
4. **Change.** Changing how SupportX connects sends the set-up back to draft (test again); an
   "on" set-up must be switched off first. The client secret is write-only: leave it empty to
   keep it.
5. **Remove.** The Keycloak provider is deleted and the domains only it added are given back.

### Security notes

- The service account can manage every user of the realm: tenant scoping is SupportX's (ADR-036
  item 2), tested in `tests/db/test_identity_api.py`.
- IdP group attributes are written by the provider's mappers at each sign-in (FORCE) and read
  then cleared by SupportX under a per-person lock; no person and no tenant admin can write them
  (ADMIN_EDIT, and the identity account never holds manage-realm).
- Existing Keycloak accounts are linked only through Keycloak's default flow (confirm, then
  prove the account). Automatic linking is never configured: in a shared realm one tenant's
  provider could otherwise sign in as another tenant's user.
- **Multi-tenant installations** (`SUPPORTX_MULTI_TENANT=true`, chart `multiTenant`) route only
  email domains the organization has verified; others are refused (`sso_domain_unverified`, D-098).
  The DNS TXT proof that verifies them comes with the SaaS cell (WP-014d). Single-tenant
  installations are unaffected.

## Groups from identity providers (REQ-SEC-014; WP-057 S5c, D-188)

- **Mappings:** an external group, exactly as the source sends it, gives one role or one support
  group (`/identity/group-mappings`). The sources are a directory connector (Entra ID or LDAP
  sync) or an SSO set-up that follows groups (OIDC only; its claim is a plain name, never a
  standard identity claim such as `email`, never `sx_…`). Tenant admin and the `never_via_idp`
  rights need the tenant's opt-in. Removing a mapping people hold access through asks whether
  they keep it (hand-made from then on) or lose it now.
- **At each sign-in through the tenant's own provider:** under the person's lock, SupportX
  reads and clears that provider's four attributes, then follows them in one transaction, whose
  commit refreshes compiled permissions before the session exists:
  - `seen` absent, an overage, `hasgroups`, or a list out of bounds: no change
    (`idp_groups_unverified`);
  - otherwise the groups as sent; none sent means in no group now;
  - the admin API or the follow failing: the sign-in is refused (`idp_groups_unavailable`).
- **Which access applies where (D-188, strict):** hand-made access in every session;
  directory-managed access in every session but break-glass; SSO-managed access only in a session
  through **this tenant's** provider that the mapping names (a password, LDAP or break-glass
  sign-in, an API key, a job and an act without a session, such as a mail approval, never get it).
  Routing still counts every membership; opening a record enforces the session's own access. The
  compiled permissions are cached per source, so a password and an SSO session never share one.
  A refusal of a right held only through a sign-in group says so (`sign_in_group_only`), and the
  profile lists that access by name.
- **Stopping:** turning following off removes the importers first, then clears what sign-ins left
  on people (only on that change, not every save). Changing the claim while following clears
  nothing: the next sign-in rewrites the attributes.

## Password policy (REQ-SEC-005; D-089 D1 c, D2)

- One policy for the installation (a shared realm has one), edited by tenant admins in **Admin ›
  Sign-in and security › Password policy**; Appendix A defaults: 12 characters (8 to 64),
  upper, lower, digit and special character, the last 5 refused (0 to 24), no expiry (0 to 365
  days), breached list on. Multi-tenant installations (`multiTenant`) keep the platform's policy:
  the card is read-only and a change is refused (`password_policy_platform`). Per-organization
  rules are V1 (a Keycloak extension, D-089 D1).
- Saving sets the state to **applying** and emits `identity_access.password_policy.changed`; the
  consumers worker (`identity_access__password_policy_apply`) writes Keycloak's policy string
  (`domain/password_policy.py`) as `supportx-realm` and records **applied**, or **failed** with
  a reason the card explains (`password_policy_not_configured`, `_keycloak_unavailable`,
  `_refused`) and an "Apply again" button. Never retried silently.
- Keycloak enforces it on every page that sets a password (invitation, reset, required new
  password, my account), with its own messages: Keycloak ships Arabic; the SupportX login theme
  adds Urdu (and reads Urdu right to left) and a clearer breached-password message.
- **Breached list:** `files/keycloak/password-blacklists/supportx-breached.txt` (SecLists top
  100,000, MIT; printable ASCII, 8+ characters, lowercased: 46,941 entries; its README has the
  source and filter). Read offline from Keycloak's `data/password-blacklists`: on Kubernetes the
  Keycloak pod's init container copies it there from the release's backend image (it is too big
  for the Helm release, a Secret of at most 1 MiB, so the chart leaves it out); the Compose stack
  bind-mounts it. A larger list of the same name: a ConfigMap named in
  `keycloak.passwordBlacklists.configMap`.
- Lock-out stays the realm's brute-force setting (5 failures); REQ-SEC-005 AC2's "when to try
  again" message is session 3's.

## Invitations (REQ-SEC-018..020; D-099)

- From a person's record (**Admin › People**, the person drawer, `users.manage`): "Send an
  invitation" for an active person who may sign in and never has; "Send again" while one waits.
  **Admin › Sign-in and security › Invitations** lists the newest 200 with their state, sends
  again or withdraws, and sets how long links work (7 days, 1 to 30).
- Keycloak sends the e-mail (`execute-actions-email`, UPDATE_PASSWORD) in the tenant's brand and
  the person's language, from the installation's sender; never the inviting admin's address.
  Someone who already has a Keycloak password (from another tenant) gets the membership and no
  e-mail (`existing_account`). Life cycle and rules: `service/invitations.py`.
- Live: list channel `invitations` (users.manage) on `identity_access.invitation.changed`.

## Password reset (REQ-SEC-006, REQ-SEC-035)

- "Forgot password?" on the sign-in page leads to SupportX's `/password-reset` page (console and
  portal, no session needed; `SUPPORTX_PASSWORD_RESET_URL` in Keycloak's environment). The answer
  is always the same; within 5 requests per address and 20 per network address an hour Keycloak
  sends its set-password e-mail, valid 60 minutes, once. People who sign in only through single
  sign-on get nothing.
- An admin can **require a new password** at the next sign-in (person drawer): Keycloak's
  required action, and the person's sessions end at once, in Keycloak too.

## Lock-out (REQ-SEC-005 AC2; D-103, D-104)

- 5 failed sign-ins, then 15 minutes; each further failure adds 15 minutes, at most an hour;
  failures are remembered 12 hours; a successful sign-in resets them. Keycloak cannot double the
  wait (measured on 26.8.1). The deploy step moves a realm from the shipped old values only.
- Every failed sign-in shows the same text (en/ar/ur), which says when to try again and never
  whether the account exists or is locked.

## Two-step sign-in (REQ-SEC-022, 024, 025; D-104)

- Keycloak keeps the authenticator (TOTP, any app) and the recovery codes, and asks for them
  after the password. SupportX decides who must have it: **Admin › Sign-in and security ›
  Two-step sign-in**, off, optional or required per role (Appendix A defaults), with how many
  holders have set it up, and the grace period (7 days, 0 to 30).
- Required: a reminder with a set-up button during the grace period; after it the person's next
  sign-in makes them set it up first (Keycloak's required actions, added at sign-in and by the
  hourly `identity_access__mfa_enforce` schedule). A person in several tenants gets the strictest.
- Reset: a person's drawer, `identity.manage`, never your own; audited; the person is e-mailed.

### Passkeys and security keys: the realm part (WP-057 S6a, REQ-SEC-023)

The identity step (`tooling/keycloak_identity.py`) prepares the realm on every deploy run, from
lane C's step-0 capture of Keycloak 26.8.1:

- **Registration:**
  - `webauthn-register` stays enabled, so a person can add a security key as a second factor.
  - `webauthn-register-passwordless` stays **disabled** until password-free sign-in works. This
    is the coordinator's ruling (c), 2026-12-01, carried out in #658. While the username form
    offers no passkey, such a key could only become a person's sole "factor", and Keycloak's
    second step ignores it.
  - The flag is `PASSWORDLESS_REGISTRATION` in `tooling/keycloak_identity.py`. Every deploy run
    switches the action off again if someone enabled it by hand.
  - The switch is realm-wide, not per MFA tenant: a password-free key has no use anywhere until
    the form offers it.
  - **Follow-up**, tied to item 30: turn the flag on with password-free sign-in, and from then
    on refuse a password sign-in by a passkey-only holder on a tenant that requires MFA.
  - People who registered a passkey before #658 follow the grace and enrol rules. When they add
    a second factor, it is audited and they get a notice (ruling (b)).
- **The bound browser flow only:** the step reads the realm's bound browser flow (`browserFlow`).
  If an operator bound a custom flow, SupportX leaves its steps alone and logs that it skipped
  it. Its arrangement, and offering security keys in it, is then theirs.
- **Security key as the second step:** the browser flow's `webauthn-authenticator` (Keycloak
  ships it DISABLED in "Browser - Conditional 2FA") becomes ALTERNATIVE beside the code
  generator, and is put back if switched off. An operator's REQUIRED is kept (stronger, never
  weakened). Which tenants and roles may use it stays SupportX's decision.
- **Each step's `amr` value** (`default.reference.value` in its authenticator config, RFC 8176):
  password form `pwd`, code generator `otp`, security key `hwk`. They're set, and put back if
  changed; a step's other config settings are kept. Keycloak 26.8.1 lists these steps as
  `configurable: false` but stores the configs (lane C's re-run, 2026-11-30: all three linked).
  If it refuses one, the deploy logs that and goes on. The passwordless step's value comes with
  passwordless sign-in itself (see below).
  The direct-grant flow's password and code steps get `pwd` and `otp` too. The dev quick
  sign-in (D-151) is a direct grant with the persona's code, so without them its token had an
  empty `amr` and the "second factor not used" rule refused every enrolled persona (lane C's
  spike on 26.8.1, 2026-12-01: `[]` before, `["pwd", "otp"]` after). Only the dev realm's
  quick-sign-in client allows the password grant (D-200), so elsewhere it changes nothing. A custom
  bound direct-grant flow is skipped.
  Each of these configs also sets `default.reference.maxAge` to the SSO session maximum (30
  days). Keycloak keeps a step in `amr` only while `step time + maxAge >= now`, and the default
  is 0. So before this fix the token had to be issued in the same second the step finished, and
  a code exchange that crossed a second boundary carried `amr: []`. The "second factor not used"
  rule then refused it at random, worse on slow links (the recovery-code flake on #798, #872,
  #888 and #936, captured 2026-12-15 as `acr=1 amr=[]`). `amr` says how the session signed in,
  so it counts for the session's life: SupportX's maximum, or the realm's own when an operator
  set it longer (remember-me's too when it is on). A shorter maxAge is raised and a longer one
  kept. It takes effect at the next deploy (the identity Job sets it), and for sessions already
  open too: Keycloak keeps each step's time in the session and reads the maxAge when it issues
  a token.
  Recency is never read from `amr`: step-up uses `auth_time` (`prompt=login`, `max_age=0`,
  confirm.py; `RecentAuth`).
- **The passwordless policy** is a security baseline, set again on every run:
  - a discoverable credential (`webAuthnPolicyPasswordlessResidentKey` "required"; the older
    `…RequireResidentKey` is deprecated in 26.x and never written);
  - user verification required;
  - attestation "none".
- **How it's written:** Keycloak 26.8.1 answers 204 to a partial realm PUT of these keys but
  keeps the old values (lane C's pair run, 2026-11-30). So the step sends the whole realm
  representation back with only these keys changed, then reads it back. A key that didn't take
  fails the deploy step loudly, naming the key, never its value.
- **Its RP ID is set once, never again:** empty (the realm's own public host) when the realm has
  none. Every sign-in page, tenant addresses included, serves Keycloak on that one host (S6a
  point 2). A passkey is bound to its RP ID, so changing it would orphan every registered key.
  If an operator set another value, it's kept, and the deploy logs a warning naming the setting
  (never the value).
- **`amr` in the ID token** of the console and portal clients (`oidc-amr-mapper`): never in the
  access token or userinfo. It's put back exactly if changed. What 26.8.1 actually puts in it
  (lane C's re-run, 2026-11-30):
  - password plus a security key as the second step: `["hwk"]`;
  - password alone: `[]`. **`pwd` never appears**, although its reference is stored (perhaps a
    max-age is needed, or the identity-first form splits the step). It's not needed: what
    SupportX asks of `amr` is whether a second factor happened.
  - **The rule SupportX uses:** MFA happened only when `amr` holds `hwk` or `otp`. **Never** "the
    person has a key": someone who holds only a passwordless credential signs in with a password
    alone and is **not** asked for a second step (Conditional 2FA counts the `webauthn` type, not
    `webauthn-passwordless`), and their `amr` is empty. A user-verified passkey counting as MFA
    (S6a point 1, decided (a)) comes from a passwordless sign-in, which isn't offered yet.
  - **`acr` is always "1"** (no level-of-assurance mapping): SupportX never reads `acr` for this.
- **Passkeys on the existing sign-in form:** Keycloak 26.8.1 has the `PASSKEYS` feature on by
  default, but the re-run found **no passkey offer on the page** and no realm key for it. It may
  need the Organization identity-first form off, or a newer realm switch. That's the open
  question for passwordless sign-in; SupportX sets nothing for it yet.
- **Not yet in the realm:** the passwordless *browser* alternative. In 26.8.1 the `forms`
  sub-flow has the username-and-password form as REQUIRED, and Keycloak ignores an ALTERNATIVE
  beside a REQUIRED step at the same level. Offering passkeys at the first step needs a
  restructured or new browser flow, which changes every person's sign-in pages. That's its own
  decision (see the S6a realm PR).

## Dev quick sign-in's own client (D-200)

The dev quick sign-in (D-151) signs a showcase persona in with Keycloak's password grant. Since
D-200 that grant goes to its **own client**, never the console's or portal's:

- **`supportx-quick-sign-in`** is in the dev realm file only, with a fixed internal ID. It is
  confidential, allows the password grant only (no browser flow, no redirect address), and has the
  console's mappers (`organization-membership`, `realm-roles`, `sign-in-identity-provider`) plus
  `authentication-methods` (`amr`, ID token only). The realm's direct-grant flow gives `amr` its
  `pwd` and `otp` (#671). Its secret is `${SUPPORTX_KC_QUICK_SIGN_IN_SECRET}`, from the dev
  `.env`'s `KEYCLOAK_QUICK_SIGN_IN_CLIENT_SECRET`.
- **Never in a cluster:** the base realm leaves it out (`tooling/keycloak_realm.py`), the chart's
  dev import removes it (`templates/keycloak.yaml`), and the chart refuses
  `SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_ID`/`_SECRET`.
- **The console and portal never allow the password grant**, the dev realm included. The realm
  Job's baseline (`shipped_client_keys()`) and the address job's drift check are the same on every
  install: turning it on is drift, reset and audited. Neither the realm Job nor the address job
  reads, resets or creates the quick-sign-in client. The #655 interim (a baseline following
  `SUPPORTX_DEV_QUICK_SIGN_IN`) is gone.
- **Settings:** `SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_ID` (default `supportx-quick-sign-in`) and
  `SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_SECRET`, refused outside the dev profile; the ID may never be
  the console's or portal's. Without the secret a button answers `quick_sign_in_not_configured`.
- **How its tokens are accepted:** the ID token is checked as for any sign-in (signature, issuer,
  expiry), with `aud`/`azp` required to name the quick-sign-in client. No audience mapper adds the
  console. The session records `oidc_client = "quick_sign_in"`, and
  `domain/quick_sign_in.accepted_client_id` decides which client a session's tokens must name: the
  app's own client for every other session; the quick-sign-in client **only while
  `dev_quick_sign_in` is on**; otherwise none. Refresh and Keycloak sign-out go to the client that
  issued the tokens (Keycloak refuses another client's refresh token). With the setting off, such
  a session is never refreshed and ends at its next refresh; its Keycloak session ends on its own
  expiry. A confirmation (REQ-SEC-027) replaces its tokens with the app client's own, and ends the
  old Keycloak session through the quick client.
- **An existing dev realm** (the shared stack, older stacks) gets the client through `make
  keycloak-dev-sync` (`tooling/keycloak_dev_sync.py`): it adds the client (or puts back its
  settings, mappers and secret), turns the console and portal password grant off, and raises the
  dev session lifespans. Whole representations, every write read back; loopback Keycloak, the
  quick sign-in on and localhost-only redirect addresses, or it refuses. Idempotent.
  **One-time steps on a running stack:** `make dev-init` (adds the secret to an older
  `deploy/compose/.env`), `make dev-quick-sign-in` (copies it into `backend/.env` as
  `SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_SECRET` and runs `make keycloak-dev-sync`), restart the API.
  By hand: `make keycloak-dev-sync`, put the secret in `backend/.env`, restart the API.

## My account (REQ-SEC-028)

- Console: My profile; portal: My account. Password change, MFA set-up and new recovery codes
  go to Keycloak's pages (`GET /api/v1/auth/account-action?action=…`), which ask for the current
  password; the browser comes back with the result. Recent sign-ins from Keycloak's login events.
- Idle timeout: a warning 2 minutes ahead (the person's own activity counts), then signed out on
  screen; the new-incident form keeps what was typed through it (`useKeptDraft`).

## Scope for workers (D-052)

`identity_access.subject_for(session, tenant_id, user_id)` gives code without the app (the
consumers worker: exports, scheduled reports) the user's compiled subject, read from the
database now: the API's own compile (same catalogue, roles, memberships, entitlements), so a
worker decides exactly as the API would. A deactivated or deleted user gets the subject that may
do nothing. Tested against the API's compile in `tests/db/test_subject_for.py`.


## Tenant sign-in addresses (ADR-031; #579, D-190)

A sign-in from a tenant's own address (`<slug>.<base domain>` or a verified custom domain) keeps
its callback there, so each such host must be a redirect URI and web origin of
`supportx-console` and `supportx-portal`.

- **No long-running process writes them (D-190).** On `organization.domain.changed` (verified,
  removed, failed) and `organization.tenant.provisioned`, the consumers worker only marks the
  tenant pending (`sign_in_address_states`). It holds no Keycloak credential for this.
- **A short job writes them**, `python -m workers.sign_in_addresses`: a Helm post-install and
  post-upgrade hook (`deploy`) and a CronJob every 2 minutes (`cron`), which exits at once when
  nothing is pending and the last full check is under an hour old.
- **Its Keycloak account, `supportx-addresses`,** authenticates with a **signed JWT**
  (`client-jwt`, ES256 pinned): no shared secret exists. The job's pods hold the **private key**
  (a 0400 read-only file, its own Secret, no other consumer); the realm Job registers only the
  **public JWKS** (a ConfigMap). The account has no realm-management role, a 60 s token, and one
  fine-grained (FGAP v2) permission, view and manage on the two clients only.
- **Its database login is its own role, `supportx_addresses`:** no BYPASSRLS and no grant on any
  business table. It reaches tenant data only through SECURITY DEFINER functions:
  organization's `organization_sign_in_hosts()` (each tenant's slug and verified domains; see
  branding.md), and identity's `sign_in_job_state()` and `sign_in_record(...)`. Plus its own run
  table (operations only: status, last run). Every run's reason is a closed code (`not_configured`,
  `another_run`, `drift`, `invalid_value`, `refused_change`, `keycloak_unreachable`,
  `keycloak_refused`, `keycloak_invalid_answer`, `db_error`, `internal_error`), never an
  exception's text.
- **The realm Job's drift entries** go into the platform chain as its own role,
  `supportx_platform_audit_writer`: EXECUTE on the append definer only.
- **What a run may do:**
  1. take an advisory lock;
  2. refuse to write a client whose shipped settings changed (`drift`): the baseline is what the
     realm Job ships and resets, never read back from the client;
  3. validate each value (SupportX's shape only, https, a tenant's verified host);
  4. register additions before writing;
  5. re-read and write only if nothing but `redirectUris` and `webOrigins` differs from what it
     checked (`refused` otherwise);
  6. remove only entries it registered itself, and none when a tenant couldn't be read.
- **Audit:** every run is an entry in the **platform audit chain** (ADR-054,
  `identity.sign_in_addresses_run`; drift as `identity.sign_in_client_drift`, key names only).
  Each tenant whose addresses changed gets `identity.client_addresses_changed` in its own chain,
  written by the worker from the job's event.
- **Screens:** the domain screen and the Security overview show the tenant's state
  (`GET /api/v1/identity/sign-in-addresses`: pending, registered, failed, refused, drift), live
  through `identity.sign_in_addresses_changed` on the tenant channel. After 3 failed runs in a row
  the state says `failing`.

## Operators

- New installation or upgrade: nothing to do; the chart's Job sets up the service account.
- If the bootstrap admin was replaced, the Job says so and exits 0. Create the client by hand
  once: confidential, service accounts only, the secret `keycloak-identity-secret`, and the four
  `realm-management` roles above; then turn on login events, declare `sx_department` and
  `sx_site` in the user profile (admins view and edit), and set the user profile's
  **Unmanaged attributes** to **Admin can edit** (D-187).
- **Group mappings from a provider (WP-057 S5c, D-187):** a provider's groups arrive in per-alias
  user attributes (`sx_groups_<alias>`, `sx_groups_seen_<alias>`, `sx_groups_overage_<alias>`,
  `sx_groups_hasgroups_<alias>`), which Keycloak keeps only because the realm keeps undeclared
  attributes for admins. The Job sets that on every run. Never set it to **Enabled**: people
  could then write their own groups, and SupportX would grant what they wrote. SAML providers
  can't carry groups yet (`idp_groups_saml_unsupported`).
- The password policy needs `supportx-realm`: `deploy/scripts/secrets.sh` adds
  `keycloak-realm-secret` to an existing secret; the next Helm revision's Job makes the client.
  Without it the policy is saved but not applied (the card says so). By hand: a confidential
  client, service accounts only, `realm-management` role `manage-realm` and nothing else.
- **Tenant sign-in addresses (D-190):** `deploy/scripts/secrets.sh` makes the job's key pair
  before install (the private key in the Secret `supportx-sign-in-addresses`, the public JWKS in
  the ConfigMap `supportx-sign-in-addresses-jwks`) and its database role's password
  (`addresses-db-password`). To use your own P-256 key: `secrets.sh --sign-in-key-file FILE`.
  Until they exist, every run says "not set up" and upgrades still go through.
  **Rotation**, each step safe alone, each followed by a Helm upgrade so the realm Job registers
  the JWKS:
  1. `secrets.sh --rotate-sign-in-key` adds a new public key and stages the new private key;
  2. `secrets.sh --switch-sign-in-key` moves the job onto the new key (the next run proves it);
  3. `secrets.sh --retire-sign-in-key` removes the old public key.
  Every run is a fresh pod, so no restart is needed. A `drift` state means someone changed a
  sign-in client's settings: check them, then run a Helm upgrade (the realm Job restores the
  shipped settings and audits what it reset). By hand: a confidential client authenticated by
  signed JWT with your public JWKS, service accounts only, no realm-management role, FGAP v2 on,
  and one Clients permission (view, manage) on the console and portal clients for a user policy
  naming its service account.
- Compose dev stack: `make dev-init` (adds `KEYCLOAK_IDENTITY_CLIENT_SECRET` and
  `KEYCLOAK_REALM_CLIENT_SECRET`), `make keycloak-identity`, `make backend-env`. Keycloak needs
  recreating once for the breached-list mount and the reset page address. Sign-in addresses:
  add `SUPPORTX_ADDRESSES_PASSWORD` to an existing `.env` and run `make db-bootstrap`, then
  `make keycloak-identity` (it makes a local key pair in `deploy/compose/.sign-in-key`, never
  committed) and `make sign-in-addresses mode=deploy`; afterwards `make sign-in-addresses` after a
  domain change. Dev has no NetworkPolicy; the cluster's job has one.
