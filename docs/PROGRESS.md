# SupportX v2 — Progress

## Current status

- **Stage:** 0 — Foundation (architecture.md §17). In progress: 14 of 16 work packages done
  (WP-014 = part 1 of 4; 014b-d are planned below).
- **Last completed:** WP-020f (resolution, closure, reopen and cancel; D-107), 2026-10-28.
  Before it WP-029-FIX (D-105) and WP-029 parts 1 and 2 (D-097, D-102, ADR-035); WP-021-FIX
  (D-096); WP-021 (D-092, ADR-032); WP-026 (custom fields). Lane B: WP-039 sessions 1-3,
  WP-023 notifications (D-106, in review).
- **Next work package:** lane A: WP-025 session 4 (sessions 1-3 built, #152 merged, #172);
  then the batched QA round (WP-020e + WP-025), WP-028, WP-030, WP-031, WP-032. Lanes: see docs/LANES.md.
  The shared dev stack runs from `../supportx-v2-stack` (main).
- **Other open packages:** WP-015 (clickable prototype), WP-013 (licence core), WP-014b.
- **Speed mode (D-122, until the MVP):** only the fast checks gate merges; e2e, the cluster, PDF and
  worker-resilience jobs run nightly and on PRs labelled `full-ci`. **WP-043 makes the full gate,
  e2e included, required again before the pilot.**
- **Lane C (reports, dashboards and knowledge):** WP-035 sessions 1-4 done (engine #73, viewer
  #77, export #84, scheduled reports #88), on lane A's incident source, e2e in English and Arabic;
  the 1M-row volume test runs in GitHub (`report-scale.yml`; slowest median 0.73 s at 1M). QA
  round done (~/Desktop/qa-wp035, 8 bugs), all fixed in WP-035-FIX (#103). WP-036 dashboards
  merged (#106), free-form layout follow-up (D-110, #115). WP-033 knowledge (plan D-108, moved
  from lane B): session 1 merged (#118); session 2 (review, publishing, withdrawal, trash,
  requesters, notifications) built, waiting for the merge queue; sessions 3-4 next. Lanes and claimed
  numbers: docs/LANES.md.
- **Working mode:** two lanes (MVP build plan): lane A = the WP-020 chain (main folder), lane B =
  WP-018 audit log (done 2026-10-26), then branding (done 2026-10-26, branch `feat/branding`,
  D-078). Lane B's next WP follows the MVP build plan.
- **Realtime `covers` (§8.3, lane C's 2026-11-24 bundle):** every channel hook names the queries it
  covers, so no refresh is dropped. Files still to convert are listed in
  `frontend/packages/eslint-plugin/channel-covers-pending.json` (93 at merge: lane A 48, lane B 45).
  Each lane removes its files as it converts them, and the list is deleted when it's empty.
  - [x] API, lint rule, package test and lane C's 23 files.
  - [x] Lane A's files, including the S3a ServiceRequestPage (none left on the pending list, 2026-12-14; the 10 admin and identity files went to lanes B and C).
  - [ ] Lane B's files.
  - [ ] The empty list deleted (its own one-line PR).
- **Blockers:** None. Homebrew, k3d 5.9.0, kubectl 1.37.1, Helm 4.3.1 and Rust 1.99.1 are installed
  on the dev Mac; Docker Desktop has 12 GB (D-038).
- **Repository:** https://github.com/devhat-pm/supportx-v2, **temporarily PUBLIC** (D-018) until
  the account billing problem is fixed; then set back to private (D-015).

### Known gaps

- **Approvals from before 0243, and owner rows, stay open when their person leaves (lane A,
  2026-12-11; lane B's plan approval, condition 6).** Since 0243 a change's or release's open
  approval closes when its person leaves the role that put them there. These rows do not:
  - rows opened before 0243 carry no source, so a role change never closes them (today's
    behaviour, until their level is decided or the record moves on);
  - a workflow approval node's rows (`workflow_approvals`), even when the node names a record
    role: they record no source yet, so they stay open until the node is decided;
  - a service request's stage rows other than an owner's (a person, a manager, a group's
    member, an answer): a request stage names no record roles, so nothing removes them;
  - a service request's asset-owner and CI-owner rows record their asset or CI (`source_ref`),
    but nothing closes them when the ownership moves yet: work_items may not query assets or the
    CMDB (rule e). **Follow-up, lane B:** `assets.owner_changed` and `cmdb.ci_owner_changed`
    through the outbox (record ID, old and new owner, version; IDs only); then lane A adds the
    work_items consumer, which opens the new owner's row first and closes the old owner's (or
    their delegate's) open row, under the same swap rule.
- **Merged and converted records close with no closure code (the coordinator, 2026-12-11).** An
  approval rejection that closes a change or a request now closes it with the system code
  "approval_rejected" (seed v8). A merge or a convert keeps no code on purpose: the status
  (Merged, Converted) says why. Any future "closed without a code" count must leave those two
  statuses out; no report counts it today. The change success rate is unaffected: it counts
  implementation outcomes, which a rejected change never has.

- **Possible console vitest load flakes** (lane A, 2026-12-06; the coordinator). A whole local
  console vitest run under load failed 9 tests in 9 files that pass when re-run on their own:
  `src/qa-wp029-refusals.test.tsx`, `src/pages/customFields/qa-wp026.test.tsx`,
  `src/pages/problems/problems.test.tsx`, `src/pages/dashboards/qa-wp036.test.tsx`,
  `src/pages/incidents/mergeConvert.test.tsx`, `src/pages/incidents/qa-wp020b.test.tsx`,
  `src/pages/admin/automation/automation.test.tsx` (availability switch),
  `src/pages/admin/incidents/qa-wp020c.test.tsx`, `src/pages/cmdb/health/health.test.tsx`. Not
  seen in CI yet. If one fails in a CI run, the lane owning that file makes it deterministic.

- **A disabled AD account can sign in until the next changed-users sync (REQ-SEC-012 AC2;
  D-209, Haider's item 57, 2026-12-07):** with SupportX's AD component read-only, Keycloak applies
  `userAccountControl` only when it syncs a person, never at sign-in (lane B measured it, #791).
  D-209 narrows and closes it: the changed-users sync runs every 5 minutes by default (was 30),
  and "Disable in SupportX now" blocks a person at once whatever AD says (migration 0236, lane B,
  branch `feat/d209-sign-in-block`). What remains without a SupportX block: up to about 5
  minutes to the sync for a directory that still accepts the bind or a live single sign-on
  session, then up to 5 for an access token already issued ([deployment.md](deployment.md),
  "Directory sign-in").
  - [ ] **Post-R1 (D-209 option c):** check the directory at each sign-in, so a disabled account
    is refused with no wait for the sync.

- **A legacy workflow waiting on a now-sealed date field (option A, lane A and lane C,
  2026-12-06):** a wait timed by a field (`until_field`) keeps its wake-up time, derived from the
  record's opened date, in the instance state and the step log; the scheduler needs it. New or
  edited workflows can no longer name a sealed field (`automation_field_sealed`), and
  `tooling.sealed_automation_report` lists the legacy ones to fix.
- **AI harmful-output check on staff streams (REQ-AI-022, #668; chosen, lane B and the
  coordinator 2026-12-06):** staff streams: the word list runs before every piece is sent (a
  64-character tail held back); the model's verdict comes at the end and may withdraw text a
  technician has already seen. Requester answers never stream (WP-059a Q6: they fail closed).
  Why not wait for the model's verdict: it needs the whole answer, so waiting would mean no
  streaming at all, the full generation time (up to about 46 s on the local model) before the
  first word; the word list before every piece keeps the plainly harmful from ever being shown.

- **Bulk actions on service requests** (QA10V-05, the coordinator, 2026-11-10). REQ-SR-002 gives
  requests the engine's bulk actions. The API route was already the engine's
  (`/service-requests/bulk`, the visibility-first runner); WP-047a S1 gives the requests list its
  row checkboxes and selection bar with **assign and take**. Close, resolve, cancel and delete
  follow with their own dialogs (as the change list's), recorded for WP-047a S5.
- [x] **`person_placement` fails closed** (lane A, 2026-11-23; lane B's #582 review; lane B
  reviews): an ID with no row this session can see (a random ID, another tenant's user) or no
  ID reads as nobody, not active and unable to sign in, instead of the defaults (active, may
  sign in). The callers that read `active` / `can_sign_in` only become stricter: an unknown
  named approver goes to the backup or administrators, an unknown approver is rerouted, an
  unknown problem approver is refused, and raising on behalf of an unknown person is refused
  by the scope (`on_behalf_out_of_scope`; under `all_users` it used to pass the scope and be
  refused only by a later field check, a 422).
- [x] **Licence features in the route map** (lane C's CI area; the coordinator, 2026-11-23, from
  WP-047a S1). Done (lane C, 2026-11-24):
  - **The Feature column** in `docs/security/route-permissions.md` names each route's licence
    feature and where it's declared: `module` (the module's or router's), `route` (the new
    `app.core.entitlements.requires_feature`, the same check as the router's) or `permission`.
  - **The SIEM add and change routes** declare `siem_stream` on the route.
  - **Still service-only, so not shown yet:**
    - **Whole-route gates.** Their owners add `requires_feature` on the route when next in those
      files: work_items' CI-link and asset-link routes (lane A) and integrations LDAP (lane A).
    - **Conditional on the request** (a feature needed only for one option in the body). These
      stay in the service by design, and the WP's PR body names them: request stages and
      quantities, approver changes, service catalogue, the work item settings check, and the
      personal-data log setting.

- **D-220, ClamAV signatures offline (lane A, 2026-12-11):** no bundled CVDs without Cisco
  Talos's written permission; the customer's own `cvdupdate` (or `freshclam` in the official
  image) is the route, and deployment.md says how. The installer's `signatures` already checks each
  file with `sigtool` (#869). The security overview's Malware scanning tile shows the loaded
  version and its age from clamd's VERSION (warn 7 days, critical 14, platform settings
  `SUPPORTX_FILES_SIGNATURE_MAX_AGE_DAYS` / `..._CRITICAL_AGE_DAYS`), and "not loaded yet, or the
  scanner is not answering" before any are loaded. Pending Haider: the bundle fallback, until Talos
  answers.
- **`supportx-install up` (lane B, when built; the coordinator, 2026-12-10, #869):** with ClamAV
  waiting for its first signatures, `up` installs with ClamAV at 0 replicas and
  `--wait` (post-install hooks find their database), then scales ClamAV up with kubectl, never a
  second helm upgrade (each one restarts the API for its revision's migrations); it waits for every non-ClamAV rollout, exits non-zero naming any that fails
  (lane B: the sign-in addresses hook should also retry an unready database, not only Keycloak),
  and prints the ClamAV next step
  (`supportx-install signatures --dir …`) as its very last line. The air-gap proof's install step
  (`deploy/airgap/ci-airgap.sh`) does this today.
- **A removed role holder keeps their pending approval (lane A slice, migration 0243, after
  P4-15's 0242; the coordinator, 2026-12-10):** a stage approval row does not record that it came
  from a role, so taking someone off the role leaves their pending row (a replaced change manager
  can still approve). The slice records each row's source role and cancels a removed holder's
  pending role-sourced row on the waiting level, audited, with an event (lane C's #876 review).
- **POC runbook (lane C, 2026-12-10):** a POC tenant names a change manager and a line manager
  (or lets the approval administrators decide, with an administrator who is not the requester);
  since #876 they can be named after the move into approval.
- **Releases send no approval notice (follow-up, lane A, 2026-12-10, from #876's review):** a
  release's stage approval opens rows but notifies no approver, first-round or one who joins
  later (#876: a role's new holder joins a waiting level). Changes notify through
  `change_notifications._opened`; releases need the same, with en/ar/ur wording and a test.

### Engineering-practices audit (#444), lane B security items

Branch `fix/security-audit-a` (2026-11-12, docs/progress-log/2026-11-12-security-audit-lane-b.md):
- [x] Row 4, login CSRF: each browser sign-in bound to its browser (per-sign-in cookie).
- [ ] Row 3, egress: SaaS values profile with `networkPolicies.egress.enabled` on. **Blocked:**
  no SaaS values file exists yet (WP-014d builds the SaaS cell); turn egress on there. The
  `fetch.py` DNS-pin part is another lane's.
- [x] Row 14, lane B's part: per-address limits on `/auth/login` and `/auth/callback` (fail
  closed), public branding, domain check, public action links; `organization` limits on
  `/organization/tenant` and `/organization/settings`. Still open: automation (lane C) and custom
  fields (lane A) routes, `/auth/me`, `/auth/sessions`, realtime tokens, `/my-tasks`,
  `/my-reminders`; API keys sharing their owner's budget.
- [x] Row 15, HSTS on the console and portal nginx responses. Still open from the audit's HSTS
  row: the chart's port-80 listener with an https redirect.

Branch `fix/security-audit-b1` (2026-11-12, docs/progress-log/2026-11-12-security-audit-lane-b-b1.md):
- [x] Row 26, API-key HMAC key: `SUPPORTX_API_KEY_SECRET` required in production (32+ characters),
  never the session secret; keys hashed under the old derived key move on their next good call
  while `SUPPORTX_SESSION_SECRET` stays set. Chart passes `api-key-secret`, secrets.sh makes it.
- [x] Row 26, refresh-token rotation: `revokeRefreshToken` on, `refreshTokenMaxReuse` 0 (realm
  files and the keycloak-identity Job); the BFF never saves or re-sends a spent token.
- [x] Idempotency-Key on `POST /api/v1/audit/saved-searches`.
- [x] Row 14 follow-ups: IPv6 counted per /64 in `ip_rate_limit`; a rate-limited callback goes
  back to the app its sign-in started in.
- [x] Row 27, Semgrep in CI with the repo's own rules (`.semgrep.yml`, `make semgrep`); not a
  required check yet.
- [ ] Row 3, LDAP host pin: waits for `app/shared/egress/sockets.py` (`pinned_address`), not on
  main yet.

### Must fix before the pilot

1. **Workers do not survive a PostgreSQL or NATS restart** (found 2026-10-28; product owner:
   must-fix, before the pilot; **lane B**, next after #99 and the CI follow-ups). The relay,
   fanout and consumers workers exited when the dev PostgreSQL and NATS restarted
   ("database system is shutting down", NATS ServiceUnavailable) and nothing brought them back:
   the shared stack delivered no events for about two hours. Required:
   - workers reconnect automatically with backoff when the database or the message bus goes
     away and comes back, with no lost or duplicated effects (outbox and idempotency hold);
   - a worker that cannot recover exits non-zero so Kubernetes restarts it, and its
     readiness/health check reports unhealthy while disconnected;
   - `/ready` and the admin view show event delivery as stalled, so nobody is left guessing;
   - an automated test restarts PostgreSQL and NATS under a running worker and proves events
     flow again.

### Open questions (awaiting product owner)

None.

Resolved 2026-10-24: rich-text editor = Tiptap with server-side sanitising, built with the
first incidents work package (D-036, timing moved by D-040); parity phase 1 questions answered
(D-039 to D-050); k3d installed through Homebrew by the product owner; WP-014 plan
decisions D1-D13 (D-038).

### Open items

1. **GitHub billing (owner action, expected by 2026-10-24):** Actions jobs on the private repo are
   refused ("recent account payments have failed or your spending limit needs to be increased").
   Fix billing, then `gh repo edit devhat-pm/supportx-v2 --visibility private
   --accept-visibility-change-consequences` and re-run CI to confirm it starts (D-018).
2. **Branch protection on a private repo needs GitHub Pro/Team.** `main` protection (required
   checks backend, frontend, pre-commit; strict; no force pushes or deletions) is active while the
   repo is public. GitHub keeps the rule but stops enforcing it once the repo is private on the
   Free plan. Upgrade to Pro (or move to an Extravis org on Team) to keep it, or accept
   unprotected `main`.
3. **Dependabot PR #3 (jsdom 27 → 30, test helper)** awaits review; majors for TypeScript, Ant
   Design and React are ignored per D-014, ADR-002 and CLAUDE.md §3 (PRs #2, #4, #5, #6 closed).
4. **Lane A's part of WP-040 (agreed with lane B, 2026-10-29), after #131–#134 and lane A's
   queue:**
   - Identity keeps one event, `identity_access.user.status_changed` (v1), with two defaulted
     fields: `reason` (`admin` | `directory` | `erasure`, default `admin`) and `source`
     (`entra` | `ldap` | none).
   - work_items consumes it idempotently (by event ID):
     - `disabled` sets `assignee_inactive_since` on that tenant's open incidents assigned to
       the person, per tenant under RLS, through the service (outbox events, live lists);
     - `active` clears the flag only where they are still the assignee;
     - any reassignment clears it in the normal save path.
   - A built-in view "needs reassignment" with a live count, and a record banner "the assignee
     is no longer active", in en/ar/ur.
   - Pending approvals wait for WP-030.
5. **`sr-only` is not defined** (lane C, 2026-10-29): screen-reader-only column titles in Admin
   › Automation (Triggers, Transitions, Business rules, Routing) and Admin › Organization use a
   class nothing defines, so they are probably visible. Switch them to `.sx-visually-hidden` once
   lane C's header branch lands; check with axe and a screenshot.
6. **D-162 (lane B, 2026-11-12): rotatable sign-in key ring built** (ADR-048, migration 0146,
   docs/guides/rotating-the-sign-in-key.md). Lane C's WP-057 is to reuse its blob format and
   key-users hook. Migration 0146's `down_revision` is re-pointed at queue time.
7. **Follow-up: a platform audit log for installation events** (coordinator, #418). Events of
   the installation rather than a tenant (sign-in key rotations, D-162) are written into every
   tenant's log today, by a background announcer; a platform log for the operator would hold
   them once. Needs an ADR (it sits beside ADR-027's per-tenant chain).
8. **Web image on nginx mainline (lane B, 2026-11-24, #596):** `deploy/images/web.Dockerfile`
   runs nginx-unprivileged **1.31.7** (mainline, digest-pinned), because stable 1.30.6 has six
   fixable HIGH/CRITICAL nginx CVEs and no stable 1.30.7 image was published. Move back to the
   stable line once 1.30.7 or later is published. Check it at each Monday re-check.
9. **Release note: CI delete is its own right (lane B, 2026-11-24, #610, a security fix):** vendor
   support could delete, restore and merge CIs through `cmdb.manage` (D-173); `cmdb.manage` is
   now never for support, and for every role `cmdb.manage` no longer stands in for
   `cmdb.delete`. No built-in role changes (the asset manager holds both). **A tenant's custom
   role with `cmdb.manage` but without `cmdb.delete` can no longer delete or restore CIs**: add
   `cmdb.delete` to it. Asset delete by vendor support waits on the product owner's decision
   (`assets.delete`, or `assets.manage` never).
10. **Known failover latency: Valkey (lane B, 2026-11-24, measured):** while Sentinel fails over,
   a request that checks its session waits up to about **15.5 s**, then answers. That is the API's
   Valkey client (`app/core/valkey.py`, valkey-py 6.2.0): its default 5 s socket timeout (the
   connect timeout falls back to it) times 3 retries, plus the backoff. It is bounded: measured
   on a throwaway master, replica and three sentinels at the chart's 10 s down-after, the master
   paused or black-holed, the read came back from the promoted replica after 15.5 s. Not tuned
   now (coordinator). The HA smoke's Valkey step records where each failed write waited (curl's
   phases) and times the master's name lookup from the API pods, so the nightly shows whether a
   slower write is DNS or this latency.
11. **Release note: deleting an asset is its own right (lane B, 2026-11-24, D-185, a security
   fix):** `DELETE /assets/{asset_id}` needs `assets.delete`; `assets.manage` no longer stands in,
   and vendor support never holds it. Migration 0202 gave `assets.delete` to every role that held
   `assets.manage` (same scope), so existing roles keep deleting; its log counts the roles held by
   service identities, for an admin to review. **A role made from now on needs `assets.delete`
   ticked to delete assets.** Merging away an asset, a bulk delete, and setting or previewing an
   overdue-scan rule whose action is the trash need it too. An overdue rule set to trash whose last
   saver doesn't hold `assets.delete` tenant-wide (one saved before the upgrade, by a site-scoped
   deleter, or by someone who later lost the right) is paused before it trashes anything, and the
   people who may delete and configure assets are told: someone with tenant-wide `assets.delete`
   saves it again to turn it back on. A deleter limited to some sites can no longer save or own a
   trash rule, since the rule trashes across every site.
12. **OpenFeature is approved but not set up (lane C, 2026-11-25; the coordinator):** D-004 lists
   the OpenFeature SDK for release flags, but no SDK, provider or flag exists in the backend or
   the frontend yet. WP-057 S5c-1a uses a module constant (`SSO_GROUP_MAPPINGS_READY`, deleted by
   S5c-1b) instead. The first lane that needs a real release flag sets OpenFeature up in its own
   PR, with lane B reviewing core.
13. **Follow-up, lane B (lane C's #721 note, 2026-12-03):** a quick sign-in whose session path fails
    with anything other than a policy refusal or `MfaEnrolmentDue` still leaves the Keycloak
    session it opened. End it in a `finally` for every failure after the password grant.
14. **Follow-up, lane B (after Release 1; from #740):** knowledge's `articles.settings_row` and
    `article_types`, and organization's `instance.settings_row` and `default_desk`, still insert on
    first read. PRT-032's preview seeds them at start (#739), but a read should never write. Move
    them to lane C's pattern (#740): readers get unsaved defaults, only a change saves the row.
15. **Follow-up, lane C (#728 review, ADR-055 §6):** after a long read-only spell, report schedules
    send one late report each on restore. A run due more than `RESTORE_WINDOW` (24 h) ago should be
    recorded as skipped (`stale_on_restore`) instead.

Resolved 2026-10-22 — see `docs/DECISIONS.md`: monitoring scope (D-001), roadmap authority
(D-002), local cluster tool (D-003), stack additions (D-004), v1 migration (D-005), Urdu (D-006),
ADR owners (D-007), prototype design input (D-008), BFF location (D-009), Keycloak tenancy (D-010),
Redis licence (D-011); helper libraries, i18next, TypeScript version (D-012..D-014); GitHub
private repo + Actions (D-015), S3-only object storage (D-016), Temporal without auto-setup (D-017).

## Stage 0: Foundation — work packages

Stage 0 outcomes (§17): ADRs signed off; repo, CI/CD, environments; identity, tenancy and RLS;
outbox and event bus; realtime pipeline; design system; licence core prototype; clickable prototype
of console and portal. Each WP is sized for one Claude Code session. Status: `[ ]` todo,
`[~]` in progress, `[x]` done.

### [x] WP-001 — Monorepo skeleton and dev tooling (done 2026-10-22)
- **Goal:** Empty-but-real monorepo matching CLAUDE.md §4, with all quality tools wired.
- **Scope:** `backend/` uv project (Python 3.12, ruff, mypy strict, pytest, import-linter with a
  module-boundary contract, `GET /api/v1/health`); `frontend/` pnpm workspace with empty `apps/console`,
  `apps/portal` and `packages/*` stubs (tsc strict, ESLint, Prettier, Vitest); `deploy/`,
  `licence-core/` placeholders with READMEs; root task runner (Makefile) with `lint`, `typecheck`,
  `test`, `format` targets.
- **Acceptance:** `make lint typecheck test` passes on a clean clone for both backend and frontend
  (with one trivial test each); Python pinned to 3.12 via uv; pnpm via corepack; no dependency
  outside CLAUDE.md §3.
- **Depends on:** —

### [x] WP-002 — Local dev stack (Docker Compose) (done 2026-10-22)
- **Goal:** One command brings up every backing service for local development.
- **Scope:** `deploy/compose/docker-compose.yml` for PostgreSQL 16 (+ pgvector), PgBouncer, NATS
  JetStream, Temporal (+ UI), Centrifugo, Keycloak, Valkey, OpenSearch, MinIO, Mailpit, ClickHouse,
  ClamAV; profiles core (default) and full; named volumes prefixed `supportx_dev_`; health checks;
  `make dev-init/dev-up/dev-up-full/dev-down/dev-ps/dev-logs/dev-check/dev-reset` (`dev-down` never
  removes volumes; `dev-reset` asks for "yes"); `.env.example`; PostgreSQL roles `supportx_app`
  (no BYPASSRLS) and `supportx_migrator`.
- **Acceptance:** `make dev-up` reaches all-healthy on the dev Mac; `make dev-check` connects to each
  service; ports and credentials documented in `docs/dev-setup.md`.
- **Depends on:** WP-001

### [x] WP-003 — CI pipeline and quality gates (done 2026-10-22)
- **Goal:** Every push runs the §16.2 gates that are meaningful at this stage.
- **Scope:** CI workflow for backend (ruff, mypy, import-linter, pytest) and frontend (tsc, ESLint,
  Prettier check, Vitest); secret scanning; Trivy filesystem scan; caching for uv and pnpm;
  conventional-commit check on PR titles.
- **Acceptance:** Pipeline green on main; a deliberately failing lint/type/test is shown to fail
  the build (on a throwaway branch).
- **Depends on:** WP-001; CI platform: GitHub Actions on a private GitHub repo (D-015)

### [x] WP-004 — Backend application core (done 2026-10-23)
- **Goal:** Production-shaped FastAPI app with cross-cutting concerns, no business modules yet.
- **Scope:** `app/main.py` app factory; `core/config` (env-driven; pydantic-settings pending approval); structured
  JSON logging with trace ID and tenant ID; RFC 9457 error model with machine codes; liveness and
  readiness endpoints; OpenTelemetry instrumentation hooks; `/api/v1` router; OpenAPI 3.1 export
  script.
- **Acceptance:** App starts against the dev stack; health endpoints tested; an unhandled exception
  returns a problem-details body with no stack trace; OpenAPI JSON exported to a file in CI.
- **Depends on:** WP-001

### [x] WP-005 — Data layer, RLS and tenancy bootstrap (done 2026-10-23)
- **Goal:** Non-negotiable rule (a) proven in code and tests.
- **Scope:** Async SQLAlchemy engine/session; Alembic setup; base model mixin (UUIDv7 PK,
  `tenant_id`, timestamps, audit-by columns, `version`, `deleted_at`); RLS policy helper used by
  migrations; separate migration-owner and app roles (app role without BYPASSRLS); tenant context
  (`SET LOCAL app.tenant_id`) per transaction; `organization` module with `tenants` and `sites`;
  per-tenant display-ID sequence table; Testcontainers fixtures.
- **Acceptance:** Tests prove tenant A cannot select/insert/update/delete tenant B rows, and that a
  query without tenant context returns zero rows; migrations upgrade and downgrade cleanly on a
  fresh Testcontainers database.
- **Depends on:** WP-002, WP-004

### [x] WP-006 — Identity and authentication (done 2026-10-23)
- **Goal:** Users log in via Keycloak; API knows who and which tenant.
- **Scope:** Keycloak dev realm import (one shared realm, tenants as Keycloak Organizations —
  D-010; dedicated-realm path stubbed); BFF login flow in `app/modules/identity_access/bff` (D-009;
  OIDC Code + PKCE, HttpOnly session cookie, tokens server-side in Valkey); `identity_access` module (users,
  groups, roles minimal); permission policy layer skeleton (module/action check) used by services;
  API-key auth stub for integrations.
- **Acceptance:** Integration test logs a user in against Keycloak (Testcontainers or dev stack),
  calls a protected endpoint, and is rejected without a session; tokens never appear in browser-
  readable responses; tenant resolved from the session drives RLS.
- **Depends on:** WP-005

### [x] WP-007 — Transactional outbox and event bus (done 2026-10-23)
- **Goal:** Non-negotiable rule (b) proven end to end.
- **Scope:** `shared/events` envelope (event ID, type, tenant, aggregate, version, occurred_at,
  payload); outbox table + writer used inside service transactions; relay worker publishing to NATS
  JetStream with per-tenant subjects; idempotent consumer base class recording processed IDs;
  stream/consumer provisioning.
- **Acceptance:** Tests show an event is published for a committed change, none for a rolled-back
  change, and redelivery is processed once; relay survives restart without loss.
- **Depends on:** WP-005

### [x] WP-008 — API conventions (done 2026-10-23)
- **Goal:** Shared building blocks every module will use.
- **Scope:** Optimistic concurrency (version + ETag/If-Match, 409 with changed fields);
  Idempotency-Key handling on POST (PostgreSQL-backed, ADR-020; planned as Valkey-backed);
  cursor pagination; filter DSL v0 (field, op, value, AND/OR groups) compiled to SQLAlchemy;
  OpenAPI diff check script. Also: sorting, rate limiting (Valkey), deprecation headers.
- **Acceptance:** Unit and integration tests for each block; a stale-version update returns 409; a
  repeated POST with the same key creates one record.
- **Depends on:** WP-004, WP-005

### [x] WP-009 — Entitlement interface (done 2026-10-23)
- **Goal:** Non-negotiable rule (f) has a single, real seam.
- **Scope:** `licensing` module exposing `has_feature`, `check_limit`, `remaining`; provider
  protocol with a SaaS-plan provider stub and a dev provider (config-driven); FastAPI dependency
  for feature gates; problem-details error code for "not entitled"; import-linter contract that
  only `licensing` touches providers.
- **Acceptance:** Tests show gating works identically with both providers; a CI grep/lint fails on
  deployment-mode checks in module code.
- **Depends on:** WP-004

### [x] WP-010 — Frontend foundation and design system (done 2026-10-23)
- **Goal:** Shared frontend packages that enforce rule (d) from day one.
- **Scope:** `packages/ui` (AntD 5 theme tokens, light/dark/high-contrast, RTL switch, app shell);
  `packages/labels` migrated to i18next + react-i18next (D-013; dictionary, `humanize()` with
  missing-label warning, plurals, interpolation, en/ar/ur resources);
  custom ESLint no-raw-enum rule; `packages/api-client` generated from the WP-004 OpenAPI export
  with TanStack Query hooks; console and portal apps boot with login redirect to the BFF.
- **Acceptance:** Both apps build and render in en and ar (RTL); ESLint rule test cases pass;
  regenerating the API client after a backend schema change breaks `tsc` where expected.
- **Depends on:** WP-001, WP-004

### [x] WP-011 — Realtime pipeline end to end (done 2026-10-23)
- **Goal:** Non-negotiable rule (c) proven: commit → screen in under 1 s.
- **Scope:** Connection and subscription token endpoints with permission checks (§8.2); fan-out
  consumer NATS → Centrifugo using §8.1 channel names and minimal payloads; `packages/realtime`
  (Centrifugo client, channel hooks, TanStack Query cache patching, reconnect recovery, fallback
  indicator).
- **Acceptance:** Automated test: a change committed via the API reaches a subscribed browser
  client and patches the cache; an unauthorised subscription is refused; reconnect replays missed
  messages.
- **Depends on:** WP-006, WP-007, WP-010

### [x] WP-012 — Walking skeleton: one demo entity through every rule (done 2026-10-23)
- **Goal:** A reference implementation future modules copy.
- **Scope:** A minimal throwaway-safe entity (e.g. `announcements` in a sandbox module) with the full
  four-layer shape: RLS table, CRUD API with version/ETag and idempotency, outbox events, entitlement
  gate, labels for its statuses, live list and record view in the console, Playwright e2e.
- **Acceptance:** Playwright test with two browser contexts: an edit in one appears live in the
  other without refresh; stale edit shows a 409 conflict message; tenant B never sees tenant A's
  records; no raw codes on screen.
- **Depends on:** WP-006, WP-007, WP-008, WP-009, WP-011, WP-016 (D-025)
- **Built (D-032..D-034, ADR-024):** module `announcements` (not a sandbox: a real, low-risk
  feature), template checklist in `docs/architecture/module-template.md`.

### [~] WP-013 — Licence core prototype (Rust) (S1 + S2a built 2026-12-08; S2b next, migration 0238)
- **Goal:** De-risk ADR-009 early.
- **Scope:** `licence-core/` Rust crate: Ed25519 signature verify of the §13.3 licence JSON,
  fingerprint v1 (Linux sources in §13.4, 3-of-5 match), clock-rollback check; PyO3 bindings; an
  on-prem provider for the WP-009 entitlement interface; dev-only signing tool with a test key.
- **Acceptance:** Rust and Python tests: valid licence accepted, any edited field rejected,
  fingerprint tolerance works (2 changed components pass, 3 fail); no production key in the repo.
- **Depends on:** WP-009 (Rust/PyO3 approved by D-004; Rust toolchain must be installed)
- **Checklist (product owner, 2026-11-04):** re-enable the pre-upgrade licence check. WP-014b's
  pre-upgrade Job reports "no licence file: check skipped" until the licence core exists (plan
  decision 4); WP-013 must turn that check on, and isn't done until it does.
- [x] **S1 (private repo `supportx-licence-core`, v0.1.0, 2026-12-08; lane C approved PR #1):**
  Ed25519 verify over canonical JSON (byte-identical to `signed_payload`), `prod-2026` compiled
  in, dev-test only in `dev-keys` builds with a run-time key; fingerprint v1 (2 changed pass, 3
  fail); signed last-seen clock check with `activated` (`clock_missing`); active, grace or
  read-only; `supportx_licence` wheel + `.pyi`; `sign-dev`; `licence-sign` (Haider's machine
  only). No private key of any kind committed (coordinator, 2026-12-08).
- [~] **S2a (this repo, ADR-057, D-212):** `licensing/infra/onprem.py` verifier; a refused
  licence is read-only, never a refusal to start (banner, per-tenant system log at each start,
  `/ready` warning, reason code only); dev core behind `licence_allow_dev_core` (dev/test only);
  fake of the stub for public CI; `deploy/licence-core.lock` (v0.1.0 SHA-256s); the
  `licence core` CI job (merge queue and main, `licence-build` environment; not required until it
  has passed once); **the pre-upgrade licence check built** (Helm pre-upgrade hook,
  `app.modules.licensing.upgrade_check`, docs/deployment.md "Upgrading: the licence check").
- [~] **S2b, item 76 = (i) (D-213); POC on today's images (D-214); slices in
  `~/Extravis/plans/wp-013-s2b-slices.md` (lane B, 2026-12-09; lane C blocks):**
  - [x] core v0.2.0 (private repo PR #2, lane C approved): fingerprint `k8s-v1` (`cluster_uid`,
    `min_match` 1 only there; a read and different UID is read-only at once as `cluster_changed`,
    an unread one is `cluster_unverified` with grace), `cluster_fingerprint` binding, and
    `tools/licence-draft` (activation request → unsigned draft; `--grace-days 0` for a POC).
  - [x] S2b-1, the installation record (migration 0238, #870 merged 12-10): the definer-only platform table
    `licence_installation`, two definers (app role EXECUTE only, no tenant input), repository,
    DB tests; ADR-057 "Platform table"; D-213 and D-214.
  - [x] S2b-2 (#882 merged 12-11): the cluster UID reader (`infra/cluster.py`, the service account's token read per
    request), the keystore (`infra/keystore.py`: the key Secret read and the seal Secret patched
    by API, by name, option A), the activation request (licence-draft's format) and `init` (a
    re-run resumes safely), the activation CLI `workers.licence_activation init|rebind|request`
    (JSON on stdout, codes never tracebacks). With it, S2b-3's pure rules: the binding decision
    (keystore missing / unverified, `key_mismatch`, transitions only), anti-rollback order
    (`supersedes` on the same day; the seal keeps the stamp). Chart RBAC and Secrets: S2b-4.
  - [~] S2b-3 (migration 0242, `licence_state`; lane C's conditions 12-11): the licence worker's
    15-minute check (one runner, anti-rollback against the seal, transitions from the stored
    decision, the database then the seal, per-tenant events), the API's stored-decision rule
    (30 s; a deleted row or a stopped worker never reads as active), `binding_reasons`
    (`licence_binding`), the CLI `import`. Next: the D-217 upload route (its own PR, no
    migration) and the lock bump to core v0.2.0 with S2b-4.
  - [ ] S2b-4: chart RBAC and Secrets, docs.
- Earlier scope note (plan r2): installation row and keystore file
  (permissions, backup and restore, loss → re-bind, never lock-out); fingerprint and clock at
  start and every 15 minutes (`activated` from the audit chain's licence-import entry);
  `licensing.entitlement.changed` on a change; `product_uuid` is root-only in a pod (an
  unreadable component never matches; 3 of the other 4 then needed).

### [x] WP-014 — Deployment part 1: images, Helm chart (dev, single-node), k3d, CI (done 2026-10-24)
- **Goal:** The same build runs on Kubernetes from day one (§14.3). Plan approved 2026-10-24 with
  decisions D1-D13 (D-038); split into 014 / 014b / 014c / 014d.
- **Scope:** Container images for API and workers (the BFF ships inside the API, D-009) and the web
  apps; one Helm chart with `values-dev` and `values-single-node`; local k3d cluster (k3s
  v1.36.5); readiness/liveness wired; in-cluster PostgreSQL (CloudNativePG), NATS, Valkey,
  Centrifugo, Keycloak; migrations on deploy; metrics endpoints; CI chart lint on every PR, k3d
  install + smoke test on deployment changes, Playwright on k3d nightly.
- **Acceptance:** `make cluster-up && make deploy-dev` installs the chart and the walking-skeleton
  e2e test passes against the cluster. **Met**: all 24 Playwright journeys pass on k3d.
- **Depends on:** WP-002, WP-004, WP-012
- **Note (D-017):** Temporal is deployed without `auto-setup`; the `admin-tools` schema Job comes
  with the first workflow module (D-038 item 11).

### [~] WP-014b — Deployment part 2: HA, backups, monitoring (D-038; HA, backups, PITR and the restore drill built; monitoring left)
- **Goal:** Standard HA profile and recoverable data.
- **Scope:** `values-ha.yaml` (3 nodes; CNPG 3 instances; NATS cluster with stream replicas 3;
  Valkey with Sentinel and app support; Centrifugo on the Valkey engine; Keycloak 2 with Infinispan;
  PDBs, HPA, anti-affinity); CloudNativePG built-in backups (Barman Cloud to S3-compatible
  storage, PITR) and a restore runbook incl. the NATS stream reset; SeaweedFS for on-prem object
  storage with rclone backups; pre-upgrade check Job (licence maintenance date, disk, fresh
  backup); upgrade test in CI; the permissive monitoring bundle (VictoriaMetrics, VictoriaLogs,
  Jaeger, Perses) with dashboards and alert rules; an optimized Keycloak image; egress
  NetworkPolicies; a way to block `/auth/admin` in Ingress mode.
- **Acceptance:** HA install survives the loss of any one node with the e2e suite passing; a
  restore drill (backup → new cluster → smoke test) passes in CI; alerts fire in a fault test.
- **Depends on:** WP-014
- [x] **Follow-up, lane B (the coordinator, 2026-11-11; after D-157 is in the queue):** a Valkey
  master that dies within about 10 s of a fresh start, before its sentinels have seen its
  replicas (Sentinel reads a master's INFO every 10 s), does not fail over until it returns: every
  attempt aborts with `-failover-abort-no-good-slave`. No data is lost, since #284's guard still
  refuses to start empty, but the set is unavailable meanwhile. #388 only made the tests wait for
  the sentinels. Fix: a Valkey pod reports ready only once the sentinels list its replicas (the
  readiness option), with a test that fails over a master stopped right after a fresh start.
  In Haider's summary as an FYI. **Done (2026-11-11, branch `feat/valkey-ready-sentinels`):** the
  valkey container's readiness probe is the chart's `ready.sh` (`templates/valkey-ha.yaml`): until
  a pod's first readiness in its role, its own sentinel must list it (replica, once synced) or
  every replica connected to it (master); afterwards only the server counts. Tests in
  `backend/tests/ha/test_valkey_failover.py`; the remaining unplanned-crash gap is in
  [deployment.md](deployment.md) (Profiles, "Valkey failover and readiness").
  **HA cluster DNS fix (2026-11-12, lane B, branch `fix/ha-cluster-dns-valkey`):** Cluster run
  43082299609 stopped the node with k3s's only CoreDNS copy; for about six minutes nothing
  resolved, the sentinels kept entering TILT and every later failover aborted
  (`-failover-abort-no-good-slave`). Now cluster DNS runs two copies on different nodes
  (`deploy/k3s/cluster-dns-ha.sh`, run by `make cluster-up-ha` and documented for on-prem and
  customer-managed clusters), `deploy/k3s/ha-preflight.sh` warns about a single copy, Valkey's
  pods use short lookups of fully qualified names (`dnsConfig`), node-loss.sh waits for Sentinel
  to settle first, and a new test stops the node with the Valkey master after a failover
  (`make cluster-ha-valkey-node-loss`). Proven only by the next Cluster dispatch.
  Round 2 (proving run 43148329223, node-loss red: the stopped node held the PG primary, the
  Valkey master and a CoreDNS copy; SDOWN 77 s after the stop, every failover aborted): Sentinel
  down-after 10 s (a 100 s replica allowance) and failover-timeout 30 s (an aborted failover
  retries after 60 s); node-monitor grace period 20 s in `deploy/k3s/config-ha.yaml` and the k3d
  HA cluster; a forced worst-case test, master plus CoreDNS on the stopped node
  (`make cluster-ha-valkey-node-loss-dns`).
  - [x] NodeLocal DNSCache (D-163, 2026-11-13) removes the dead-endpoint window, without a
    shorter grace period: `deploy/k3s/node-local-dns.sh`, required by the preflight; the
    node-loss budgets are back to 60 s and a sentinel TILT fails the test.
  Round 3 (2026-11-12, the coordinator's sweep of single copies in the HA profile; the proving
  run lost k3s's only Traefik copy with the stopped node and no request was answered for 90 s):
  Traefik two copies with required anti-affinity (`deploy/k3s/traefik-ha.yaml`, a
  HelmChartConfig; the k3d HA cluster uses the same file, `deploy/k3s/traefik-ha.sh` checks);
  NATS and the CloudNativePG cluster with required anti-affinity; workflow timers 2; ClamAV 2
  with staggered signature pulls; fast eviction (30 s) for the single-copy fan-out and index
  workers; the preflight checks all of it (`make cluster-ha-preflight` after the install, CI
  too) and node-loss.sh proves live updates resume after the fan-out moves. What runs how many
  copies: [deployment.md](deployment.md) (Profiles).
  - [x] **Bundled HA SeaweedFS (D-166, ADR-038 Addendum A):** in `values-ha.yaml` SeaweedFS's
    own replication: 3 masters (raft), 3 volume servers with replication 001 (two copies on two
    nodes), 2 filers with the S3 gateway behind the unchanged Service; the filers' metadata in
    its own database and role in the release's CloudNativePG cluster (same backups, checked by
    the restore drill). The preflight checks the spread and the replication; the HA job's
    object-storage node-loss test (`make cluster-ha-objects-node-loss`) stops the node with the
    raft leader and a volume server. External S3 stays supported. Moving a single-copy install
    is a documented rclone copy ([deployment.md](deployment.md), Profiles). Still open: the
    file-store backup (audit gap #1). Done (lane B, 2026-12-07, branch
    `fix/seaweedfs-no-usage-stats`): the single-node `weed server` no longer sends SeaweedFS's
    anonymous usage statistics (`-master.telemetry=false`, as the HA masters); chart-lint checks
    both profiles and that no profile names a telemetry URL.
- [ ] **R1: PG primary node-loss failover (lane B, 2026-12-06, branch `fix/pg-failover-ha`).**
  The HA smoke step "Losing the node with PostgreSQL's primary keeps a signed-in session
  writing" failed in nightlies **45407944540** (11-24) and **47020531675** (12-03). Causes: the
  Valkey master sat on the stopped node in every red run (node-loss.sh never placed it); the
  node was stopped while the previous step's returned node was still starting copies; the API
  (its start-up key check) and Keycloak (JDBC at boot) exited when the database was briefly
  unreachable (`-rw` has no endpoint for about 24 s); PgBouncer kept a failed login for 15 s
  (`server_login_retry`) and its pooled connections to the dead primary stalled 10.1 s, past
  the test's 10 s request limit; the Barman Cloud plugin's leader hand-over held the operator's
  reconcile about 9 s. Fixes:
  - [x] the API's start-up waits for the database (`wait_for_database`, capped back-off, at most
    `db_startup_wait_seconds` = 300; RemovedKeysInUse and other errors still end the start);
    API startupProbe 400 s;
  - [x] Keycloak: init container `wait-for-database` (`tooling/wait_for_db.py`, backend image, no
    new image) and a 6-minute startupProbe;
  - [x] Pooler: `server_login_retry 2`, `tcp_keepalive 1`, `tcp_keepidle 5`, `tcp_keepintvl 2`,
    `tcp_keepcnt 3` (values `postgresql.cnpg.pooler.*`; all in CloudNativePG 1.30's allowed list);
  - [x] the plugin preferably off database primaries' nodes (`prereqs.sh`); its lease can't be
    shortened (no chart value, no flag). Residual: 0 s, or about 10 s (up to ~20 s) when its
    leader shares the lost node ([deployment.md](deployment.md), Profiles);
  - [x] tests: node-loss.sh waits for the whole release to settle and moves the Valkey master off
    the node first; failover writes get a 20 s request limit (the trace keeps each duration);
    new `make cluster-ha-combined-node-loss` stops one node with both the primary and the Valkey
    master on purpose and prints the measured time-to-write (budget 150 s for now);
  - [x] proof: three green HA dispatches in a row on this branch (47651465354, 47660213949,
    47664329233; the last two HA-only through the new `only: ha-smoke` dispatch input). Combined
    node loss wrote again after 86 s, 50 s and 57 s (PostgreSQL promoted after 36–44 s, Valkey
    after 12–13 s); the combined budget is tightened from 150 s to 120 s. The HA job takes about
    5.5 minutes longer than before (33 against 28).
  - **Question for the product owner (post-R1, backup architecture):** WAL archiving without the
    Barman Cloud plugin (for example CloudNativePG's volume snapshots plus an archiver outside the
    operator's reconcile path), so a plugin outage can never hold a failover.
- **HA nightly watch list (lane B, 2026-12-06): reds seen once, not yet explained or fixed.**
  - The SeaweedFS-leader step (`make cluster-ha-objects-node-loss`), 12-01, run 46748271041.
  - The HA install (`make deploy-ha`), 11-19.
  - [x] **The fan-out ending mid-window on a lost node (R1, fixed 12-06, branch
    `fix/fanout-window-fetch-errors`).** Run 47674321457: losing a node moved the
    `realtime__fanout` consumer's leader while the fan-out (on another node) was filling a window;
    that fetch (runner.py `collect`) caught only timeouts, so `ServiceUnavailableError` ended the
    worker, which then took longer than the HA smoke's 90 s to acknowledge again. Now the window
    fetch treats NATS errors as the first fetch does: what was gathered is sent and acked once,
    the bus is marked down, and the next long poll backs off (`tests/test_fanout_window_fetch.py`).
  - [ ] **A moved fan-out copy starting slowly (R1, open).** Run 47591517864 attempt 1: the
    fan-out was on the lost node; its new copy elsewhere logged the bus unavailable
    (TimeoutError) 19 s after starting, its `/healthz` timed out once, and it was not ready
    within the step's wait while JetStream re-elected its leaders (all three on one server).
    Run 47674321457 also shows a `/healthz` timeout at start. Not #588's
    first-connect hang (on main since 11-23); under investigation.
- [x] **REQ-SEC-039 AC1 and AC3 (2026-12-06, lane B, branch `feat/sec-039-tls`).**
  **AC1, TLS 1.1 refused:** every shipped Traefik HelmChartConfig sets the `default` TLSOption
  (`minVersion: VersionTLS12`, ECDHE with AES-GCM/ChaCha20 for TLS 1.2), the only option
  Traefik's Gateway provider applies to the HTTPS listener; `deploy/k3d/tls-check.sh`
  (`make cluster-tls-check`) in the Cluster `smoke` and `ha-smoke` jobs; chart-lint and
  `tests/test_traefik_tls_options.py` guard the files; [deployment.md](deployment.md) "TLS
  versions and ciphers" states the install requirement for customer-managed gateways.
  **AC3, encryption at rest check:** `deploy/scripts/encryption-check.sh` (`make
  encryption-check`; logic in `encryption-check.py`, tested by `tests/test_encryption_check.py`)
  reports volumes (LUKS under k3s local-path via `lsblk -s`; StorageClass parameters elsewhere;
  attestation in `security.encryptionAtRest.attestedStorageClasses`), external S3 and the backup
  bucket (`GetBucketEncryption` from a short-lived Job), the backups' SSE request, and a note
  for per-tenant file encryption (ADR-028). Report mode never refuses; `--strict` fails on NOT
  encrypted. `postgresql.cnpg.backup.encryption` defaults to `auto` (AES256 on outside targets;
  [deployment.md](deployment.md) "Upgrade notes"). The LUKS step is in deployment.md and the
  staging runbook. AC2 (HSTS) was already covered (audit row 15, nginx; HTTP redirected to
  HTTPS). **Still open:** the installer preflight that runs the check (WP-014c, no installer
  yet); the TLS handshake and the Job are proven on a cluster only by a later Cluster run.
- [ ] The monitoring bundle (VictoriaMetrics, VictoriaLogs, Jaeger, Perses on-prem; D-038).
  **Plan (lane B, 2026-12-06):** a separate chart, `deploy/helm/supportx-monitoring`, in its own
  namespace; never installed on SaaS (SaaS keeps its own Grafana stack, D-038).
  - [ ] **R1 = PR 1, metrics and alerts:** VictoriaMetrics, vmalert, Alertmanager (if A1 is
    approved), the alert rules, and the nightly k3d fault test proving the alerts fire.
    - [~] **PR 1's backend gauges** (branch `feat/wp-014b-gauges`; no dependency, no migration):
      `supportx_ready_degraded{dependency}` (set where /ready's report is built, ADR-051:
      `keycloak` and the informational worker checks), `supportx_bff_backchannel_breaker_open`
      (the BFF's breaker to Keycloak, on open and close), and, in the consumer worker,
      `supportx_sign_in_addresses_failing_tenants` (the D-190 job is never scraped; read through
      identity_access's public `sign_in_address_job_health`, a count only, at most every 60 s).
      Failed Job runs of the address job come from Kubernetes' own Job status
      (kube-state-metrics, A5) in the chart PR. Consumers also bind the event's `correlation_id`
      as `request_id` (with `event_id`, `tenant_id`) in the log context while handling it.
  - **Post-R1:** PR 2 logs (Fluent Bit + VictoriaLogs); PR 3 Perses dashboards; PR 4 traces
    (OpenTelemetry Collector + Jaeger; needs the Python OTLP exporter approved).
  - **Open product-owner questions:** for R1, A1 (Alertmanager), A3 (VictoriaMetrics components:
    vmalert, vmagent, vmalert-tool), A4 (otelcol-k8s), A5 (kube-state-metrics), A6
    (node-exporter); post-R1, A2, A8 and A9.
  - [x] **Done (#763, 2026-12-06), was a follow-up before any alert relies on them:** nothing called
    `opentelemetry.metrics.set_meter_provider`, so every counter made through the global meter
    (`metrics.get_meter(...)`) is a silent no-op and never reaches `/metrics`:
    `supportx.read_only.skipped_runs` (`app/shared/tenants.py`), the files scanner-problem
    counter and `supportx_files_blocked` (`system/service/files.py`),
    `supportx_audit_platform_verification_failures` (`audit/service/platform_chain.py`), the
    audit retention archive failures (`audit/service/retention.py`), the integrations secret
    fallbacks (`integrations/service/secrets.py`), the sign-in import counters
    (`identity_access/service/sign_in_import.py`), the monitoring problems metrics
    (`monitoring_integrations/service/problems.py`), and the counters in
    `audit/service/integrity.py`, `system/infra/probes.py` and `app/shared/fields/cipher.py`.
    Fix in its own PR: set the provider in the API lifespan and in
    `workers/runtime.meter()`.
  - [~] **PR 1 (Release 1), lane B, branch `feat/wp-014b-monitoring-chart`:** a separate chart
    `deploy/helm/supportx-monitoring` in its own namespace (SaaS doesn't install it):
    VictoriaMetrics single-node (open-source v1.157.0, tag and digest) scraping the SupportX pods
    (9464), Keycloak (9000), CloudNativePG (9187, operator 8080), NATS (7777) and Valkey (9121)
    through namespaced Roles only; NetworkPolicies (ingress from its own namespace, egress
    allow-list); 18 alert rules in five groups as data, **not evaluated yet**, each with its
    section in [runbooks/alerts.md](runbooks/alerts.md); `make chart-lint` lints, validates and
    golden-checks it per profile, with its own size budget, an air-gap check and the rule check
    (`deploy/scripts/check-alert-rules.py`). Waiting for the product owner: Alertmanager (A1),
    vmalert/vmagent/vmalert-tool (A3), kube-state-metrics and node-exporter (A5/A6). Then the
    k3d fault test; logs, dashboards and traces after Release 1. Open: AuditVerificationFailure
    and ClamavSignaturesStale wait for their metrics to be exported (the global OpenTelemetry
    meter has no provider); Centrifugo and Temporal scraping need app-chart ingress
    rules. Log: progress-log/2026-12-06-wp-014b-monitoring-chart-lane-b.md.
  - [~] **HA Valkey exports metrics (same PR #764):** each `valkeyHa` pod runs redis_exporter
    1.79.0 (`images.redisExporter`, tag and digest) as a `metrics` sidecar on 9121, its password
    from the Secret, TLS to its own server. There is no readiness probe, so `ready.sh` still
    decides the pod's readiness (`valkeyHa.exporter`). ValkeyDown now also fires when no Valkey
    reports at all. `make chart-lint` also refuses a secret-like env name with a literal value in
    any profile's pods (`deploy/scripts/check-secret-env.py`; lane A's review of #764).
- [ ] **R1 install rehearsal: the existing backup and restore exercised (Haider's item 51,
  2026-12-07).** The backup architecture is post-R1, but today's database backup and restore run
  once on the staging laptop before Release 1 is signed off: staging runbook step 9.5 (a marker
  incident, restored to a target time into a **new** cluster and checked there, the marker and
  the row counts; the live cluster untouched). Record the outcome here. Known gaps: uploaded
  files have no backup yet (audit gap #1); switching a release over to a restored cluster and
  the event-stream reset are manual and not rehearsed for the sign-off (WP-014b session 2;
  whether R1 needs them is with Haider through the coordinator, lane A's #796 review).
- [x] The pre-upgrade licence check in the installer (WP-013 S2a, 2026-12-08: a Helm pre-upgrade hook).

### [ ] WP-014c — Deployment part 3: release pipeline and air-gapped install (planned, D-038)
- [~] **Release blocker (coordinator, 2026-12-08; from WP-013 S2a's licensing-input sweep, ADR-057):**
  the on-prem bundle build sets a build-fixed `LICENCE_FILE_REQUIRED` in `app/build_info.py`
  (unset for SaaS images), so `build_provider` uses the licence file whatever
  `SUPPORTX_ENTITLEMENT_PROVIDER` says; an operator can no longer switch to `subscription` and
  write their own plan rows. **Built 2026-12-09 (lane B):** the constant and the Dockerfile's
  `LICENCE_FILE_REQUIRED=1` build argument (both images); an on-prem build is never a dev build
  (lane C); no licence file → read-only (D-212); tests (no plan-row read, no file, dev profile
  ignored); `tooling/build_info_check.py onprem|saas`. **Left for WP-014c's pipeline:** pass
  `--build-arg LICENCE_FILE_REQUIRED=1` and `RELEASE_DATE` for the bundle and run
  `python -m tooling.build_info_check onprem` (or `saas`) inside each image before signing.
- [x] **Release 1, air-gap blocker (lane B, found 2026-12-06 while building WP-014b's monitoring
  chart; fixed 2026-12-07, branch `fix/airgap-subchart-images`: the mirror in `images.registry`,
  `global.imageRegistry` and `global.image.registry` alike, refused when they differ; the five
  images pinned by digest, `images.valkey` too; `make chart-lint` renders single-node and HA with
  a mirror and fails on any image not from it; [deployment.md](deployment.md), "Images from a
  private mirror"):** the app chart's subchart images ignore `images.registry`. Rendered with
  `values-single-node.yaml --set images.registry=zot.local`, these still point at the internet,
  so an air-gapped install pulls from it and fails on day one:
  - `docker.io/valkey/valkey:9.1.2`: the Valkey server and its init container
    (`valkey.image.registry` / `.repository`; also the subchart's `helm test` pod);
  - `ghcr.io/oliver006/redis_exporter:v1.79.0`: the Valkey exporter
    (`valkey.metrics.exporter.image.registry` / `.repository`);
  - `nats:2.15.1-alpine` (no registry, so Docker Hub): the NATS server (`nats.container.image.*`);
  - `natsio/nats-server-config-reloader:0.24.0` (no registry): `nats.reloader.image.*`;
  - `natsio/prometheus-nats-exporter:0.20.2` (no registry): `nats.promExporter.image.*`.
  The subcharts each have their own global (`valkey.global.imageRegistry`,
  `nats.global.image.registry`) that `images.registry` doesn't set, and none of these is pinned by
  digest. Fix: feed `images.registry` into those globals, or set each path, and add digests. Add a
  chart-lint air-gap check like the monitoring chart's: no `docker.io`, `quay.io`, `ghcr.io` or
  registry-less image with the mirror set. The HA profile's own Valkey (`images.valkey`,
  `images.redisExporter`) already honours the override.
- [x] **S1, the bundle layout and `supportx-install verify` (lane B, 2026-12-08; branch
  `feat/wp-014c-bundle-verify`; no migration, no app code; plan
  `~/Extravis/plans/wp-014c-s1-plan.md`, lane C approved with 8 conditions, all taken):**
  format 1 (`manifest.json` with each file's path, sha256 and size; `manifest.sigstore.json`,
  cosign's key-based signature, no tlog); `deploy/installer/supportx_install.py` (standard library
  only) refuses a missing or wrong signature, a malformed manifest or unsafe path, a missing,
  resized or changed file, any unlisted file, and symlinks/devices anywhere (the root too); reads
  only; `--key` repeatable for rotation, no default; `--json` names the cosign binary (path,
  version, sha256). 24 tests with throwaway keys, offline (dead proxy, empty HOME), plus two
  mutation checks; `make installer-test` (ruff, mypy --strict, pytest) runs in CI's required
  `backend checks` with cosign v3.1.4 (cosign-installer pinned by SHA), where a missing cosign
  fails. Docs: [deployment.md](deployment.md), "Offline bundle: verify it first". AI-005 AC2's
  refusal half can cite these tests (lane C). **Next slices:** building and signing release
  bundles (`make bundle`, the real key from GitHub secrets, D-038 (7)), SBOM, `init/up/upgrade`
  with hashing while copying, the pre-flight disk check, the egress-blocked install test, the
  KMS move. **Waiting on Haider:** the cosign release key (and the licence token, WP-013).
- [~] **S2, the release pipeline (lane B, 2026-12-09; branch `feat/wp-014c-s2-release-pipeline`;
  no migration; plan `~/Extravis/plans/wp-014c-s2-release-pipeline-plan.md`, coordinator approved
  with 4 conditions, lane C with 3 blocking ones, all taken):** `.github/workflows/release.yml`
  (manual dispatch on main; `build` in `licence-build` per architecture on standard runners with
  the pinned wheel, `LICENCE_FILE_REQUIRED=1` and `RELEASE_DATE`, `build_info_check onprem` and a
  release-core check in each image, pushed `unsigned-*`; `manifest`; `sign` in `release`, the one
  approval: cosign key-based with no tlog, SBOM attestations, verify against the committed
  `deploy/release/cosign.pub`, tag `<version>`, one signed bundle per architecture checked with
  `supportx-install verify`); private packages only, checked before every push; no cache, no
  artifact, no release or tag; actions pinned by SHA. The Dockerfile's optional `licence` stage
  (`deploy/release/install_licence_core.py`: no wheel, nothing; a wheel not in the lock fails the
  build). Tests: `tests/test_release_workflow.py` (mutation-checked), the release scripts, the
  bundle builder; local builds proved all three cases with the real arm64 wheel. Runbook:
  [deployment.md](deployment.md), "Release pipeline". **The first run waits on Haider (item 79):**
  the four private packages, then one approved dispatch as the proof (digests, `cosign verify`,
  `supportx-install verify` on the pulled bundle), recorded here. The release blocker's
  "left for the pipeline" part is done by this slice.
- **Goal:** Signed, verifiable releases a customer can install with no internet.
- **Scope:** multi-arch builds on native runners (amd64, arm64); push to GHCR as **private**
  packages only; cosign signing (password-protected key in GitHub secrets, moved to a KMS before
  the first customer release) and SBOM attestations; digest pinning and mirroring of third-party
  images; offline bundle (images, charts, k3s, checksums, signature) and `supportx-install`
  (verify / init / up / upgrade / check / backup-secrets / support-bundle); install test with
  egress blocked. **Requires the Nuitka build (WP-013 / ADR-009) before any customer bundle.**
- **Local AI (REQ-AI-003, WP-037; D-139):** the installer **asks** the customer whether to install
  the local AI model, showing the recommended choice (yes). Only when they choose it does it switch
  on `ai.local.enabled` (the chart default stays off), and it records the decision. When
  installed, it ships the pinned weight files in the bundle and fills the model volumes
  (`<release>-llm-cpu-models`,
  `-llm-embed-models`, and `-llm-gpu-models` with a GPU node) at
  `/models/<revision>/<file>`. Air-gapped installs set `ai.mirror: ""`. The servers check every
  file against the chart's pinned sha256 before they start. The images are
  `images.llamaCpp` and `images.vllm`, mirrored like the other third-party images.
- **Acceptance:** a bundle built in CI installs on a VM with no network and passes the smoke test;
  a tampered image or bundle is refused.
- **Depends on:** WP-014b, WP-013; repo private (D-015) before any image is pushed

- [~] **S3, the air-gapped bundle (lane A, 2026-12-09; lane B reviews, rule 8).** On-prem POC:
  one server, fully offline, AI off.
  - S3a (local, branch `feat/wp-014c-s3a-airgap-lists`): `deploy/release/third-party.lock.json`
    pins k3s v1.36.5+k3s1 (binary, air-gap images, install.sh per architecture), the
    prerequisite charts (CloudNativePG 0.29.1, cert-manager v1.21.3, plugin-barman-cloud 0.8.1;
    the POC always has backups) and every third-party image by index digest.
    `deploy/release/third_party_images.py` checks the rendered chart against it (in chart-lint),
    the pulled prerequisite charts, and the k3s files. `values.yaml` pins the seven tag-only
    images by digest.
  - Next: S3b (release.yml staging) and S3c (egress-blocked install job, docs).
  - ClamAV signatures are not bundled: redistribution isn't clearly allowed (item 80). The
    installer imports CVDs the customer supplies, checked by ClamAV's own signature.
  - Log: progress-log/2026-12-09-wp-014c-s3a-airgap-lists-lane-a.md.

### [ ] WP-014d — Deployment part 4: SaaS cell (planned, D-038; with WP-017)
- **Goal:** One region cell (§14.1) from the same chart.
- **Scope:** `values-saas.yaml`; External Secrets Operator; cert-manager with DNS-01 wildcard
  certificates; managed PostgreSQL option; admission-time signature verification; per-tenant
  hostnames (WP-017).
- **Acceptance:** a cell installs from values only; two tenants on two hosts pass the e2e suite;
  the egress NetworkPolicy allow-list (`networkPolicies.egress`) is ON in `values-saas.yaml`, with
  the Kubernetes API addresses set, and the egress check passes on the cell (audit #3, the
  coordinator 2026-11-12; until then the app-level pins are the protection: IMAP hosts #446,
  fetch.py WP-057 S1, LDAP hosts lane B's security PR B).
- **Depends on:** WP-014c, WP-017

### [ ] WP-015 — Clickable prototype of console and portal
- **Goal:** Stage 0 product outcome: navigable prototype to validate journeys with stakeholders.
- **Scope:** Console shell (navigation, command palette, split list/record view, dashboard
  placeholder) and portal shell (AI-assistant landing, catalog, my requests) using mock data
  through the real `ui` and `labels` packages; en/ar.
- **Acceptance:** Product owner reviews screenshots of the journeys in both apps (D-008); all text
  via labels; no ManageEngine screens or wording reused.
- **Depends on:** WP-010. Built from the spec with Ant Design defaults (D-008); no designer input
  needed.

### [x] WP-016 — Authorization policy layer (added by D-025; done 2026-10-23)
- **Goal:** One authorisation policy layer (architecture.md §11.2) that every caller uses, so
  WP-012 and all later modules copy a real permission model instead of `user_type` checks.
- **Scope:** Roles and permissions model (module + action, e.g. `change.approve`); scopes
  (all / site / group / own); attribute rules (e.g. HR cases only for the HR group, assets by site
  and state); field-level visibility (hidden or masked fields per role); segregation-of-duties
  checks (requester of a change cannot approve it; conflicts flagged at role design time). One
  policy evaluation service used by the API, search, realtime fan-out (§8.2) and AI agents.
  Compiled permissions per user cached in Valkey and invalidated by events (role, group and
  membership changes via the outbox). Seed roles: tenant admin, technician, requester (mapped
  from the Keycloak realm roles). Replace the `user_type` checks in `identity_access` (WP-008
  users API) with policy calls. RLS stays the final tenant boundary beneath it.
- **Acceptance:** Tests for each level (module/action, scope, attribute, field masking, SoD) on a
  sample resource; the same decision from API, search filter, realtime subscription check and an
  AI-agent tool call; cache invalidated by a role-change event; tenant A roles never apply in
  tenant B; labels (en/ar) for every role, permission and scope code.
- **Depends on:** WP-006, WP-007, WP-008

## Stage 1: planned work packages

Planned ahead of Stage 1 (architecture.md §17); scoped and numbered when Stage 1 starts.

### [ ] WP-065 — DIBPL ITAM bid, part 1 (lanes B and A; D-227..D-233; demo ~8 Jan 2027, done 30 Jan)
Lane B's plan (coordinator-approved 2026-12-15): `~/Extravis/plans/laneb/wp-065-lane-b-plan.md`;
lane A's: `~/Extravis/plans/lanea/wp-065-lane-a-plan.md`. Every slice ships its own browser
tests (D-227). Lane A reviews lane B's PRs and lane B lane A's.

Lane B, demo slice first:
- [ ] B0 Decisions D-227..D-233 and the parity 07 changes (this docs PR).
- [ ] B1 Purchase orders, core (REQ-PUR-005..007; migration 0258): POs and lines with a kind
  (asset, consumable, software, service), statuses, `purchase_orders.view_costs` (D-164),
  screens, and the port lane A builds licences against (`purchase_order_lines`,
  `contract_refs`). Built 2026-12-15 (PR in review): `purchase_orders` + `purchase_order_lines`,
  PO-n numbers, sales tax per order (rate %, totals kept on the row), the rights view, create,
  edit, cancel, delete and view_costs (no built-in role; support Never), the Purchasing screens
  (list with views, the record as mock 09: items with "x of y" received, Order and Totals,
  line editing on a draft; money hidden without view_costs), the Playwright journey. Submit
  approves at once until B2 brings stages (recorded as a system step). Left for later slices:
  the approval card and approve/reject (B2), receiving (B3), the PO PDF, a catalogue product
  picker on lines (the API takes `product_id`), and a year in the number (mock "PO-2026-0142"
  vs PO-n; kept PO-n like every other record unless Haider asks).
- [ ] B2 PO approvals with limits (REQ-PUR-008) on ADR-060, approvals for other records (0259);
  if the port isn't on main by ~30 Dec, one stage first.
  - [ ] ADR-060 PR 1 (0259; lane B, 2026-12-15): the port (request, cancel, state_of), the one
    decide (`decide_row`) with the money policy complete (own side dropped at open and refused
    at decide, the actual decider and delegates included; a step of only the own side goes to
    the administrators, recorded `self_approval_blocked`; nothing approved automatically),
    the inbox (pending and decided), links, delegation, reroute, bulk skipping other kinds.
    Groups are expanded to people at request time, so someone joining a group later never gets
    a row (D-223's "joined while waiting" can't arise for these rows).
  - [ ] ADR-060 PR 2 (no migration; before 8 Jan; the coordinator's OK 2026-12-15): for other
    kinds, the approval mail and mail replies, reminders and expiry, the tie chair, and D-223's
    team-lead fallback in place of the administrators once #964 is on main. Until then a
    waiting approval is bounded by the inbox and its counts, the record's page, the
    requester's withdraw and leavers' rows going to the administrators.
- [ ] B3 Receiving (REQ-PUR-010, REQ-PUR-021; 0260): into assets, consumables and lane A's
  licences in one transaction; the receiving API and the phone-friendly page.
- [ ] B4 Contract screens and renewal reminders (REQ-CON-006..008; 0261). Built 2026-12-15 (PR
  in review):
  - the contract screens from WP-054 S1b: list, record, form, types, a vendor's page, and covered and covering items on asset and CI pages;
  - the form sends a cost only with contracts.view_costs;
  - reminders at 90/60/30/7 by default, editable per contract (D-230), to the owner and up to 10 named people who can read contracts, through the notification engine; each lead time is sent once per period, and longer ones reached in the same step are passed over (no flood); a renewed contract gets no more;
  - Renew (a new period linked to the old, covered items kept, a renewals tab);
  - auto-renewal at the end for a set number of months, recorded as automatic; switched off, the contract expires;
  - mock 11's "Renews in N days" tag and the reminder chips (✓ sent).
  Still to build in V1, built and QA-passed by 30 Jan 2027 (the coordinator, 12-15: not in the
  8 Jan demo slice, never "later"):
  - [ ] the renewal request from a template at its lead time (REQ-CON-006 AC2; a work-items port);
  - [ ] telling free e-mail addresses besides people (REQ-CON-006).
  Also: documents and line items come with B6; a top-level Contracts menu entry (kept under Assets).
- [ ] B5 Invoices and matching (REQ-PUR-011, 012; 0285). Built 2026-12-23 (PR waits for 0284):
  invoices on an order (number once per order, dates, amount in the order's currency, comments,
  files, a payment reminder 3 days before due, sent once); a received order moves to
  invoice_received; the three-way match flags over-invoiced lines, prices and amounts outside the
  tenant's tolerance (0 by default); a flagged invoice is accepted or disputed with a reason, never
  by who entered it (`purchase_orders.match_invoices`, interim: Haider, 24 Dec). Payments LATER.
- [ ] B6 Contract line items and entitlements with usage (REQ-CON-009, 018; 0286). Built 2026-12-24
  (PR on 0283, main's head after #1069; work_items' worklog port): lines (description, quantity,
  unit cost under contracts.view_costs, a period: the term, each year or each month), each
  optionally with an entitlement in hours or call-outs; use fed from linked incidents, never typed
  (a call-out is one linked incident; hours are its worklog minutes through work_items'
  `worklog_minutes`); the owner told at 80 % once per line and period. The incident-side contract
  link is DIBPL item 35, built with B9.
  Follow-ups (V1, by 30 Jan):
  - [ ] the usage bar live when a linked incident's worklog changes (today it refreshes on the
    contract's own events and on reload; lane A's #1073 review).
- [ ] B7 Cost centres with an owner person and asset reports (REQ-PUR-017, REQ-AST-063; 0264).
  Built 2026-12-15 (PR in review):
  - organization keeps cost centres (code, en/ar/ur names, financial owner, retired), kept by `cost_centres.manage` (admins and their roles; support Never);
  - assets and charged requests name one by ID beside the kept code (dual write); the asset form picks one; imports, bulk edits and older clients name it by code or name, and an unknown one is refused;
  - a request's charge resolves its answer to a cost centre once, at charge time;
  - 0264 folds existing texts (trimmed, case aside) into cost centres per tenant, idempotently; a text too long for a code is left unmapped with a NOTICE; the downgrade is guarded (refuses once admins entered any);
  - reports group assets by cost centre and by financial owner (money withheld without view_financials).
  Follow-ups (V1, by 30 Jan):
  - [ ] the purchase order's cost centre to an ID (after #968 merges);
  - [ ] a cost-centre picker question type for the catalogue's charge-back question (service_catalog, lane A; answers resolve by code meanwhile).
- [ ] B8 Vendor scorecards (REQ-PUR-022, D-229; placeholder migration 9008). Built 2026-12-29
  (draft, not queued before 9 Jan; work_items' `incident_counts_by_group` #1055, and assets'
  `assets_by_vendor` port with lane A's five conditions): a snapshot per vendor and period (last
  90 days, this year, last year), computed nightly after each tenant's midnight and on demand
  (`vendors.manage`, audited, once a minute); on-time delivery (receipt lines vs needed-by,
  orders without one left out), contract SLA and incidents on the vendor's assets and its
  contracts' items in force, spend (matched or accepted invoices in the base currency, the others
  counted apart: D-253), each toned (≥95 green, 90–95 amber, <90 red) or "No data"; spend only
  with `purchase_orders.view_costs` (D-164); Purchasing › Vendor scorecards and the vendor's
  Scorecard tab with a monthly trend; live.
  Follow-ups (V1, by 30 Jan):
  - [ ] after VMQA-84 S1 (lane C): group by category, the kind filter, the owner as reviewer;
  - [x] D-229's drill-down for on-time and spend: the order list takes `?vendor=` (a chip
    clears it), and those measures open it;
  - [ ] invoices (no list screen yet) and incidents (the incident list can't filter by a vendor's
    items, lane C's screen): measures open the vendor's page meanwhile; before or after 30 Jan
    is Haider's call (D-229), asked through the coordinator 12-29.
- [ ] B9 Disposal approval (REQ-AST-064; 0266).
- [ ] D-234 Purchase order number format as a tenant setting (0270; built 2026-12-16): prefix,
  the year (raised, in the tenant's time zone), padding, and "restart each year" (only with the
  year); one continuous counter by default, a counter per year when restarting; switching
  mid-year never repeats a number; existing numbers never change. Purchasing › Purchase order
  numbers (purchase_orders.configure). The showcase's PO-YYYY-NNNN comes with the seed PR.
- [ ] Item 44 Contract documents (DIBPL Annexure B item 44; 0284), built 2026-12-23 (draft PR):
  a contract holds its agreement and signed copies through the shared files service (scanned,
  previews and short-lived links once clean), on its Details tab. An agreement shows the price,
  so reading needs `contracts.view_costs` and attaching or removing also `contracts.edit`
  (coordinator 12-23, Haider to confirm with item 24's rule). A trashed contract's files are for
  `contracts.delete` holders. Live through the contract's channel.
- [ ] D-244 Approval links ask for sign-in (Haider 12-24/25; no migration). Built 2026-12-25
  (draft PR): every e-mailed approval link asks for sign-in; link-only only on a service request
  item an admin marks, refused unless it has no fulfilment step or workflow, costs nothing and
  each approver is one person, and checked again on the request's version and the live item
  when the link is used. Never a PO, a disposal or a change. A link lives 72 hours at most. The
  approval mails say which; D-132's switch is no longer read and its two settings switches are
  gone. Follow-up: a bundle or bundled item refuses the mark (lane C carries it in #981).
- [ ] D-245 Quick sign-in for QA tenants only (Haider 12-24/25). PR 1 built 2026-12-25 (0288):
  the QA list by tenant ID (dev only, the chart refuses it), a per-tenant switch off by default
  and refused outside the list, every switch and each start audited, no persona button unless all
  four gates hold, a "Demo session" tag, `make qa-tenants`. PR 2 (after lane A's SEED-HIST, before
  30 Jan): the personas' credentials sealed with the ADR-048 key ring, not env; CI seals them in
  one step and the visual matrix signs in through the quick sign-in.
- [ ] D-255 Demo sign-in page (Haider 12-27): `/demo-signin` (the quick sign-in, never linked),
  the bank's personas by role with a new Technician and Requester (made once, add-only), the
  admin kept on real two-step (the seed's authenticator removed), "Demo mode" in the header,
  demo sessions 2 h idle and 8 h in all; the dev-only, QA-list, switch and loopback guards
  unchanged. Built 2026-12-27 (draft PR); on main by 2 Jan.
- [ ] D-250 Trusted CA certificates (DIBPL bid items 47 and 61; 0291). Built 2026-12-25/26
  (draft PR): one installation-wide list of the organisation's own CAs (a platform table),
  checked (a CA, in date, strong key, no SHA-1, no private key, 20 at most), trusted by every
  outbound connection (the egress client, SMTP, IMAP, SIEM syslog-TLS) within a minute, never
  "skip checks"; installation admins on Admin › Integrations (recent sign-in, the 30-day
  warning), the operator's `supportx-install trust add --file` and `trust apply` (the sign-in
  server's trust store + restart: about a minute with no new sign-ins); audited on the platform
  chain and the admin's log; LDAPS to a directory signed by a private CA tested against a real
  Keycloak. After 30 Jan (allowed to slip): the removal dialog's connection list, the 7- and
  1-day notices, the per-certificate sign-in server status; per-company lists.

Lane A: the software catalogue, licences and entitlements against purchases (receiving licences
through `assets.receive_licences` inside lane B's receiving), and the generic endpoint import
(D-233).
- [ ] L1 Software catalogue (REQ-SAM-001..003; migration 0253): titles (name, version,
  manufacturer, category, type with fixed meanings, suite), manufacturers with merge, categories,
  built-in and own types, the views (all, suites, unidentified, prohibited), live; the
  `software_title_refs` port for lane B's PO lines. Built 2026-12-16 (draft PR); the suite
  members screen is not in this slice.
- [ ] L2 Licence types and records (REQ-SAM-009..011; 0254): PO and contract links through lane
  B's port, keys sealed, masked, revealed with a right and audited. Built 2026-12-16 (#993,
  lane B approved the backend): the 11 built-in types, licences with keys sealed (the audited
  reveal behind `software.reveal_keys` and a recent sign-in), the licences tab with its PO
  picker, and the cost centre through lane B's organisation port (D-231). Follow-ups: the licence
  types admin screen (built-in types cover the demo); the cost centre's default from the PO after
  lane B's 0271.
- [ ] L3 Receiving from a PO line (REQ-SAM-010 AC3; 0275): `assets.receive_licences` inside lane B's
  receiving; the PO, contract and vendor pages show their licences. The port is built (2026-12-17):
  one licence per receipt line, idempotent on the receipt, procurement passing every field (rule
  5e); `assets.licences_for_po` for the order page. The demo journey (PO received → licence) lands
  with lane B's B3 receiving.
- [ ] L3b Assets and stock received from a PO line (the bid's "receive into assets and
  consumables"; 0277), built 2026-12-17 (PR in review): assets' receivers for lane B's B3-1. An
  asset line makes one asset per unit (serials in order, in stock, with the order, cost, cost
  centre and site); a consumable line raises the stock at the receipt's site. Idempotent per
  receipt line (and unit), made whatever the receiver's asset rights, nothing for a free-text
  line. Lot-tracked consumables are refused for now (LATER, the coordinator 12-17).
- [ ] Item 24 Licence agreements and terms (DIBPL Annexure B item 24; D-240; 0279), built
  2026-12-21 (PR in review): a licence holds its agreement and terms and conditions through the
  shared files service (scanned, previews and short-lived links once clean). `software.view` sees
  them, `software.manage` adds and removes, and another tenant's licence is out of reach. Live
  through the licence's own channel.
- [ ] L4 Installations and allocation (REQ-SAM-005, 013; 0255), built 2026-12-21 (PR in review):
  installations by hand (imports with I4), never refused for want of a seat (unallocated =
  over-deployed for L5); allocation capped at the licence's allowed uses under its row lock;
  auto-allocate the site's licence first, then the department's, then the organisation's;
  uninstalling frees the seat. Screens: the Software page's Installations tab, "Allocated n of
  m" in the licence dialog, the asset's Software tab. The licences list's Installed column comes
  with L5's compliance.
- [ ] L5 Compliance per title, site and organisation, live (REQ-SAM-014, 015; 0281), built
  2026-12-21 (on 0255, after #1016 merged): computed live, one query a page (installed, own uses
  and downgrade seats given and received); a site counts its own licences plus the
  organisation's, never another site's; imported installations count. Downgrade rights per
  licence (`software_licence_rights`): a downgrade use takes one seat of the licence's own cap,
  and a right in use can't be removed. A licence holding seats can't be trashed (release them
  first). Screens: the Software page's Compliance tab (status and site filters; Installed,
  Allowed and Gap per title, so the licences list keeps no Installed column), the licence
  dialog's downgrade rights, and an "Under-licensed titles" tile on the licences tab.
- [ ] L6 Expiry and renewal (REQ-SAM-019; 0282 on 0269, after #988), built 2026-12-21:
  reminders 60, 30 and 7 days before expiry, once each per expiry date, through the one
  notification engine to the licence's owner, or with none its software managers (the
  coordinator); the lead-time rule shared with contract renewals (app/shared/reminders.py, #1023).
  Renewal moves the date on (by the renewal period, or to a chosen date), the history keeps the
  previous one and reminders start afresh; compliance counts a renewed licence again at once.
  Screens: "Ending within" on the licences list, the licence dialog's renewal, next date,
  reminders sent and Renew. Not in R1: a renewal request raised from a licence.
- [x] I1 Import sources: the `discovery` module (ADR-059 on ADR-061's import core; 0283), merged
  2026-12-23 (#1069): sources with a schedule, run now and dry run, one active run per source, a
  run-as service identity, a write-only credential and run history.
- [x] I2 Scheduled file drops (CSV/XLSX over HTTPS), merged 2026-12-24 (#1074): a closed settings list
  (address, type, header row, encoding), the credential bound to the address's origin, the fetch
  through `app/shared/egress` (a download's explicit 25 MiB / 120 s ceilings), scanned before it
  is read, decoded strictly, parsed by `app/shared/sheets`; a removed source's runs stop between
  batches (`cancel_source_runs`). SFTP waits for the product owner (an SSH library outside §3).
  Follow-up (lane C): a reader `prepare()` step the core calls before it locks the run, so the
  download no longer holds the run's row lock.
- [ ] I3 Generic REST pull, built 2026-12-24 on Graph's documented device-list shape (D-243:
  not a recording; REQ-INT-074 and REQ-DSC-013 stay partly done until the bank's samples pass the
  contract test): a closed settings list (the address with only the allowed OData options, an API
  key or OAuth client credentials, records and next-page paths), the pull through
  `app/shared/egress` with lane B's bounds, a match key required (a restart reads from page 1).
  It also lets a source apply as its identity: before I3 no source (file drop or REST) could create
  an asset (`import_person_needed`).
- [ ] I4 Reconciliation and review queue (REQ-DSC-013; 0257).
- [ ] BID-035 A ticket names the vendors and contracts it concerns (placeholder migration 9035;
  built 2026-12-28, draft PR, queued after 8 Jan): links, procurement's vendor_refs, panel/tab.
- [ ] BID-055 Asset reports by department and by cost centre (no migration), built 2026-12-27
  (draft PR): counts only, empty groups named; by site and building follow with 0293/0294.

### [ ] WP-M1..M7 — Mobile app for technicians, admins and requesters (D-157, D-158, D-065)
Plan: docs/architecture/mobile.md. Expo SDK 58 / React Native 0.88.1 / React 19.3 (mobile only),
local builds only. One role-based app built from the prototype (D-158). One session each.
- [x] WP-M1 Scaffold (2026-11-04): Expo app in `mobile/`, Expo Router, Metro links to shared
  packages (one React), tokens, labels en/ar/ur + RTL, lint/typecheck/Jest, server-address
  screen, `make check` and a CI job. Ran on an iPhone in Expo Go against the local API.
- [x] WP-M2 Sign-in (built 2026-11-05; not yet tried on a device): ADR-044. BFF hand-off code
  bound to an S256 challenge, `POST /auth/mobile/exchange`, session in `X-SupportX-Session`,
  requesters to portal sessions. App: sign-in, Home by side, Me (organisation switch, language,
  server status, sign-out). #236 review (2026-11-10): the return is the verified link
  `https://<host>/mobile/auth` (ADR-044 item 3; `SUPPORTX_APP_LINK_HOSTS` at build time), the
  session list names the phone (platform, app version), and the sign-in screen says when the
  server ended a session. A device sign-in needs an https dev host serving the `.well-known`
  files (the dev build's IDs go to lane B for the dev values). Split into three PRs: backend
  sign-in + api-client, shared packages, the app.
- [x] WP-M3 Technician, see the work (built 2026-11-05): Home KPIs, MonetX card, needs attention; queue filters with
  SLA chips; incident detail and conversation; live updates.
- [x] WP-M4 Technician, act (built 2026-11-05; photo and offline replies still open): take, start, resolve (resolution required); reply vs private note,
  photo; approvals (reject needs a reason); alerts; Available/Away; If-Match; offline replies.
- [x] WP-M5 Requester (built 2026-11-05; the full article page still open): report a problem with knowledge suggestions and a photo; catalog; my
  requests with a timeline; fixed / still broken; announcements.
- [ ] WP-M6 Push: device registration, notifications channel adapter, deep links.
- [ ] WP-M7 Release: signing, CI builds, Maestro e2e (en, ar).
### [x] WP-020 — Work item engine and incident record (ADR-026; D-051..D-056, D-069; done 2026-10-24)
Contract: docs/specs/parity/01-work-items-incidents.md. Two sessions.
- [x] Session 1 (backend): module `work_items` (shared `work_items` table, type registry,
  per-tenant life cycle / scales / matrix / reasons / categories seeded on first use), incidents API
  `/api/v1/incidents` (list + views + counts, create, get, lookup, edit, actions, assign, take,
  trash/restore, history, assignees, settings, categories), D-052 visibility, D-053 hand-over,
  events, realtime routes, permissions `incidents.*`, labels en/ar/ur, nh3 sanitiser, migrations
  0011–0012, ADR-026; 876 backend tests green (94.8 %), 100k-row list p95 9–66 ms.
- [x] Session 2: console screens (list with views and a notice of what the view leaves out,
  record with fixed actions and tabs, inline edit, create form, assign/take dialogs, reasons,
  hand-over warning, history, trash), Tiptap `RichTextField` (lazy) and `RichTextView`,
  `useDateTime`, `nav.incidents`, pickers with email as the second line, Vitest (13 new) and
  Playwright (3 new; 27/27), reserved `requests.*` relabelled as service requests, Appearance
  popover fix (e2e retry removed), Valkey chart test fix (our smoke pod checks auth; upstream pod
  excluded from `helm test`).
- QA data left in the dev tenant (no delete API for groups and sites yet): support groups
  **QA-Desk A** and **QA-Desk B** and site **QA-Site** (no members). Remove them in WP-021 when
  group and site management arrives. QA incidents INC-21..23 are in the trash.
- Open (D-068, REQ-INC-151, MVP): keep following an incident after handing it over; needs the
  follower model, so it lands with WP-020b. The D-053 warning ships now.

### [x] WP-020b — Conversation, notes, followers, richer editor (D-079, D-080; done 2026-10-26)
REQ-INC-057, 058 (saved, not sent until WP-024), 061, 065, 128, 151 (D-068); REQ-INC-063 and
REQ-WI-006 AC2 (typing) pulled forward from V1. One session (planned two).
- [x] Migration 0016: `work_item_conversations`, `work_item_followers`, `work_item_reply_templates`
  (RLS, no DELETE grant, actor triggers); type settings `keep_following_on_handover`,
  `first_response_on`.
- [x] API: conversation (list, add with Idempotency-Key, make public/private with If-Match and
  audit), followers (follow, add, remove by self/assignee/manager), mentionable people, typing
  signal, personal counters (each also a list view), reply templates (admin, audited). New
  permissions `incidents.add_note`, `incidents.reply`, `incidents.manage_followers`.
- [x] D-068: hand-over keeps following by default (`keep_following`); the follower may view and add
  private notes only, through the policy layer's new `shared_scope` (ADR-026 amendment); removal
  revokes their realtime subscriptions.
- [x] Console: Conversation tab (filters, public/private clearly different, "not sent" notice,
  first-response tag, make public/private with confirmation, typing indicator, composer with
  To/Cc and reply-all/forward), followers card and Follow button, hand-over dialog with
  "Keep following", personal counters on the list, record and create pages use the full width.
- [x] Editor: three heading sizes, palette colours and highlights, logical alignment and indent
  (right in RTL), quote, code block, horizontal line, undo/redo, clear formatting, full screen,
  clean paste from Word/Outlook/web (real lists), @mentions, reply templates; same allow-list on
  the server (`data-*` codes only). Inline images: placeholder in `paste.ts` for WP-022.
- [x] Empty-table text contrast (found by WP-018): shared `EmptyText` used by incidents,
  announcements and the command palette.
- Not done here: notifications for replies, notes, mentions and followers (WP-023, from the
  events); sending replies (WP-024); "pending my approval" counter (WP-030); edit/delete notes
  (REQ-INC-062, V1); sharing (REQ-INC-056 sharing part, V1); overdue/due-today counters change by
  time only every minute until SLA timers (WP-025); the first-response settings screen (WP-020c).

### [x] WP-020b-FIX — WP-020b QA findings (D-081; done 2026-10-26)
Every finding of Desktop/qa-wp020b/QA-REPORT.md has a test named after its ID that failed first.
- [x] BUG-01 readable tags: shared `ToneTag` and palette (`packages/ui/src/tones.ts`), automated
  contrast check for every tone in light, dark (4.5:1) and high contrast (7:1).
- [x] BUG-02 one realtime connection per tab in development (StrictMode) and production
  (acquire/release with a deferred close); a refused or ended channel and a dropped connection are
  shown (`limited` / `reconnecting` banner) and retried with backoff, then refetch what was missed.
  Verified on a production build (`vite preview`) and the dev server: one connection token per
  tab, one channel subscriber, live note received.
- [x] BUG-03 each list item reads in its own direction (view and editor), lists indent per item.
- [x] BUG-04 typing heartbeat (start repeated every 3 s while typing; shown for 8 s).
- [x] BUG-05 full screen fills the window, a click anywhere focuses, Escape works from anywhere.
- [x] BUG-06 counter views show which view is active and how many incidents it leaves out.
- [x] BUG-07 open composers reload reply templates live. BUG-08 follower search ignores stale
  answers. BUG-09 removing a follower who would lose access (or unfollowing it yourself) asks
  first. BUG-10 reply menu opens on click and closes after a choice.
- [x] C1 Arabic hand-over wording; C2 invalid addresses named, no second "required"; C3 mentions
  of unknown users become plain text; C4 singular/plural notice (ar six forms); C5 history word
  gap; C6 group name isolated (bidi); C7 paste into an empty line keeps the first block's alignment.
- [x] D-081: warning before sending a mention of someone who cannot see the incident; the record
  opens on the last-used tab per user (Conversation first). Demo data restored.

### [x] WP-020c — Incident settings screens and templates (D-083; done 2026-10-26)
REQ-INC-035, REQ-INC-006, REQ-INC-007 (V1, pulled forward on request), REQ-INC-009 AC4,
REQ-INC-044 AC4, REQ-INC-045 AC3 (values only, D-056), REQ-INC-047 AC3, REQ-INC-093 (the list),
REQ-INC-017 AC1, REQ-ADM-043, REQ-ADM-045 (incidents), REQ-WI-002 AC4, REQ-WI-009 AC4, Impact
details (REQ-INC-001). One session (planned two).
- [x] Migration 0019 (0018 when built; renumbered after lane B's files migration): `work_item_templates` (RLS, no DELETE grant, actor triggers; one default per
  type), `work_items.template_id`, `level`, `impact_details`; `work_item_reasons` is the pick-list
  table (lists `level` and `closure_code`, optional colour); `work_item_type_settings.seed_version`
  (tenants seeded before WP-020c get levels, closure codes and the standard template on their next
  read, once, race-safe); `users.form_density`.
- [x] API (all admin writes `settings.manage`, If-Match on the catalogue version, field history on
  the settings record, outbox event, audited): status labels and colours, reason prompt per
  transition, scale labels and colours, the matrix (saved whole, a gap refused), pick lists (add,
  rename, colour, retire / bring back, reorder; "Other" kept), next number (never backwards);
  templates (list for `incidents.view`, create, change, copy, default, turn off); create applies the
  template's required fields on the server and refuses a turned-off template; catalogue carries
  retired values (marked) so old records keep their labels. New audit actions
  `incident.template_created` / `incident.template_changed`.
- [x] Console: Admin › Incidents (General: numbering, defaults, automatic steps, first response;
  Templates with editor drawer; Statuses and reason prompts; Reasons; Priority: matrix and scale
  names; Categories tree; Levels; Closure codes; Reply templates, moved out of the composer). New
  incident form: template picker (searchable, grouped, default preselected), switching keeps typed
  values and asks before clearing, hidden fields listed, retired starting values announced,
  template-required fields checked; 3-level category picker with "search all levels" and a
  clearing notice; Level; Impact details; comfortable / compact layout (user preference, also on
  My profile). Record: Level, Impact details, Template; admin names and colours of priority,
  impact and urgency everywhere; retired reasons not offered, unknown codes read "Unknown value".
  Settings changes reach every open screen live (`work_items.settings_changed` in the console
  frame).
- [x] Labels en/ar/ur for every new key (202 each; Arabic plural forms).
- Not done here: REQ-INC-020 (log an incident already resolved) needs the resolution field
  (WP-020f); REQ-INC-011 AC2/3 (no-SLA marker and view) with WP-025; category merge (REQ-ADM-043
  AC3) and reordering categories; the duplicate-name warning (REQ-WI-027 AC2, WP-021); the
  all-record-types numbering page (REQ-ADM-045) once a second type exists; the portal flags take
  effect with WP-028; template life cycle and workflow (REQ-INC-035 last sentence) with the
  designers (V1).

### [x] WP-020c-FIX — WP-020c QA findings (D-086; done 2026-10-26)
Every finding of Desktop/qa-wp020c/QA-REPORT.md has a test named after its ID that failed first
(backend `tests/db/test_incident_settings_qa.py`, Vitest `admin/incidents/qa-wp020c.test.tsx`,
Playwright `qa-wp020c.spec.ts`).
- [x] BUG-01 settings saves are all-or-nothing: `PATCH /settings` takes `next_number` too, checks
  every field first, names every problem at its field (one version step). BUG-02 own saves never
  read as "changed elsewhere" (the api-client remembers the versions this tab made). BUG-03 no
  sideways scroll at 390 px on any admin screen (tables scroll in their own box, app-wide; the
  settings tab bar folds into "more"). BUG-04 transitions in life-cycle order. BUG-05 the copy
  dialog suggests a name in every language from that language's labels (English stays
  required). BUG-06 category tree opens expanded. BUG-07 Reset clears the problem shown. BUG-08
  no null radio value. BUG-09 name dialogs focus their first field.
- [x] C1 numbering problems at their fields; C2 rename starts from the built-in names in every
  language, "No colour" in our words; C3 no colons; C4 "Without a group" (headings only when some
  template has a group); C5 "Other" offers no Retire, with the reason; C6 the tag picker opens only
  while typing (shared `TagsInput`); C7 reply templates: New in the header, "Remove" says replies
  already sent keep their text; C8 records mark retired category and level; C9 a retired starting
  subcategory falls back to its active category.
- [x] D-086 (recorded as D-084, renumbered on merge: lane B's WP-022 answers took D-084): a field the template requires cannot be emptied later (edits and assignment; a field
  made required later blocks only emptying); subject and requester locked "requester can see /
  fill in" with an explanation. Found on the way: a partial field rule sent to the API reset the
  other flags (nested defaults); now only the flags sent change.
- [x] Flaky `qa-fixes` BUG-04 (language after reload): a real race, not only a test one. The
  choice applies at once but its save takes two requests; a reload in between aborted the save
  and the abort cleared the choice. Preferences (language, navigation, form density) are now kept
  in the browser until the server confirms them and re-sent on the next start; only a refusal
  forgets them. The test now runs with a slowed save (1.5 s) and passes; three runs green.
- [x] Dev Keycloak: login theme restored (`docker compose restart keycloak`; the bind mount had
  gone empty); `docs/dev-setup.md` troubleshooting.
- [x] Accessibility: the WP-022 file-scanning banner's link is underlined (axe
  `link-in-text-block`, on every console screen while no scanner is installed). Lane B informed.

### [x] WP-026 — Custom fields for every module (REQ-INC-014; D-087, D-088; ADR-030; done 2026-10-27)
- [x] Definitions in the new `metadata` module (`custom_fields`, RLS, history, outbox,
  audit): 14 types (text, long text, whole and decimal numbers, money with one ISO currency,
  date, date and time in UTC, pick one, pick several as list or buttons, yes/no, email, phone,
  web address, person), names and help in en/ar/ur, choices (a removed choice stays retired),
  validation (required, min/max, lengths, a format pattern; patterns that backtrack
  catastrophically are refused), a starting value, order, retire, remove (a field in use asks
  first, Retire is the recommended answer; values and history stay; keys are never reused).
- [x] Values on the incident as typed JSON (`work_items.custom`), checked by the metadata
  module (people must exist in the tenant), required by the field or by a template (D-086
  rules), recorded in history as `custom.<key>`, filtered through the shared DSL (typed:
  numbers, dates, date-times, multi-choice, yes/no, person) and searchable
  (`work_items.custom_text` in `search_vector`, migration 0021 after lane B's 0020).
- [x] Indexes on request (AC2, D-088): `workers.custom_field_indexes` (its own Deployment, the
  only one besides the migrate Job with the migrator role) builds them every 30 s with CREATE
  INDEX CONCURRENTLY, one at a time; states pending, building, active, failed with a labelled
  reason, live; the migrate Job runs one pass as a fallback. Found on the way: `::date` and
  `::timestamptz` can never be indexed (not immutable); dates and times are now built from
  their parts.
- [x] Console: Admin › Incidents › Custom fields (list, editor drawer, reorder, retire, remove,
  index), the create form (template rules, starting values, required checks, switching
  templates), record properties with edit in place, History labels, template editor rows and
  starting values, one custom field filter in the incidents list; all live.
- [x] Found on the way: a template still requiring a removed or retired field blocked new
  incidents and later template edits; leftover rules are now ignored or dropped.
- [ ] Later (D-087): asset and CI lookups (with their modules); list columns and export
  (WP-020d); portal (WP-028 uses the template's requester flags).

### [x] WP-026-FIX — WP-026 QA findings (D-091; done 2026-10-27)
Every finding of Desktop/qa-wp026/QA-REPORT.md has a test named after its ID that failed first
(backend `tests/db/test_custom_fields_qa.py`, Vitest `customFields/qa-wp026.test.tsx`).
- [x] BUG-01 lost update: an open editor keeps its version; "changed by <name>" at once; the save
  asks (conflict dialog). Same fix in every admin editor that had the pattern: incident settings
  drafts (General, Priority) and rename dialogs (levels, reasons, closure codes, statuses,
  priority values), file rules (also no longer reset while typing), roles. The 409 of a custom
  field names who changed which parts; the field list carries `changed_by` / `changed_at`.
- [x] BUG-02 email, web address and phone values searchable, also by their parts.
- [x] BUG-03 nothing typed is changed silently, app-wide: number inputs no longer clamp or round
  (custom fields, file rules, audit settings, incident numbering), text inputs no longer cut
  (`lengthLimit` counter instead of `maxLength`, 27 inputs); limits refused at the field with the
  limit in the message; a non-whole number gets "Enter a whole number".
- [x] BUG-04 problems clear when the field is edited; BUG-05 names need a letter or digit;
  BUG-06 risky patterns say why; BUG-07 tone tags; BUG-08 problems at their fields.
- [x] C1 Enter adds a choice; C2 choice columns named, choices reorder; C3 "Use at least N
  characters"; C4 separator and isolated names; C5 Arabic "(موقوف)" for fields and choices;
  C6 the type is read-only text when editing; C7 no starting value is SQL NULL.
- [x] D-091 (O5): retired fields under a "Retired fields" heading in the list filter.

### [x] WP-021 — People, sites, departments, groups, desks (D-092; ADR-032; done 2026-10-27)
- [x] The person record (REQ-ADM-002): first and last name (or an own display name), email
  (optional: a contact who never signs in needs none), employee ID, job title, phones, VIP,
  site, department, manager (loops refused), language, time zone, portal visibility override,
  notes. SupportX owns it after the first sign-in (D-092): sign-in records only the time; the
  first sign-in of a person added by an admin or an import links them by email.
- [x] Admin › People: views (active, technicians, requesters, contacts, VIPs, deactivated),
  site and department filters, add, edit (keeps the version it opened; conflict dialog),
  technician or requester (a technician takes a licence seat), sign-in on/off (ends sessions),
  deactivate (keeps records, roles, groups; ends sessions) and reactivate (keeps only the roles
  and groups confirmed). The access drawer is now the person drawer's Access tab.
- [x] Imports (REQ-ADM-003): CSV (UTF-8) and Excel (.xlsx, openpyxl read-only, values only),
  5 MB / 5,000 rows / 40 columns / 5,000 characters per cell, zip "bomb" check; processed by the
  `identity_access__people_imports` schedule in the consumers worker, one savepoint per row,
  progress live; matches by email or employee ID; empty cells change nothing; rows beyond the
  technician seats are refused with the reason. The file is cleared once read.
- [x] Admin › Organisation: sites (details, default site), departments (code unique per tenant,
  site, head, parent), support groups (description, lead, own address and sender name, sites
  served, desk), desks (ESM only; licence limit `desks`, renamed from `departments`, D-092).
  Inactive instead of removed while in use (409 with counts of people, records, members,
  departments, groups); unused ones can be removed; live through `organization.structure_changed`.
- [x] Every record, template and support group belongs to a desk (IT desk by default, D-061,
  D-062). Incidents take the requester's department (and its site); department on the form and
  the record. Deactivated people are marked in person pickers.
- [x] Lane B's WP-039 lookups: `find_department` (code, then English name; active only) and
  `find_site` (name), exported by organization.
- [x] D-073: the technician-visibility question is a tenant setting (`access_settings`), asked of
  role admins in a banner until answered ("their groups" preselected) and changeable in
  Admin › Roles; "everything" widens the technician defaults modules declare at `group`.
- [x] Migration 0023 (after lane B's 0022): desks, departments, group_sites, access_settings,
  people_imports (RLS, isolation tests), person columns, record and template desks; existing
  tenants get an IT desk and a default site. Reversible.
- [x] D-095: the six breaking API changes this WP needs (nullable email, `desks` limit key,
  site and group schemas) are accepted on /api/v1 in `docs/architecture/openapi-accepted-breaks.json`
  until the first external API release; CI enforces the end date flag.
- [x] Removed the leftover QA-Desk A, QA-Desk B and QA-Site from the dev data (in the QA, with the
  new Remove action).
- [ ] Later: the invitation email when sign-in is turned on (WP-024, on lane B's mail sender);
  department and site sync from directory attributes is lane B's WP-039.

### [x] WP-021-FIX — WP-021 QA findings (D-096; done 2026-10-27)
Every finding of Desktop/qa-wp021/QA-REPORT.md has a test named after its ID that failed first
(backend `tests/db/test_people_qa.py`, Vitest `admin/people/qa-wp021.test.tsx`).
- [x] BUG-01 request-validation codes in the app's own words: a missing or null value is
  `required`, Pydantic's `string_too_long` is `value_too_long` with its limit (app-wide).
- [x] BUG-02 too-long values say the limit ("Use at most 200 characters.",
  `errors.field.value_too_long_max`) in people and organisation forms and request checks.
- [x] BUG-03 the person editor follows the record while clean, never takes its own type,
  sign-in or status changes for someone else's, and after a save (also "keep mine", which now
  reads the latest version first) shows the stored record.
- [x] BUG-04 the new-incident form fills the requester's department and site as soon as they
  are picked (never over a value already there).
- [x] BUG-05 phone numbers stay left to right in Arabic (inline style; Ant Design's RTL CSS beat
  the `dir` attribute).
- [x] BUG-06 a type change swaps the system role (no Requester role left on a technician).
- [x] BUG-07 no null select option in the person form.
- [x] BUG-08 (found while fixing) changing a person's site, department or manager failed with a
  500 (field history got raw IDs); an import updating them failed as a whole.
- [x] C1 "Site" column for departments; C2 "N people"; C3 plain "Saved."; C4 (D-096) the
  department's site suggested, never overwriting; C5 making someone a technician asks first (seat).
- [x] docs/LANES.md: three lanes, worktrees, claimed numbers, dev-stack QA lock.

### [x] WP-029 — Business rules, triggers, routing, auto-assignment (D-097, D-102; ADR-035; built 2026-10-27)
New `automation` module (migration 0025); incidents register their rule fields (work_items
`service/automation.py`). Tests: `automation/tests/test_domain.py`, `tests/db/test_automation_api.py`
(31, incl. RLS for 7 tables), Vitest `admin/automation/automation.test.tsx`.
- [x] Business rules (REQ-RUL-001..005, 029): conditions with AND/OR and "changed / changed from /
  changed to", set a field (only if empty / replace) or refuse with an en/ar/ur message; order,
  "stop after this rule", drafts; checked when saved. Run on create, edit, assignment and
  life-cycle moves (rules cannot set the status).
- [x] Order inside the save (REQ-RUL-006): rules → priority matrix → routing → auto-assignment.
- [x] Routing (REQ-ASG-001): ordered routing rules (site-scoped, "replace a chosen group"), the
  category's group, then a fallback group (none by default, D-097).
- [x] Auto-assignment (REQ-ASG-002..006, 011): per group, off by default; round robin (row-locked
  turns) and load balancing (weights 4/3/2/1, loads named); only Available members of the
  record's group; nobody available → stays in the queue with `automation.assignment.waiting` and
  a log entry. On create and on a move to the group.
  - 2026-12-09 (D-204, the coordinator; #859): REQ-ASG-004 AC3's loads are shown to automation
    admins only (`automation.manage` or the type's area right), like REQ-ASG-015's "who was
    considered"; every other reader sees the method.
- [x] Every automated change is a history line naming the rule, method and loads ("why" line in
  the record history); run log `GET /automation/runs` (30 days).
- [x] A group, site, department or custom field a rule uses cannot be removed (REQ-RUL-029 AC3).
- [x] Screens: Admin › Automation (own section: Business rules, Routing and assignment); header
  Available/Away switch for technicians; all live through `automation.changed`.
- [x] Available / Away: in the header from 1200 px, in the user menu below it, and on My profile.
- [x] Follow-up for the WP-029 QA-fix round (product owner, 2026-10-28; done in WP-029-FIX): group leads and admins
  set a member's availability from the person's page or the group's member list, recorded in
  history ("set Away by <name>"), so a sick technician stops receiving auto-assigned work.
- [x] Reporting provider for lane C (WP-035 port): every work item type registers its list query.
- [x] Part 2 (D-102; migration 0028; plan ~/Desktop/wp-029b-plan.md): triggers after commit
  (REQ-RUL-009/010) in the `automation__triggers` consumer, actions set a field (through the
  save path) and add a private note, each in its own savepoint with its outcome on the record's
  Automation tab; loop guard (REQ-RUL-028: depth 5, 20 per record per minute, never on its own
  change; record warning, admins' banner, told once per hour); transition settings
  (REQ-WF-003/004: who may run, offered when, confirmation, "after" actions; 403
  `transition_not_allowed`). Tests: `tests/db/test_automation_triggers_api.py` (12),
  `automation/tests/test_triggers_domain.py` (9), Vitest `automation-part2.test.tsx` (9), e2e
  `automation.spec.ts`.
- [x] Name resolvers for report exports (group, site, department, desk; category path, template,
  incident status and level; custom choices): written by lane C in lane A's modules, reviewed by
  lane A, merged with #84 (2026-10-28).
- [x] Kept drafts (REQ-INC-019, REQ-SEC-029 AC2): the new-incident form keeps its input through a
  timeout (lane B, #87). The record page's in-place edits and the reply/note composer follow in
  WP-020d/e (lane A).
- [x] QA round on main (2026-10-28, ~/Desktop/qa-wp029/QA-REPORT.md): 14 e2e journeys pass;
  5 bugs (refusal message shows `{{message}}` and twice; editor problems don't name the field;
  Arabic plural forms fall back to English; automation conflict dialog doesn't say who/what)
  and 4 cosmetic notes, for WP-029-FIX.
- [x] **WP-029-FIX** (2026-10-28, D-105; branch `fix/wp-029-qa`). One test per finding, named
  after its ID:
  - BUG-01 rule refusal showed `{{message}}`: the error describer passes params for every code.
    Tests: `packages/ui/src/qa-wp029.test.tsx` (every `errors.*` placeholder filled, en/ar/ur),
    `backend/tests/test_error_label_params.py` (every raise site sends its labels' params, CI),
    e2e `qa-wp029.spec.ts` (a real rule refuses a save on screen, nothing mocked).
  - BUG-02 refusal twice as error toasts: refusals at the form (`FormProblem`) in every editor,
    neutral notice for one-click actions, each error shown once. Tests: `qa-wp029.test.tsx`
    (incidents), `qa-wp029-refusals.test.tsx`, ui `qa-wp029.test.tsx`, the e2e above.
  - BUG-03 editor problems name and mark their field (automation editors). Test:
    `automation.test.tsx` "BUG-03".
  - BUG-04 Arabic plural forms: CI check `packages/labels/src/plurals.test.ts`; all 20 counted
    labels fixed across the app.
  - BUG-05 conflicts name who, when and which fields: `app/shared/history/conflicts.py`
    (`stale_version`) for every version check; every editor opens the shared dialog. Tests:
    `tests/db/test_conflict_details_api.py`, `automation.test.tsx` "BUG-05",
    `qa-wp029-conflicts.test.tsx`.
  - C1 "Hand over this incident?": `qa-wp029.test.tsx` "C1". C2 who may run a move:
    `test_automation_triggers_api.py` "c2", `qa-wp029.test.tsx` "C2". C3 rule, routing and
    assignment steps on the Automation tab: `automation-part2.test.tsx` "C3". C4 leftover QA
    custom fields retired in the dev data (see the session log).
  - Availability follow-up: `test_automation_api.py` "follow_up", `automation.test.tsx`
    "follow-up" (lead's card on My profile; also the person page and the group editor).
- [ ] Later: "test against an existing record", drag-and-drop ordering (buttons for now),
  notification / approval / task / webhook actions with their WPs.

### [x] WP-020f — Resolution, closure, reopen and cancel (D-107; built 2026-10-28)
- **Plan:** ~/Desktop/wp-020f-plan.md (approved 2026-10-28, with the product owner's auto-close
  rule). Migration 0034 (after WP-023's 0033).
- [x] REQ-INC-090: resolve takes a resolution (sanitised rich text, required by default); shown
  on the record. Deferred: knowledge search in the editor (WP-033), worklog in the same step
  (WP-020e).
- [x] REQ-INC-093/094: close takes a closure code (seeded list, translations, retire); closure
  rules per type (fields required before resolve and before close, standard and custom) on the
  one move path (record, API, automation; bulk and e-mail reuse it); 422 `closure_rules` with
  field errors; each action says what the record still lacks; lists filter by closure code.
- [x] REQ-INC-095: open-work port (tasks, checklists, child incidents from WP-020e; approvals
  from WP-030 register their checks): warn with an explicit, recorded confirmation (default) or
  block (default for approvals); "complete on close" setting.
- [x] REQ-INC-096: the requester confirms (closes; closure code "fixed" when one is required and
  none was set) or rejects (reopens, comment as their public reply) through
  `/resolution/confirm|reject` (portal WP-028 and e-mail links WP-023 call them). Auto-close
  after N business days (Monday to Friday until WP-025 calendars) counts **only from when the
  requester was told** (`resolution_notified_at`, set by the channel that told them); off by
  default and refused while no channel reaches requesters (product owner, 2026-10-28).
- [x] REQ-INC-097: reopen keeps the earlier resolution, closure code and times in history; the
  current values clear so the next resolve asks again; reopen count filterable.
- [x] REQ-INC-051/098: a requester's public reply resumes "awaiting requester" (per-status
  switch; third party unchanged); within the reopen window (7 days, 1–30) it reopens; after it a
  new record follows the old one (`follows_id`) and the answer names its ID.
- [x] REQ-INC-100: cancel with a reason and undo were built in WP-020; a canceled record takes
  no edits (test added).
- [x] Port for e-mail and the portal: `work_items.add_requester_reply` saves a requester's reply
  from outside the console (requester or on-behalf-of only) and runs the reactions above; an
  automatic reply (out-of-office) is recorded and moves nothing (`automatic` on the event).
- [x] Follow-up (lane C's #103): lane A's hand-joined visible lists moved to `useListFormat` /
  `useJoinParts`, with a guard test (`packages/labels/src/list-joins.test.ts`; #111).
- [x] Migration 0034's data step ran without a tenant and changed nothing under FORCE RLS (lane
  C's finding); it now loops per tenant (#116, `tests/db/test_closure_migration.py`).
- [ ] Wired by later packages: requester notified (`resolution_notified`, WP-023/024/028),
  confirm/reject links (WP-023), e-mail replies (WP-024), tasks and links (WP-020e), approvals
  (WP-030), knowledge search (WP-033), working calendars and SLA resume/restart (WP-025).
- Tests: `tests/db/test_closing_api.py` (17, named after the criteria),
  `work_items/tests/test_closure_domain.py` (8), Vitest `pages/incidents/closing.test.tsx` (15),
  `pages/admin/incidents/closing.test.tsx` (7), `businessDays.test.ts` (2), e2e
  `closing.spec.ts`.
- Screens: one move dialog (reason, resolution, closure code, what the record still lacks,
  open-work confirmation); resolution and closure code on the record with "closes on …" or
  "waits until the requester is told"; history and why-lines in words; Admin › Incidents ›
  Closing (closure rules, open work, auto-close disabled with the reason while no channel
  reaches requesters, reopen window); "a requester reply resumes it" on paused statuses.

### [x] WP-020d — Views, columns, bulk and export (D-111, approved; built 2026-10-28; QA and fix round 2026-10-29)
- **Plan:** ~/Desktop/wp-020de-plan.md (approved 2026-10-28). Migration 0038 (after lane B's 0037 mailboxes, lane C's 0036 knowledge and
  0035 dashboards): `work_item_views`, `work_item_list_settings`, `work_item_bulk_jobs` (RLS,
  actor audit, isolation tests) and `field_changes.batch_id`. Draft PR #114.
- [x] REQ-INC-104: column chooser over every list field (custom fields as `custom.<key>`, system
  times), reorder by buttons, resize on the header (mouse or arrow keys), sort by any sortable
  column on the server; saved per user per view. List rows carry custom values and more fields.
- [x] REQ-INC-105/152: built-in views overdue, due today, followed by me, shared with me, from my
  direct reports; each tested against its definition, with live counts. Deferred: pending
  approval (WP-030), the type filter (WP-031).
- [x] REQ-INC-106: saved views (private, chosen groups or everyone; D-111 as approved) built with lane C's FilterBuilder; "apply
  without saving" changes only the screen; the saved filter is the list API's `filter` as is.
- [x] REQ-INC-108: time range (created, updated, due, resolved; presets and custom; quarter exact
  in the user's zone); the active range names its field.
- [x] REQ-INC-109: search chips from suggestions ("Status is Open"), no syntax; results in place.
  (The search panel over the current screen is WP-027's palette.)
- [x] REQ-INC-110: page size 25/50/100, saved with the view's settings.
- [x] REQ-INC-119/120: select rows, the page or "all N" (frozen when the job starts, ≤1,000);
  actions disabled with the reason until something is selected; bulk edit (only ticked fields),
  assign, take, resolve, close as a background job in the consumers worker, as the requester;
  per-record results with reasons in words; live progress; "Bulk changes" keeps results;
  history names the job; lists refresh once per batch.
- [x] Export through lane C's report export (`content: records`); built-in views travel as their
  filter equivalents (`GET /incidents/view-filters`, each tested to return the view's rows).
- [x] Export columns and sort: the file has the list's columns and sort (lane C's #108).
- Tests: `tests/db/test_list_views_api.py` (13), the new-views test in `test_incidents_api.py`,
  Vitest `pages/incidents/list/list.test.tsx` (7), e2e `incident-lists.spec.ts` (runs at QA).

### [ ] WP-020e — Tasks, worklogs and links (D-112, approved; built 2026-10-28, QA next)
- **Plan:** ~/Desktop/wp-020de-plan.md (approved 2026-10-28). Migration 0039 (after WP-020d's
  0038): `work_item_tasks`, `work_item_worklogs`, `work_item_links` (RLS, actor audit, isolation
  tests), `task_owner_access`, and `follows_id` copied into `follows` links per tenant. Draft PR
  #120 (stacked on #114).
- [x] REQ-INC-072: tasks with their own status, owner, group, priority and due time; "done /
  total" on the tab, live; reorder by buttons, saved for everyone; open tasks are open work for
  resolve and close; task-only owner access (off by default) with `/incidents/my-tasks`.
- [x] REQ-INC-067: worklogs (owner, type, start, end or duration, description); the end is never
  before the start; start + duration fills the end and back; totals per person and type, live.
- [x] REQ-INC-084: related links shown and recorded on both records, removable from either side;
  a record you cannot see shows as a link without its ID or subject; follow-up records are
  `follows` links.
- [ ] Deferred: child incidents (REQ-INC-095) with parent/child links; "log time in the resolve
  step" (REQ-INC-090 AC3) in the move dialog; admin-editable worklog types; the `follows_id`
  contract step.
- Tests: `tests/db/test_parts_api.py` (9), `test_parts_domain.py` (3), the follows link in
  `test_closing_api.py`, Vitest `parts.test.tsx` (3), e2e `incident-parts.spec.ts` (runs at QA).

### Planned after WP-020 (sequence from the WP-020 plan)
WP-020b conversation, notes and followers · WP-020c incident settings screens and templates · WP-020d views
and bulk · WP-020e tasks, worklogs (time) and links · WP-020f resolution and closure · WP-021 people
and departments · WP-022 files (aioboto3, D-054) · WP-023 notifications · WP-024 email channel ·
WP-025 SLA v1 with Temporal (D-055; needs parity file 03) · WP-026 custom fields · WP-027 search ·
WP-028 portal incidents (needs parity file 02). Open item from D-052: the first-run setup must offer
"technicians see all incidents" vs the group default.

**WP-028 follow-up (2026-10-29, coordinator; from `fix/requester-file-access`):** requesters may
not join the staff record channel `t:{tenant}:wi:{id}` (correct: it carries private-note and
internal events), so today they get no live updates on their own incident. The portal needs a
requester-scoped live channel per record, joined only by its requester or the person it is for,
that publishes **public-entry events only**: public replies and their files, status and
resolution changes the requester may see; never private notes, internal fields or their files.
Same rules as the files access (D-052): out of scope is a refused join. Portal screens patch from
it with no reload (rule c). Not built yet.

### [ ] WP-032 — Portal: home, catalog, approvals inbox and preview (lane A, 2026-11-05; 3 sessions; #220)
- **Plan:** ~/Desktop/wp-032-plan.md (coordinator approved 2026-11-05; 3 sessions). Numbers:
  0096, 0097, D-143.
- **Decided (D-143):**
  - the portal's own settings live in work_items (one row per tenant);
  - most requested counts the last 90 days;
  - bulk approve takes at most 20, approve only;
  - the decided list covers 30 days.
  - Lane C asked me to build announcement dismissal and follow in their module (reviewed,
    approved).
  - Preview as a person (S3) waits for Haider's OK on the conditions the coordinator listed
    (dedicated permission and MFA, read-only on the server, a banner, a time limit, audited,
    nothing notified).
- [x] Session 1 (#220):
  - The home (REQ-PRT-002): the greeting with the search box, three starting points, a live
    summary (`GET /portal/summary`: my open requests by status, approvals waiting, open tasks),
    featured then most requested items (`GET /catalog/items/popular`, through a new
    request-count port), and the announcements.
  - One search box (REQ-PRT-003): items, articles, announcements and my requests, each from its
    own search, in groups. With nothing found, a report with the words as its subject.
  - Cards say "needs approval" (unless hidden from requesters).
  - After submitting (REQ-PRT-006): whose approval it waits for, when to expect it (shown due
    times only), and links.
- [x] Session 2 (#220, 0096, 0097):
  - Bulk approve (REQ-PRT-008): ≤ 20, one comment, a confirmation that names each request, each
    one a decision of its own (audited). There is no bulk reject. The decided list covers 30
    days, and delegated approvals are marked.
  - Portal settings (REQ-PRT-031): `work_item_portal_settings` (RLS; search sources and order,
    profile editing, reminders; audited with old and new values; live). Admin › Portal shows
    every portal setting in groups, each saved where it lives, with the later ones marked.
  - Attachments on the catalog item form (REQ-PRT-005).
  - Announcements (REQ-PRT-009):
    - dismissed on every device (stored, per person);
    - follow and unfollow;
    - followers are told of updates and the end through the one notification engine, with the
      audience checked at send time.
  - Not yet (recorded):
    - the item cards' expected delivery and price wait for item cost and SLA estimates
      (WP-047);
    - related articles and the help card on the item page wait for WP-034's portal knowledge
      (lane C), which also brings the portal's article page (search shows titles until then);
    - expiry has no event yet, so followers hear of unpublish and archive only (lane C's
      WP-062b);
    - the acknowledgement e-mail's "what happens next" text needs lane B's template (REQ-PRT-006
      AC3);
    - REQ-PRT-031's preview links come with S3.
- **Shipping (2026-11-05):** S1-S2 merge through the queue as #220 (stack smoke green, run
  41944547602; 0096 now follows 0092). The coordinator approved this exception to one PR per
  WP because S3 is blocked on a decision.
- [ ] S3 preview as a person (REQ-PRT-032): Haider approved its conditions (D-143); lane A builds
  both halves under the 2026-11-18 rebalance, lane B blocks the identity part, reusing lane C's
  RecentAuth. Planned with WP-047b.
- [x] **The portal's first load: Arabic and Urdu labels on demand (REQ-PRT-023; lane C, 2026-12-09;
  branch `feat/labels-split`; review: lane A).** Both apps bundle English only; `resources/ar.ts`
  and `ur.ts` load when a person's language needs them. `<html lang dir>` is set from the stored
  preference before the first render, and nothing shows until the language is in, so there is no
  English or left-to-right flash. A chunk that cannot load shows English with a labelled notice and
  retries on the next navigation. The portal's first load went from about 1,400,685 to 869,004
  bytes gzip, and the budget from 1,400,000 to 900,000. `bundle_budget` also fails when Arabic or
  Urdu labels reach the first load.
  - [ ] **Post-R1 (part 2, the coordinator 2026-12-09):** the portal loads only the label modules it
    uses (the console-only modules' English, 60-80 KB), the rest on demand, with a strict-mode
    test that no portal page needs one at first render. Plan: `~/Extravis/plans/lanec/labels-split-plan.md`.

### [x] WP-044a — Problems: record, creation, templates, statuses, assignment (lane A, 2026-11-05; 5 sessions; #211, merged 2026-11-05)
- **Plan:** ~/Desktop/wp-044-plan.md (all of WP-044, 13 sessions; coordinator approved
  2026-11-04). Numbers: 0076, 0077, 0089 (044a), 0078 (044b), 0079 (044c), ADR-040
  (investigators widen record access).
- **Decided (D-140, Haider 2026-11-05):**
  - Q1: closing offers "Resolve linked incidents", ticked by default, each through its own
    service;
  - Q2: one causing problem per incident (built, S3);
  - Q3: target dates plus a tenant switch for full SLAs;
  - Q4: review required for major and P1, P2 optional;
  - Q5: an upgrade prompt in Essentials;
  - Q6: AI grouping wherever the local model runs, pg_trgm without AI;
  - Q7: the root cause is for problem roles only (API and search), admins can widen it;
  - Q8: the React Native app is V1, built by Extravis's mobile team; every 044 feature goes
    through the public API.
  - Q3's switch goes in S5; Q4 in 044b S4; Q1 in 044b S5; Q7 in 044b S1 and 044c S2; Q5 and
    Q6 in 044c S3; Q8 is checked in 044c S3.
- [x] Session 1 (#211):
  - Problems as a registered work-item type: PRB counter, `/problems`, licence feature
    `problem`, custom fields for problems.
  - The Appendix A life cycle with the actions investigate, confirm_root_cause, await_fix and
    hold. On hold resumes where it was put on hold (`status_before_pause`, the same way as
    undo-cancel).
  - Each type lists only its own life cycle's actions (fixed when an incident listed the
    problem actions).
  - `problems.*` moved from identity's reserved list into work_items (lane B agreed; lane B
    reviews):
    - technicians: view and create all, and work their groups' problems;
    - delete stays with the admins.
  - Migration 0077 maps saved roles: problems.manage(S) becomes create, edit, assign and close
    (never delete).
  - Tests: domain (life cycle), DB (API, permissions, RLS, the 0077 migration and a role still
    editing group problems).
- [x] Session 2 (#211, migration 0089):
  - problems have their own priority matrix (the per-type seed copies the incident one);
  - problem type (reactive / proactive) and root cause category, from admin-editable pick lists
    seeded for problems (Appendix A);
  - the outage window (the end not before the start);
  - target dates on the SLA engine: resolution only, P1 5 to P4 40 business days, no first
    response; pausing and escalation as for incidents;
  - problem-only fields refused on other types; field history; labels en/ar/ur.
- [x] Session 3 (#211, 0089 extended): creating problems.
  - From an incident: prefilled (subject, description, impact, urgency, site, the same seeded
    category; reported by the creator) and linked "caused by" on both records with history.
  - From many incidents: the already-caused ones are listed first and moved only when
    confirmed; the others are linked by an incidents bulk job (`link_problem`, ≤ 1,000).
  - An incident has at most one problem (partial unique index); a second gives 409
    `incident_has_problem` unless moved.
  - Similar open problems while typing (search port, visible ones only).
  - Copy with the fields, a title marked with the original's ID, retired values left empty and
    named, and history naming the original.
  - Record links show caused_by / causes and the other record's type, checked against that
    type's own permissions.
  - Not yet (recorded): copying attachments (REQ-PRB-011 AC3), and the analysis and solution
    parts of a copy (their fields come in WP-044b); creating from changes, releases, CIs and
    reviews (REQ-PRB-013) waits for those records.
- [x] Session 4 (#211, 0089 extended): named life cycles and the major problem template.
  - A type can seed more than one transition set on its statuses. A template chooses one, and a
    record keeps the one it was created with (`lifecycle`).
  - Problems get "guided_analysis" (REQ-PRB-025): gathering facts, why-analysis, cause
    confirmed, fix planned, fix verified, in review, closed. There is no close before the
    review.
  - New tenants get the standard and major problem templates (REQ-PRB-017 AC1).
  - Not yet (recorded):
    - the analysis and solution sections, and "cause confirmed needs a root cause", come with
      the WP-044b S1 fields;
    - template tasks on entering a status (REQ-PRB-020 AC2), template groups (REQ-PRB-021) and
      the designer's explanations (REQ-PRB-022) are console work for S5;
    - copying and editing a life cycle (REQ-PRB-025 AC3) comes with the life cycle designer.
- [x] Session 5 (#211, 0089 extended; ADR-040):
  - Investigators (REQ-PRB-029): a follower row with reason `investigator` and access.
    - They see the problem and add notes, work its tasks, and log their own time (lane B's
      review: never others' worklogs).
    - Fields, status, assignment and links stay closed to them.
    - Named or removed by whoever may edit the problem; anyone may step down.
    - Audited and in history. The record channel follows the access.
  - Full SLAs on problems (D-140 Q3): `sla_settings.full_sla`, off by default. While it is off
    only the target date counts, and response targets are refused on save.
  - Console screens:
    - the problems list (live), and creating a problem from an incident or from many (the
      already-caused ones to move or leave), with similar problems while typing;
    - the record, with the incidents' status bar, the guided steps, the incidents it causes,
      investigators and copy;
    - "Create problem" on incidents.
  - Lane B's review of 0077: the downgrade refuses rather than lose a grant.
  - Audit labels for every service_request.* and problem.* action.
  - Stack smoke dispatched with the new e2e spec (problems.spec.ts).
  - Not yet (recorded):
    - an assign dialog and a technician picker on the problem page come with 044c S1's record
      page (assignment works through the API and the list);
    - the analysis, tasks, worklogs and conversation tabs come in 044b and 044c;
    - template groups and designer hints (REQ-PRB-021, -022) go to 044c S1;
    - creating from many incidents through the incident list's bulk bar goes to 044c S1 (the
      URL form works now).
- WP-044a is complete once #211's full-ci is green; it then leaves draft.

### [x] WP-044c — Problems: lists, views, permissions, notifications, detection (lane A, 2026-11-06; 3 sessions; #240, merged 2026-11-09)
- **Paused** for the product owner's full QA stop (2026-11-06). The resume point is in
  docs/lanes/A.md.
- [x] S1 (on #240):
  - done: the views "known errors" and "accepted, due for review"; Tasks, Worklogs and History
    tabs on the problem page (the parts and history hooks take the type's prefix); the list's
    views with counts, one search for words or a PRB number, ellipsis and sticky ID/subject;
    print a problem; assign its group and owner (the incident's dialog with the problems'
    rules and assignees); "Create problem" from the chosen incidents in the bulk bar;
  - next: REQ-PRB-021 templates limited to groups (one migration, number asked); REQ-PRB-022
    the problem admin area and designer hints, on lane C's shared settings layout (#258) once
    it lands.
- [x] S2 (D14, D15), on #240:
  - the causing problem on an incident, narrowly, for every technician (REQ-PRB-071):
    `GET /incidents/{id}/causing-problem` and the "Caused by a problem" card, never the root cause;
  - the built-in `problem_manager` role (Appendix A; lane C's review), made per tenant on demand
    (no data migration);
  - problem notifications on the engine (lane B's review): assigned, investigator added, known
    error and solved (to the linked incidents' technicians), target date, mentions; no event is
    public;
  - requesters told "known and being worked on" or "fixed" on their portal incident
    (REQ-PRB-075), never the problem;
  - the problem report source's own fields and names; measures and widgets are lane C's WP-063;
  - not yet: the requester-facing workaround (REQ-PRB-040, waits for lane C's WP-034 portal
    knowledge).
- [x] S3 (D16, D17), on #240:
  - repeat incident rules without AI (REQ-PRB-068, migration 0110): the 15-minute evaluator
    (one open set per rule and key, members capped, a handled set returns only for new
    incidents), the problem module's (not in Essentials), the group told once, the problems
    list's "Repeated incidents" card, Admin › Incidents › Repeated incidents (locked through
    the shared featureState for licence managers outside the plan);
  - D17: every problem operation in the public API (a contract test); the mobile app itself
    stays a cross-lane question;
  - en/ar/ur for every new screen; Arabic e2e with axe for the causing problem, the rules and
    the list at 390 px;
  - not yet: the rules screen and REQ-PRB-022's admin area on lane C's settings layout (#258).

### [x] WP-044b — Problems: analysis, links, known errors, tasks, closure (lane A, 2026-11-05; 5 sessions; #222)
- **Plan:** ~/Desktop/wp-044-plan.md (D8..D12). The branch starts from #211's head; main is
  merged in once #211 lands. Migration 0078 (already allotted in the WP-044 numbers).
- [x] Session 1 (#222, 0078): analysis, evidence and impact (REQ-PRB-030, -032, -033).
  - Root cause and symptoms on problems (rich text, sanitised; each save is one history entry).
    Changing them needs `problems.edit_analysis`.
  - Reading the root cause needs `problems.view_root_cause` (D-140 Q7). Without it:
    - the record says `root_cause_hidden`;
    - the history leaves the change out;
    - the console shows it locked, never empty.

    Technicians hold both rights for their groups' problems, and admins can widen them. Search
    and notifications never carried the root cause.
  - Who last changed each field, and when (from the field history).
  - Confirming the cause (`confirm_root_cause`, standard and guided) needs a root cause written.
  - `GET /problems/{id}/impact` counts over the caused incidents the reader may see:
    - open, by priority and site, people, worklog time;
    - total time open;
    - an 8-week trend;
    - `partial` when some incidents are left out.
  - `GET /problems/{id}/evidence`: the caused incidents by report time. Changes, releases and
    other problems on the same items are named as not yet available, never faked.
  - Console: overview, analysis and evidence tabs, live on the record channel; labels in en, ar
    and ur.
  - Not yet (recorded):
    - impact by service and CI, and the evidence from changes, releases and the same items,
      wait for WP-045, lane C's releases and lane B's CMDB;
    - cost waits for worklog costs (D-047);
    - copying the analysis with a problem (REQ-PRB-015) comes with S3's known errors.
- [ ] S2 links and merge (in progress, 0104):
  - done:
    - merge with undo: `merged` status, incidents move, undo leaves since-moved ones and names
      them;
    - unlinking incidents, one at a time or in bulk (`unlink_problem`);
    - related problems through the generic link;
    - the `merged_into` / `merged_from` relations;
    - console: unlink buttons, related problems, a Merge into dialog, a merged banner with undo.
  - Not yet (recorded):
    - `fixed_by` (to changes) and `released_in` (to releases) stay hidden until those types
      register (WP-045, lane C's releases);
    - an announcement from a problem waits for lane C's WP-062b: `POST /announcements` takes
      `source: {type, id}`, and the console prefills the title (agreed, rule 8).
  - **Gap on record (D-140 Applied):** the generic link delete could remove an incident's cause
    with problem edit alone (since WP-044a). The fix (409 `link_has_own_route`) ships as its own
    small PR from main after #211 lands; it is not held for this WP.
- [x] S3 known errors (0078 extended, still unmerged):
  - The workaround, under `problems.edit_solution`. Incident technicians see it.
  - The known error flag, under `problems.mark_known_error`:
    - marking needs a workaround or root cause written (422 names both);
    - removing needs a reason;
    - both are in history.

    The menu has one action that flips in place.
  - Resolving a known error retires it, in the same save and history entry.
  - Every linked incident shows the marker, live. The incident listens on its problem's
    channel.
  - The known error database:
    - `GET /problems/known-errors` and the console page;
    - it searches subject, symptoms and workaround, never the root cause;
    - retired ones are marked, and it updates live.
  - Suggestions in the incident's editors: "apply the workaround" links the incident to the
    problem and inserts the workaround at the caret, without sending.
  - Problems join the record-facts port, so knowledge works for them: article links
    (REQ-PRB-035) and "save the resolution as knowledge" (REQ-PRB-041).
  - 0078's downgrade refuses while any tenant has data.
  - Fixed on the way: incident links to a problem opened `/incidents/<id>` (since WP-044a).
  - Not yet (recorded):
    - Publishing the workaround as a technician article that follows the problem (REQ-PRB-039).
      Lane C agreed the shape: from-record `part: workaround`, a facts-port `workaround_of`,
      staff-only, and a work_items event for the review task. It lands in their WP-060, or
      sooner if I send the port change.
    - Portal known issues (REQ-PRB-040) and withdrawing them on retirement (REQ-PRB-042 AC2,
      AC3) wait for lane C's WP-034 portal knowledge.
    - Recording whether a suggestion was used (REQ-PRB-038).
- [x] S4 work on the problem (0078 extended):
  - The review (REQ-PRB-053): summary, lessons and actions. Closing needs the summary for major
    problems and the priorities in `review_required_priorities` (P1 by default, D-140 Q4); the
    close action lists it as missing.
  - Approvals on problems through the WP-030 engine:
    - `POST /problems/{id}/approvals` asks named people (`problems.approve`);
    - the engine's list, inbox and decision routes serve problems, with no withdrawal;
    - a decision sets the approval status, never the problem's status;
    - an approved `accept_without_fix` sets `accepted_at` and a review date 90 days ahead
      (REQ-PRB-050).
  - Messages (REQ-PRB-052):
    - recipients by set (followers, the linked incidents' technicians or requesters, visible
      incidents only);
    - one message to the requesters, sent as a reply on each linked incident, with the problem's
      history naming them.
  - Console:
    - the review section;
    - Ask for approval and the approvals list with decisions;
    - Message the affected requesters.
  - Not yet (recorded):
    - The tasks, worklogs and conversation tabs on the problem page are 044c S1's record page
      (the engine routes already serve problems).
    - Stopping worklogs on closed problems (REQ-PRB-051).
    - The admin control for `review_required_priorities` (API only for now).
    - A "due for review" view for accepted known errors (044c's views).
- [x] S5 closure and follow-up:
  - Pending approvals block closing (409 `approval_pending`, REQ-PRB-054).
  - Follow-up on linked incidents (REQ-PRB-055, D-140 Q1):
    - `GET /problems/{id}/follow-up` lists the open linked incidents the technician may see;
    - `POST` resolves the chosen ones (unticked ones stay) through the incidents' own bulk
      resolve job, so each one's transition and closure rules apply;
    - each gets the resolution, the workaround or both, lands in resolved for its requester to
      confirm, and its history names the problem.
  - Console: a follow-up dialog, ticked by default, with the bulk drawer showing progress and
    results live.
  - e2e (problems.spec.ts):
    - the analysis tab, written in place and live;
    - a linked incident moving the impact and evidence;
    - a known error showing live on its incident and found in the database.
  - Not yet (recorded):
    - Close conditions on linked changes and releases (REQ-PRB-054) wait for those types.
    - Problem-specific closure codes (REQ-PRB-056) use the shared closure code list for now.
    - The tenant defaults for the follow-up (notify, copy as a note) beyond Q1's resolve.

### [x] WP-045a — Changes on the stage engine, backend (lane A, 2026-11-09; #299, merged 2026-11-10)
- Plan: ~/Desktop/wp-045-plan.md, D1 to D7; file 05, REQ-CHG-002 to -039 (V1). Log:
  docs/progress-log/2026-11-09-wp-045a-changes-backend-lane-a.md.
- The change type on the stage engine (Appendix A stages, statuses and paths; custom fields
  0099; type and reason lists 0101, 0102); types bound to models, standard changes pre-approved;
  five default templates; `ChangeGuard`; roles with segregation of duties (0103); creating from
  another record (0115), copy and retrospective changes; backout plans required before approval.
- Left to later packages: the change manager role (REQ-CHG-038), CIs and services (CMDB), CAB
  and risk (045b), calendar and freeze (045c), the screens (UI pass 3, D-147).

### [~] WP-045b — Changes: risk, advisory boards, approvals, re-approval (lane A, 2026-11-10; 4 sessions; backend; PR after #299)
- **Plan:** ~/Desktop/wp-045-plan.md D8-D11, approved by the coordinator. Migrations 0116-0118.
  Haider's decisions of 2026-11-10 (SoD default, optional members, sending back) and D-144.
- **S1 risk (0116):** levels low to very high; a scored questionnaire per template (Appendix A by
  default, versioned); rules may raise it; a person's override always needs a reason.
- **S2 advisory boards (0117):** `/api/v1/change-boards`, with two seeded boards per tenant
  (default, emergency) and no members. An admin's board needs at least one member, and the
  default board can't be removed. Each board has a mapping (types, risk levels, sites,
  templates), an order and a rule (any, all, majority, majority with the chair). Tenant
  isolation is tested for both tables.
- **S3 approvals:**
  - a level may name the mapped board or a specific one; the rows record which board and why;
  - a board with no members goes to the approval administrators (`board_has_no_members`);
  - strict segregation of duties is a tenant setting (audited);
  - a submit-time preview names who is left out;
  - every fallback is audited (`change.approval_rerouted`);
  - admin guide: docs/guides/change-approvals.md.
- **S4 re-approval (0118):**
  - each approved stage's window, risk and plans are kept; `changes-since` lists, field by
    field, what changed since approval;
  - the tenant policy (restart, notify or ignore, with a tolerance) decides;
  - a restart sends the change back to the stage's raising status by an audited system move,
    with a warning preview first;
  - optional members' votes are advisory and never counted;
  - the emergency override (D-144) needs a permission and a reason, is audited, and makes the
    review mandatory;
  - notices are recorded in the outbox for WP-056.
- **Not yet:**
  - sending the notices (WP-056);
  - the chair's tie-break (lane C's WP-048b S2 wires `chair=`);
  - CIs and services in the snapshot (with the CMDB);
  - the screens (UI pass 3 templates).

### [x] Change screens — taken forward from WP-045d D19 (lane A, 2026-11-11; the coordinator; 4 sessions, 2 PRs)
- **PR 1 (S1+S2, no migration, #372, merged):** the changes list on template C (path, stage, status, the
  emergency flag, a Pending approval view); a new change on template B (prefilled when raised
  from another record), opening on its risk questionnaire; the record on template A (stage rail
  and moves, properties, details with a risk override that says why, the questionnaire, roles,
  plans, schedule and downtime read-only, history). The staged parts' hooks by type
  (`api-client/staged.ts`) and one move dialog for staged types (`pages/staged`, lane C's split).
- **PR 2 (S3+S4, no migration):**
  - the Approvals tab: each approval's board and why, advisory votes, the administrators'
    fallback, decisions with If-Match, and what changed since approval;
  - the move that raises a stage shows who would approve and who is left out (the preview now
    names them);
  - a new risk that sends approved stages back says so before saving;
  - the emergency override (D-144), only on a change sent back (`sent_back` on its details);
  - a stage's outcome on the Schedule tab;
  - change advisory boards on template E (`/admin/change-boards`, `changes.manage_boards` or
    `settings.manage`), whose people come named;
  - QA flow 4 end to end in Playwright, and walked move by move over the API.
  - **Fix:** a move says where it lands (`lands_in`), so a move that closes a change after
    an automatic advance ("Review complete") asks for the closure code. Before, a change
    could not be closed from the console.
  - Lane B gives the blocking review (D-149).
- **Not yet:**
  - risk and type columns on the list (not in the list API);
  - conversation and attachments on the record;
  - labels for questions an admin adds to a template's questionnaire (only Appendix A's are
    labelled);
  - editing schedules and downtime (WP-045c);
  - a "failed" outcome's issues text (the server asks for it; the select has no field for it
    yet).

### [~] WP-045c — Changes: windows, conflicts, calendar (lane A, 2026-11-11; 3 sessions; ADR-042; migration 0132; D-156 held)
- **S1 (backend, 0132):**
  - freeze and maintenance windows, `/api/v1/change-windows`, with block/warn, a weekly repeat
    and a site/group/service/CI scope;
  - one pure conflict check (freeze, outside maintenance, overlapping changes in the same group
    or at the same site);
  - a guard on every save of a change's implementation window or planned downtime
    (409 `change_window_blocked`);
  - `GET /changes/{id}/conflicts`;
  - the freeze override (`POST /changes/{id}/freeze-override`: `changes.override_freeze` at the
    change's scope, a reason, audited, in history);
  - `changes.manage_windows` (the change manager and admins);
  - live via `work_items.change_windows_changed`.
  - Defaults per D-156 (held): a freeze blocks, a maintenance window warns, weekly repeat only.
  - Lane B gives the blocking review.
- **S2 (built; its PR opens after #376):**
  - the record's Schedule tab, with the editable implementation window and downtimes and a live
    conflicts panel;
  - the override dialog, which passes only the freezes named, then retries the save;
  - "announce" for a planned downtime, which makes an announcement draft.
- **S3 (built; its PR opens after S2):**
  - `GET /change-calendar`, and the calendar at /changes/calendar: month, week, day and agenda;
    the freeze and maintenance layers; "only mine"; zone days; drag to reschedule with the
    re-approval warning and the freeze guard;
  - the windows admin at /admin/change-windows (template E).
- **Not yet:**
  - a pixel-time grid in the week and day views (entries are listed by day);
  - CI and service layers (with the CMDB);
  - full recurrence rules (D-156 (c)).

### [~] WP-045d — Changes: the rest (lane A, 2026-11-11; 4 sessions; migrations 0133, 0137; REQ-CHG-088..117)
- **S1 (0133, #378):** tasks per stage, the post-implementation review and its date, closure
  codes and rules per stage, closing waits for child changes and releases, closed changes locked
  (REQ-CHG-088, 090-097). Lane B reviewed the lock.
- **S2:** the change list, the record and bulk work:
  - REQ-CHG-098: type and risk columns; views for the CAB, in implementation now, emergency and
    due for review.
  - REQ-CHG-100: the change's conversation and attachments on its record.
  - REQ-CHG-101: bulk assign (D-154a: the owner must be in the group), take and close, through
    the shared bulk dialog. Each change follows its own life cycle, and skips say why.
  - REQ-CHG-102: the CAB pack print view, with the conflict list.
  - **D-156 (Haider, 2026-11-11; migration 0137, lane B blocks):**
    - change replies are e-mailed to the requester; notes never are;
    - monthly windows ("first Sunday", on the tenant's local days); repeat_weekly is kept in
      step for one release;
    - a tenant setting makes outside-maintenance block (off by default), on the windows page,
      audited;
    - an emergency change in a blocking freeze is saved and marked, never refused. Its work
      starts only once its emergency CAB passed the freeze (an approval with a reason, which
      stamps it, is audited and shows in history) or the change manager overrode it. Normal
      and standard changes are unchanged.
  - **Open under REQ-CHG-101:** bulk edit fields, add to a CAB agenda, cancel and delete.
    - Cancel and delete need the `work_item_bulk_jobs` action_code check widened, which is a
      migration.
    - All four come with lane A's next migration WP (WP-045d S3/S4 or WP-046a), with DB tests;
      no migration slot is taken for the check alone (coordinator, 2026-11-11).
    - Until then the change list doesn't offer them at all.
- **S3:** change notifications and reminders (REQ-CHG-103..107). No e-mail reply threading
  unless Haider says yes.
  - REQ-CHG-104: the ChangeNotifications source with the Appendix A defaults. It replaces the
    change reply-only source and delegates replies to it (#359).
  - REQ-CHG-103: a per-status rule ("entered a status", off by default) with a status picker on
    the rules screen. Holders are resolved when it is sent.
  - Access (lane B): an approver without `changes.view` is told through their live approval
    (the public side and their own link); a decided approval gives nothing. Requesters see only
    their own view.
  - REQ-CHG-105, -091: a reminder sweep. Each kind is claimed once in `processed_events`, a
    moved window reminds again, an old claim is never sent late, and cancelled changes are
    never reminded.
  - REQ-CHG-106: lane C's Workflows tab (#379).
  - REQ-CHG-107: business rules on changes work (tested). Changes are an SLA type with no
    default targets, since Appendix A sets none (nothing seeded). Escalations, the trash rule
    and the safety net work as for the other types. The change header shows its due time, and
    the SLA policies tab offers every SLA type (incidents, requests, problems, changes).
  - **Open:**
    - the "health check regression" default waits for health checks (REQ-CHG-086, MonetX);
    - the testing owner is not a change role yet, so it is not a recipient;
    - ~~the portal has no change page~~: done in S4a.
- **S4** (three PRs; REQ-CHG-109, 110, 116, 117):
  - **S4a, the portal and counters (REQ-CHG-109, -117; no migration; lane B blocks the portal
    access and approvals):**
    - `/portal/changes`: list, the forms offered to requesters, raise (Idempotency-Key, staff
      fields refused), one change with its stage, status and planned window (the
      implementation's schedule), the public conversation and a reply. Plans, risk, approvals
      detail, outcome and private notes are not in these responses (AC2). Same reach rules as
      the portal's incidents and requests.
    - Portal pages: My changes, a change's page, Raise a change; nav entry behind `change`.
    - Live: the requester channel hears a change's stage and status, and the implementation's
      schedule (another stage's schedule says nothing there).
    - Approvals: a requester-only approver decides a change in the portal's approvals, through
      the change's own route (AC3). Bulk approve stays with service requests (D-143). The
      console's approvals drawer lists change approvals too.
    - Notices: change notices link to the portal change page, approval notices to the portal's
      approvals (the change page is its requester's only).
    - Counters (REQ-CHG-117): "waiting for my approval" and "starting today" on changes only.
    - **Open:** a requester-only approver sees only the number and title in the portal
      approvals (no read-only summary page); tenant-own status codes show through the label
      fallback.
  - **S4b:** the mobile API audit and the push payload and deep-link format (REQ-CHG-110).
  - **S4c:** change report fields, measures, dashboard and drill-down (REQ-CHG-116; lane C
    reviews).

### [ ] WP-030 — Service requests and the approval engine (lane A, 2026-11-04; 3 sessions; #182)

### [~] WP-046a — Incidents V1 (lane A, 2026-11-11; 7 sessions, one migration each; 42 REQs)
- **S1 PR 1 (0141; REQ-INC-040, 073..076):**
  - Task details: type, scheduled and actual start and end (an end before its start is
    refused), estimate, percent done, extra cost, a reminder before the scheduled start.
  - The extra cost is shown only to those who may edit the record, never to requesters, the
    portal or a task-only owner. **S3 decides task and worklog cost visibility together.** A new
    right would go to Haider through the coordinator.
  - Dependencies: same record only, at most 20, loops refused. Starting or completing a task
    whose predecessor is open is refused with a 409 naming it; a per-type setting turns this
    into a warning. Tasks show "waits for ..." live.
  - Task templates per type (one task or a set of up to 20; a disabled one is not offered),
    kept under Admin › Incidents › Task templates.
  - A record template's tasks, each with an optional condition (a list filter), are added when
    the record is made, recorded as the template's.
  - `GET /my-tasks` on every type, each record through its own view rule, due first, overdue
    marked; a console page with a nav entry.
  - The migration also widens the link kind check (`caused_by_change`) and the bulk action
    check (`cancel`, `delete`). Their enum values and use come in PR 2.
- **S1 PR 2 (no migration):**
  - Task notifications: a task given to you, its reminder before the scheduled start, and
    overdue. A sweep claims each once; a moved time or an unseen record says nothing.
  - Change bulk cancel (one reason) and move to trash (REQ-CHG-101), on the change list's bulk
    bar.
  - add_child refuses any holding loop through lane C's `release_links.holds`.
  - **Built for R1 (2026-12-09, lane A):** REQ-CHG-015, a change's custom fields per stage.
    - "Required to leave" is checked when the plan is sent for approval.
    - `read_only_from` covers this stage and every later one.
    - Stage read-only fields reach `read_only_fields`, and the server still refuses them.
    - Admin › Change fields has the custom fields and a field-rules-by-stage grid; the change
      page shows custom fields by stage.
    - Post-R1: a generic template designer for changes.
    - Log: progress-log/2026-12-09-chg-015-stage-fields-lane-a.md.
  - **Built for R1 (2026-12-09, lane A):** REQ-CHG-016 planned and actual times per stage.
    - The implementation's actual start comes from its work-start status, not from landing in
      "scheduled".
    - Actual times are corrected with a reason and If-Match; history and the audit log
      (`change.actual_time_corrected`) keep it.
    - Log: progress-log/2026-12-09-chg-016-stage-times-lane-a.md.
  - **Built for R1 (2026-12-09, lane A, PR 2 of the R1 bundle):** "time per stage" (REQ-CHG-116):
    each stage's first visit from the stage field's history, eight measures, and two built-in
    reports.
  - **Post-R1 (lane A; the coordinator, 2026-12-09):**
    - "Changes that caused incidents" (REQ-CHG-116 = REQ-CHG-083 AC3). #396's type fields are on
      main and the `caused_by_change` CHECK is widened (0141). What it still needs:
      REQ-CHG-083's suggest/accept flow (nothing creates the links yet), and a grant migration so
      `supportx_report` may read `work_item_links`.
    - "Incidents linked per problem" as a report field (REQ-PRB-073): the same grant migration.
    - REQ-CHG-082 AC3: the impact summary saved at CAB review (a new table). Also "add affected
      services in one step" and sites in the change impact (both cmdb changes, lane B's code).
    - REQ-CHG-116 "approval time per level" (approvals as a report entity: WP-061a/WP-063) and
      "budget versus cost" (WP-054).
    - Time per stage on very large tenants (lane C, #851): sixteen correlated history lookups per
      change across the eight measures; a projection (as ADR-056's report views) if it is slow.
- **S2 (0144; REQ-INC-040, -077, -078, -080, -082; #407):**
  - Checklists: typed or from the library, several per record. A tick records who and when.
    Unticked items are open work, completed by the system on close.
  - Record templates add their checklists when their condition matches.
  - The library has a read-only CSV import (5 MB, 5,000 rows, 40 columns; bad rows listed).
  - A list past `checklist_item_max` (Admin › Incidents › Closing) is refused whole.
  - All files: the record's own, its replies' and notes', listed in one tab and downloadable as
    one zip. Lane B's rules apply: each file checked again, left-out files named in
    `manifest.txt`, two downloads per person at once, 200 files and 500 MB, audited.
  - Personal reminders: on the record and in the header drawer, the owner's only, alerted once
    by a sweep, live on the personal channel.
  - `work_items.part.changed` v3 adds the `checklist`, `reminder` and `timer` parts (`timer`
    reserved for S3).
- **S5a (0154; REQ-INC-041, -042; reply and resolution templates):**
  - A template is a reply (the composer) or a resolution (the resolution editor), with an
    optional subject and its text in en, ar and ur.
  - Personal templates are their owner's only, administrators included. Shared ones need the
    type's settings right to write and may be limited to groups.
  - Variables come from the one notification catalogue; an unknown one is refused on save.
    Filling happens on the server: values go in escaped, an empty one reads "not set", and the
    result is sanitised again.
  - The language is the screen's choice, then the requester's, then the tenant's default, then
    any the template has.
  - Resolution templates of the record's category come first.
  - Migration 0154 keeps each old text under its tenant's default language. The downgrade is
    refused once anything new is used.
  - The shared editor's template menu awaits an optional `fill()` (lane C's conditions). The
    composer and move dialog fill on the record's own route prefix (incidents, requests).
  - **Still open:** problems' and changes' move dialogs offer no resolution templates yet.
    S5b is the form designer and rules, S5c copy, quick create and server drafts.
- **S5b (0155; REQ-INC-036, -037; form designer and form rules):**
  - Migration 0155 adds `work_item_templates.layout` and `form_rules` (expand only).
  - Layouts: sections with names in en, ar and ur, one or two columns, collapsible (optionally
    starting closed), and labels above or beside. Requesters get their own layout or the
    technician one. A field no section names goes at the end, so a new custom field is never
    lost.
  - Form rules: show, hide (optionally keeping the value), require, lock or set, on a condition.
    Conditions are a bounded part of the filter DSL: eq, ne, in, not_in, is_null and
    is_not_null, with and/or nesting at most 3 deep and at most 20 conditions.
  - The Python and TypeScript evaluators run the same vectors
    (`docs/architecture/form-rule-vectors.json`, AC3).
  - The server enforces the rules on every create and edit, from the console, portal, e-mail
    or API:
    - a rule's `required` is the same field error as the browser's (AC1);
    - a hidden field is cleared, through history, unless the rule keeps it (AC2);
    - a locked field changed by hand is `field_locked`;
    - a rule's value fills an empty field.
    - On an edit, a field is required only when the edit newly requires it or empties it
      (D-086).
  - The portal gets only the rules and sections over the requester's own fields (036 AC2).
  - The designer in Admin › Incidents › Templates is keyboard-first: every move is a button or
    a choice. It previews the technician and requester forms in both reading directions
    (036 AC3) and links to making a new custom field.
  - **Still open:**
    - drag to reorder (keyboard moves for V1, plan answer 3);
    - the portal form draws only subject and description today, so requester sections take
      effect there once it shows more fields;
    - rules over assignment fields don't run on the assign route;
    - a rule (or a template setting) that requires a field requesters can't fill blocks portal
      creates from that template, as base template settings already do. Follow-up (lane B): a
      save-time check on for_requesters templates that refuses or warns when a rule requires,
      sets or hides a field requesters can't fill;
    - designer keyboard polish (lane C, non-blocking): keep focus after a move, a remove or at
      a list's end, and announce moves to screen readers.
- **S3 PR 1 (0147; REQ-INC-068, -069, -070; D-164):**
  - Worklogs are billable or not, and take their owner's cost per hour when the time started
    (lane B's `cost_rate`, #427; a snapshot, never rewritten). Other-cost lines are in the base
    currency, or another currency with the rate entered (D-164: no automatic rates).
  - Totals: billable and non-billable time, technician, other and total cost.
  - `<type>.view_costs` (D-164) gates every cost on incidents, requests, problems, changes and
    releases, a task's extra cost included: the service desk manager everywhere, the change
    manager on changes, the release manager on releases. Without it the API hides them.
  - Closure settings: no time on closed records (409), count non-working hours, timer
    auto-start (off by default).
  - Personal timers: one per person per record, on the server; stop prefills a worklog; resolve,
    close or cancel turns running timers into drafts that count once their owner confirms them;
    auto-start once for the record's technician. Live on the personal channel only.
- **S3 PR 2 (no migration; REQ-INC-071; #432):** time analysis per status, group and
  technician, open and paused, on the record's calendar; the incident's Time tab.
- **S4a (0152; REQ-INC-049 AC1-AC3; ADR-049 with Amendment 1):**
  - `work_item_lifecycle_versions`: each life cycle's versions (draft, published, retired), for
    action-based and staged types. The data step makes every life cycle version 1, published,
    and gives every record and staged transition version 1, once per tenant, records in
    batches. The downgrade refuses once anything is beyond version 1.
  - A record runs on its own version: the catalogue loads every runnable version, and a new
    record starts on the latest published one. Publishing never changes a record made before.
  - Versions over HTTP (`/settings/lifecycles/{lifecycle}/...`): start a draft (a copy), replace
    its moves (saved with its problems, each naming what to fix), publish only without
    problems, throw it away, retire a version new records no longer start on. If-Match on the
    type's settings version, audited, live.
  - A move gains, per version, an extra right and fields needed first; the offer lists them and
    the move refuses (403 naming the right; 422 `required_for_move`).
  - Who may run a move stays WP-029's transition settings, **version-wide** (Amendment 1),
    hardened to ADR-049 §5: one function for the offer and the move, facts read after If-Match,
    a 403 `transition_condition_not_met` with only its kind, fail closed, roles and groups
    checked within the tenant at save, run-as identities limited like people. One test per rule.
  - Admin › Incidents › Life cycle and Admin › Service requests (template E): versions, the
    draft's moves as a table, problems in words, publish saying existing records stay on their
    version. Guide: docs/guides/life-cycle-versions.md.
  - **Not yet (S4b, no migration):** the canvas designer on packages/flow (AC4), migrating
    records to a newer version (§7), staged types' version editing (§8; they keep version 1),
    and problems' settings page (none exists yet; the API serves problems already).
- **S5c part 1 (no migration; REQ-INC-018 quick create):**
  - Incidents list › Quick create: subject, requester and an optional priority (with its
    reason), without leaving the list.
  - It is the same create as the full form: the default template's starting values go with it
    and the server applies its rules. A field they need that the dialog lacks is named, with
    "Open the full form" (template and requester carried over; AC2).
  - The list updates live (AC1).
  - **Next:** server drafts (REQ-INC-019) wait for WP-057 S3's field encryption, as approved;
    today's drafts are kept in the tab (sessionStorage).
- **S5c part 2 (0156; REQ-INC-033 copy N times):**
  - Incident › More › Copy: how many (up to the type's limit), and whether its tasks and
    attachments come. Each copy is a new record through the same create (the template's rules
    apply), its subject "Copy 2 of: …", its history naming the original. Conversations,
    worklogs, history, approvals and the assigned person never come (AC2).
  - Attachments come as new files, each encrypted under its own ID and linked to the copy; the
    description's images point at the copy's own files. Files that cannot be opened now
    (scanning, infected, too large, blocked) stay behind, are listed, and their images are
    removed. One record the actor may not use refuses the whole call (404, nothing written);
    200 file pairs and 100 MB per call; each copy audited as `file.copied` (lane B's rules).
    25 MB x 2 copies in about 2 s locally.
  - Admin › Incidents › Closing › Copies at once: 1 to 100, 20 by default (AC3); a refusal says
    the limit at the count.
  - Migration 0156: `work_item_type_settings.copy_limit` and the `copy` file source; the
    downgrade refuses while a tenant holds a copied file or a changed limit (rule 5h).
- **S6 channels (0159; REQ-INC-025, -026, -066, -015; lane B blocked the mail parts):**
  - Commands at the top of a mail (`priority = p1`, REQ-INC-025): off by default per incident
    type, for the fields it allows; only when the mailbox's trusted server vouched for the
    sender in its Authentication-Results (lane B's parser: topmost trusted header only, one
    From, DMARC or SPF with aligned DKIM, any doubt not verified; Microsoft 365's unnamed result
    only with a Graph switch). Each line goes through the API's own edit or assignment as the
    sender, with no new right (coordinator); the rights are checked before any name is looked
    up. Failed lines are skipped and the sender told; an unverified sender's commands are set
    aside, and the history and the mail ledger say so.
  - Block rules (REQ-INC-026): sender, domain, or plain text in the subject or body (never a
    pattern). Blocked mail creates nothing and waits in the review queue, its copy kept for the
    mailbox's quarantine days (14 by default), then removed; an admin's release lets it through.
  - People kept informed (REQ-INC-066): up to 20 addresses on an incident get its public
    replies, never its notes; the first mail's Cc join them (setting, on) only from a sender
    the mailbox's server vouched for (lane B: a forged From must not copy replies to its Cc; the
    history says when Cc were set aside), never our own addresses or the requester's. Each mail has a stop link: a page that asks first, a single-use
    token whose hash alone is kept, expiring at min(closed + 30 d, 180 d, mail retention).
    Replies from those addresses stay held for review as other non-requester replies
    (coordinator, 2026-11-13; for Haider if AC needs them recorded). Editing the list from the
    portal is a follow-up.
  - REQ-INC-015: the requester's assets were already offered first (AC2); the asset's own
    history for later links and unlinks is lane B's #487 (AC3). Configuration items wait for
    CMDB (WP-053).
  - Migration 0159: `mail_block_rules`, `work_item_notify_links`, the `blocked` outcome,
    the mailbox's trusted servers and quarantine days, the type's mail settings and
    `work_items.notify_emails`; the downgrade refuses while any tenant uses them (rule 5h).
- **S5c part 3, kept drafts on the server (0160; REQ-INC-019; lane B blocked, lane C the UI):**
  - The new-incident form is kept on the server as well as in the tab: sealed with the tenant's
    field key (ADR-050, `field.work_items.draft`, bound to its row), one per person and form,
    saved 3 s after typing pauses (60 saves a minute at most). Only its author ever gets it back
    (404 for everyone else, admins too); only known forms (`incident-new`), plain values only,
    64 KB at most; restored values go through the create's own checks.
  - A quiet note above the first field offers it back (Restore, Discard); restoring over typing
    asks first; one that cannot be read offers Discard only; no key on the installation shows
    nothing and is tried again later.
  - It goes when the incident is saved (the sender's own), when discarded, when its owner is
    deactivated or erased, and after 30 days. No audit (personal and unsent).
  - Migration 0160: `work_item_drafts`; the downgrade refuses while any tenant holds a draft.
- **S7 slice a, field access per role (0162; ADR-047; REQ-WI-016, REQ-ADM-026; lane B blocks):**
  - Rules: one per role, record type and field (read_only, masked or hidden), versioned, soft
    removed, at most 2,000 per tenant; `/field-access` (catalogue, rules, effective view) with
    `roles.view` / `roles.manage`; every change audited with the mode before and after.
  - Compiled into the cached subject (`Subject.field_access`): the clearest mode of the person's
    roles wins (own, through active groups, or their type's default); a change reaches the next
    request (after-commit bump plus the authz consumer); holders' screens refetch (realtime).
  - Licence: `field_access` (Professional) for adding and changing; viewing, removing and
    applying never depend on it (lane C owns licensing, lane B reviewed).
  - Custom fields gain `personal_data` and `sensitive` marks (no rule of their own; erasure,
    export, view log and encryption use them: D-171, WP-057 S3b); the per-type
    `custom_text_rebuilding_since` marker for slice b's search.
  - Not yet enforced on reads or writes: slice b (redaction, write checks, search, live
    renaming, built-in fields), then slice c (the editor), and lane C's analytics slice.
- **S7 slice b1, field access enforced on reads and writes (no migration; ADR-047; lane B blocks):**
  - A record, a list page, search and duplicates: a hidden or masked field comes back null and is
    named in `hidden_fields` / `masked_fields`; custom values are left out (REQ-WI-016 AC1).
  - History: hidden changes left out, masked ones keep the line without values.
  - A withheld field cannot be filtered or sorted on (AC2; the shared list dependency gains an
    opt-in `exclude_for`) and is not offered in list-fields; reports, dashboards and exports
    (the work item report source) cannot name one.
  - A person's change of a read-only field is refused (403 `field_read_only`, AC3) on edit, on
    create and per item in bulk; a value sent back unchanged passes; a service identity's
    writes (workflows, connectors) are system writes (`Subject.person`).
  - Built-in fields an admin may restrict: impact details, and the problem's analysis and review
    texts; the root cause's own gate (view_root_cause) applies after the role rules.
  - b2 (#509) and slice c follow below.
- **S7 slice b2, field access everywhere else (no migration; ADR-047; lane B blocks):**
  - Search fails closed: a restricted custom field stays out of the search text; when a field's
    rules change, its type is marked and rebuilt in the background, and meanwhile search
    ignores custom text for everyone (a match must hold in the subject and description alone).
  - Live signals and 409s name a restricted field only as "restricted" (shared channels cannot
    differ per viewer; screens refetch and get what they may see).
  - Business rules, triggers, workflows (shown on the step, publishing refused) and templates'
    defaults cannot name a field their author does not see in clear (422 field_not_permitted).
  - Tests: nothing restricted reaches the AI gateway; no notification or template variable
    names a restrictable field (guard).
  - Next: lane C's open_custom and view-log seams when their signatures exist.
- **Analytics slice, field access in reports (no migration; ADR-047 §5; lane C; lane B blocks):**
  - The reporting source names the fields it withheld (`ReportingSource.withheld`, filled by the
    work item source). A report that names one (filter, groupings, columns or sort) is refused
    as `field_not_permitted` (403), never as an unknown field, never with values. This covers
    runs, dashboards, exports and scheduled files.
  - A dashboard widget refused this way (or by `measure_not_permitted`) shows "Not available to
    you", not "could not be loaded".
  - A schedule whose owner may no longer see a field it uses pauses as `field_not_permitted`
    before any file is made. A recipient who may not see one gets no file; the others do
    (counted in `last_failed`).
  - [x] Follow-up (coordinator, 2026-11-14): one notice per run to the owner. Recipients left
    out are skipped, not failed. `analytics.report_schedule.recipients_skipped` v1 carries IDs,
    the entity, the run time and the field codes. `report_schedule.recipients_skipped` is a
    STATUS notification, required, owner only, in-app and e-mail, with the fields named in the
    owner's language. Shape from lane A; no migration.
- **S7 slice c, the field access editor and what records show (no migration; ADR-047; lane C
  reviews the UI):**
  - Admin › Roles: a saved role has a Field access tab beside its permissions. Per record type,
    each rule-able field has a mode (No rule, Read only, Masked, Hidden) that saves at once (no
    Save on that tab); a stale row reloads with a notice; a lapsed plan keeps the rules and only
    allows removing them. "Who sees this" opens a modal with people per mode.
  - Records and lists say when a field is withheld: "Not shown to you" or "Masked"
    (`RestrictedValue` in packages/ui; a restricted row is never under Add details and never
    edits). Read-only fields (`read_only_fields`, #510) have no editor.
  - Live: an `access.changed` message refetches every active query, so an open record shows a
    field just hidden with no refresh (e2e `field-access.spec.ts`). The Visual matrix gains the
    tab and the modal. Admin guide: `docs/guides/field-access.md`.
  - Also #510: a record handed out of reach (D-053) came back unredacted; fixed, with a guard
    that a record view is built only where it is redacted.

### [x] WP-046b — Incidents V1, file 01 §13-23 (lane A, 2026-11-14; 5 sessions, one migration each; 31 REQs; all merged by 2026-11-23)

Plan approved by the coordinator 2026-11-14 (order S1, S2, S4, S3, S5). REQ-INC-132 goes to
WP-056, -099 and -135 to WP-059b (lane C builds the AI; lane A adds hooks), -103 with WP-062b,
-149 to its own mobile WP; projects relations (087) later. New rights (edit closed, undo merge,
declare major) default to the tenant admin and service desk manager, grantable, each use audited.

- [x] **S1, approvals and edit controls (0169; #523 merged 2026-11-16):**
  - REQ-INC-083: incidents get the approval engine's routes and an ad-hoc "Ask for approval"
    with a rule (any one, all, a majority); one rejection under "all" rejects; the approval
    status records the outcome, the status never moves; segregation of duties is the engine's;
    approvers are asked in the app and by e-mail with their own one-time link (D-132's path),
    and a named approver gets the incident's public side for it; the technician hears of a
    rejection once the rule has rejected it. `incidents.approve` (technicians, service desk
    managers).
  - REQ-INC-101: `incidents.edit_closed` (service desk managers) opens a closed incident's fields
    in the service (every path), a reason required, each edit audited (field names only); the
    tenant's full lock outranks it, administrators included, and changes only through its own
    route (RecentAuth, audited). Notes and replies are not field edits; reopening is its own move.
  - REQ-INC-124: a reason on any edit, kept in history; the fields the tenant names need one.
  - REQ-INC-102: first-contact resolution suggested at the first resolution (creator, never
    reassigned, within the tenant's minutes), confirmed or changed by the technician.
  - Console: Approvals tab and the ask dialog, the "Why" box on closed or named fields, the
    closure settings (reason fields, first-contact minutes, the lock), the first-contact flag.
- [x] **S4, major incidents, announcing and printing (0177; #541 merged 2026-11-18; lane B blocked
  under D-149, lane C after D-175; lane C owns the announcements port and read the UI):**
  - REQ-INC-141: `incidents.declare_major` (tenant admin, service desk managers): declare and end
    with a reason (audited, the reason in the entry's personal part, never in history values);
    the major incident team (a group and named people) is told through the engine; the major
    template applies when set; the marker in the record and lists, a filter field, the open
    major incidents list; settings with If-Match and an audit entry. Similar incidents attach as
    children through a bulk job, each checked as the person (REQ-INC-141 AC2).
  - REQ-INC-129: announce from an incident through announcements' new public port (its own
    rights, scope and audience); the link kept by work_items; one Idempotency-Key per dialog;
    a draft when the actor may not publish; resolving offers to end them, nothing ends by itself.
  - REQ-INC-126: print or save as PDF with chosen sections, read from the reader's own APIs; the
    conversation's server-side `visibility` filter keeps private notes off a public printout.
- [x] **S2, links, merges and conversions (0172; #525 merged 2026-11-18; lane B blocked; lane C
  read the UI):**
  - REQ-INC-086: parent and child incidents, one level, no loops (one parent per child, a parent
    is no child, a child has no children); edit on both; a link never widens access (an unseen
    side is a hidden line).
  - REQ-INC-088, -150: merge with a preview that counts who would newly see the duplicate (staff
    by their own access, the survivor's requesters) and asks to confirm; children move; the
    duplicate's requester follows only within the same department; its conversation shows on the
    survivor by reference, each entry under its own visibility (the portal: public ones, other
    requesters nameless). Undo needs `incidents.undo_merge` (service desk managers; admins hold
    all) and a recent sign-in, audited with both IDs; it is exact or refused.
  - REQ-INC-089: incident to service request and back, never in place: a new record through the
    create path, the old one `converted` (history still verifies); fields carried only with the
    same key and type and no field-access rule, sealed ones sealed again for the new record;
    pending approvals withdrawn; old numbers lead to the new record for readers only (404).
  - REQ-INC-092: a resolved parent resolves the chosen children with its resolution (a bulk job).
  - Seed version 6 tops up the `converted` status for older tenants.
- [x] **S3, views, lists and bulk:** (S3b board and calendar: #559 merged 2026-11-20) S3a done (0178; #549 merged 2026-11-18; lane C blocked
  under D-175); S3b done (cards, board and calendar; 0182; #559 merged 2026-11-20; lane C
  blocked); S3c (split view, peek, in-list edits, chart, bulk merge/link/note/delete) to come.
  - REQ-INC-111 (S3b): table, cards or board per person and view (0182: `layout`,
    `group_by`). A board grouped by status, priority, technician or group; its counts are the
    list's own query (only records you may see) and its columns keep a stable order (every
    status in workflow order, even empty); each column loads its first 25, with "Show more". A
    move runs the real action (the status's transition with its prompts, assign under D-154,
    priority with its reason); a refused move stays and says why. Cards carry the unread cue
    and the row colour, and never a field the reader's role withholds.
  - REQ-INC-112 (S3b): a calendar of the view's incidents by due time, month or week, in your
    zone, by the POST list (sealed filters stay out of URLs); "N more", arrow keys between
    days, and a line counting those with no due time.
  - REQ-INC-107 AC1: star saved views (personal, first in the picker).
  - REQ-INC-115: unread rows (changed by someone else, or a public reply, since you opened the
    record; one never opened only for its assignee) in bold with a dot and a spoken "Unread",
    live; rows coloured by status or priority (a tenant default and a person's own per view),
    the mark darkened until it reads 3:1.
  - D-176: `<type>.share_views` and `<type>.share_views_wide` (team leads: groups they lead;
    releases: the release manager); a shared view naming a field the reader may not see is not
    theirs (checked on every read); sharing on a restricted or sealed field refused; the view
    audit makes existing offending views private (history, events, the owner told, a report).
  - A link opens a view (`?view=open`, `?view=custom:<id>`).
- [x] **S5, requester cancel and edit rules (0184; REQ-INC-148; lane C blocks):** merged (#572, 2026-11-23).
  - Per type: `requester_cancel` off (as today), direct, or ask; `requester_edit_fields`, the
    reporting fields a requester may still change (none by default: read-only apart from
    replying). Staff-only fields can never be listed or edited (domain rule, tested).
  - Direct: the requester's own cancel, with their words, through the life cycle. Ask: one
    waiting ask per record; the assignee decides (with none, whoever may edit it); approving
    runs the ordinary cancel as the decider; declining sends their note as a public reply; the
    requester may withdraw. Events, history, labels en/ar/ur; the portal, the record's strip
    and the admin card.

### [~] Survey engine (lane A, 2026-11-30; work_items, no ADR; SV1-SV3)

The API was agreed with lane C on 2026-11-25. The plan is ~/Extravis/plans/survey-engine-plan-lane-a.md,
approved 2026-11-30 with conditions. Lane C builds the designer (ADM-069 onward) and RPT-018 on its
public API; REQ-INC-103 moves here from WP-046b. D-191: the rating link stays valid while the survey
is open, up to 14 days.

- [~] **SV1, storage and definitions** (migration 0211):
  - **Tables:** seven survey tables, each with RLS and a cross-tenant test.
  - **`/api/v1/surveys/definitions`:** list (status and type filters), create, validate without
    saving, save the draft (If-Match), publish an immutable version, edit a published survey as
    one call, enable and disable (one enabled per type, 409), retire, and preview per language.
  - **Rights:** `surveys.manage` and `surveys.view_results`; every change is audited and live.
  - **Anonymous:** a flag stored per definition (Haider 2026-11-30; it takes effect in SV3).
- [ ] **SV2, sending and answering:** on closure under the ADM-073 rules; invites, mail and the
  portal (PRT-012); a one-click confirm page (GET shows, POST records; single use; D-191's 14
  days); answering anywhere closes the invite everywhere.
- [ ] **SV3, results, the alert, reports and privacy:**
  - the low-rating alert (INC-103), IDs and score only, with a server-checked link to the
    response;
  - results;
  - report sources (no free text);
  - the CSAT figure;
  - erasure (ADR-052 REQUIRED_PORTS);
  - anonymous surveys, tested on every exposure path.

Follow-ups:
- **WP-053 S7a (#647):** switch `external_problems._touches` from `active_user_ids` to lane B's
  `service_account_ids` (#651) once both have landed (lane B's #647 note: a technician deactivated
  since still counts as a person).

### [~] WP-047b — Catalog and portal V1 (lane A, 2026-11-25; 22 REQs, sliced S1-S9)

Plan approved 2026-11-25 (the coordinator): S1 price and charge-back (0205), then S2 forms, S3
audience and views, S4 versions, bundles and limits, S6 portal shell, S5 figures, S7-S9 (S7's
sign-in parts are lane B's, S9's assistant lane C's; lane A builds the portal pages). Surveys
(PRT-012, CAT-030's CSAT) are out of 047b: the survey engine lives in work_items (no new module,
no ADR) as its own small lane A WP after S1, lane C building the designer and survey reports
(ADM-069 onward, RPT-018) on its public API; REQ-INC-103 moves there from WP-046b. CAT-012 stays
with lane C's WP-034.

- [x] **S1, price, estimate and charge-back** (REQ-CAT-020, -021, D-184; REQ-SR-014 AC1, SR-033
  AC2), Professional on the server, migration 0205:
  - **The item:** a price (once, per month or year), an internal cost (staff only), option
    prices on choice questions, and who a fulfilled request charges (the requested-for person's
    department, or a form answer naming a cost centre); base currency only (D-164).
  - **The estimate (D-184):** (price + chosen options) times the quantity, snapshotted at
    submission and when the answers change, from the item as it is then; never on later item
    edits. It shows to `view_costs` and the request's approvers; to requesters (and item prices)
    only with `requesters_see_prices` (off by default).
  - **Charge-back:** fulfilment freezes the department or cost centre and the amount, once
    (`charge_back.charge_basis`: today the estimate, until Haider rules; a tenant setting may
    switch it). The monthly export is a service request report by item, department and month
    (money withheld without `view_costs`, in every report path); items named by ID in files
    and on screen, retired and deleted ones too (lane C's conditions; `supportx_report` reads an
    item's ID and names only).
  - **Rules:** the shared condition DSL gains `lt`, `lte`, `gt`, `gte` (numbers only, a
    mismatched type is false; vectors shared with the browser twin); an automatic rule may read
    `estimated_cost`.
  - Gaps: an organization cost-centre list (lane B's module); the actual cost beside the charged
    amount in the export needs a stored figure (follow-up); what is charged awaits Haider.
- [~] **S2, item forms** (REQ-CAT-011, -010 Essentials; REQ-CAT-009 Professional), migration
  0215, draft (lane C blocks the forms and the gate, lane B reviews lookups and the mail table):
  - **Rules and sections (011):** the form-rule engine moved to `app/shared/form_rules.py` and
    runs on item forms: sections (up to 10) shown or hidden whole, rules over the answers and the
    quantity, enforced in the one answer check every path uses; an answer to a hidden question
    is refused (`not_shown`, AC1); the browser twin runs the shared
    `docs/architecture/item-form-vectors.json` (AC2). Admin: sections and the rule editor.
  - **Repeating rows (010):** a `table` question (1-10 columns, 1-50 rows); more rows refused
    (AC1); a table on the record and in the approval and received notices (AC2), through a new
    notification `TableValue` built under lane B's conditions (escaped, capped, one level deep,
    right to left, "N rows" in subjects and in-app text, never logged).
  - **Lookups (009):** asset (mine or visible), CI, site and department questions, one or up to
    10; each named record checked on the server for the person filling the form (`not_visible`,
    AC2), an asset "mine" only the requested-for person's and only if the submitter may see it;
    the chosen assets and CIs linked to the request in the same transaction (AC3).
  - Follow-ups: a rule setting an option's price waits for S4 (then a D-192 material edit); the
    D-192 materiality test for lookup answers once #656 is on main; a table's cell errors shown
    under the table in the forms (today the server's codes map to the table as a whole); table
    column titles in Arabic and Urdu in the editor, and `quantity` as a rule condition in the
    editor (the API takes both; lane C's #659 notes 5 and 6).
- [x] **S3, business and technical views** (REQ-CAT-029, migration 0249, merged #936; lane B blocks the
  cmdb and visibility parts, lane C the UI): an item's business service (a business-service CI
  the editor may see, through cmdb's public `business_service_ids`; end-of-life follows the
  pickers when newly set); the console's Technical catalogue with each item's service and the
  service's CIs; the portal stays the business view and never sees a service or a CI.
- [~] **S4a, item versions** (REQ-CAT-025, Professional; migration 0250, draft; lane B reviews
  the migration and the port, lane C the Versions tab). Plan approved by the coordinator on
  2026-12-14, in the lower-risk shape:
  - **The live row is unchanged.** The item row stays the live, published item, so requesters
    and every request path read it as before. A published item's edits wait in its draft
    (`catalog_items.draft`).
  - **Publish** (If-Match) re-runs the full save checks on the merged item (an invalid draft is
    refused and kept) and keeps a version. Discard and restore (as a new draft) are the other
    actions. Each is audited and evented.
  - **Requests keep their version.** A request keeps `catalog_item_version`, and its later steps
    (fulfilment, the form view, D-192) read that version.
  - **Compare** lists the questions, stages and tasks that were added, removed or changed.
  - REQ-CAT-022 (request limits) was already built in WP-047a/S1 with both ACs tested; S4 adds
    nothing for it.
- [~] **D-189 + D-192, the charge is the approved estimate; material edits go back** (migration
  0212):
  - `approved_estimate` is fixed when the approval completes (at submission without one) and
    charged.
  - A material edit after approval restarts at the first affected stage (stage 1 when the price
    moves), with earlier stages kept as a system action (`kept_from_id`).
  - Once fulfilment has started, the edit is refused (409).
  - Open tasks are cancelled and re-planned.
  - Follow-up: D-189's tenant setting to charge the actual cost instead (not built).
  - Follow-up: show "Approved: X" beside the estimate on the console's request page (lane C's
    #656 note 1).

### [~] WP-060a, WP-060b — Knowledge V1 (lane B from D-195, 2026-12-02; the basic part in Release 1)
D-193 moved it to lane A; D-195 gives it to lane B instead. Lane A's notes from lane C
(`~/Extravis/plans/knowledge-handover-to-lane-a.md`) pass to lane B. AI retrieval (WP-059b)
reads knowledge, so the article model is shared ground with lane C.

**Release 1 part done (2026-12-03):** all eight slices merged. S1 the `visible_ids` port, S2 the
portal, S3 "still need help", S4 review and expiry reminders (0219, #684), S5 feedback (#686), S6
preview as a requester (#687), S7 CSV and Excel import (0220, #688), S8 print (#689). Log:
progress-log/2026-12-03-wp-060-r1-done-lane-b.md. The rest of WP-060a/b stays after Release 1.

- [x] **S1, visibility port for AI retrieval (lane B, 2026-12-02; no migration; lane C blocks):**
  `visible_article_ids`, `readable_article_ids`, `published_versions`, `published_text` and the
  workflow event's `version_id`; merged
  (progress-log/2026-12-02-wp-060-s1-visible-ids-lane-b.md).
- [x] **S7, article import CSV/XLSX (lane B, 2026-12-02; migration 0220; lane C blocks):**
  fixed headers, dry run, sanitised HTML bodies, missing topics made, history with the file;
  admin screen; merged (#688); the zip package is post-R1
  (progress-log/2026-12-02-wp-060-s7-knowledge-import-lane-b.md).

**Post-R1 (lane B):**
- The record's knowledge card for requesters (#676, #681): `GET
  /knowledge/records/{type}/{id}/articles` still filters with the staff-only `visible`; use
  `is_own` for requesters.
- KB-081 AC2: hide the portal's Knowledge entry while requester reading is off (needs
  `PortalSettingsOut.knowledge_for_requesters`, lane A's).
- KB-036 AC3 (#684): the review reminder opens the article's "still correct" confirm directly
  (`?action=still_correct`).
- The reminder digest's list (#684): an owner filter (`owner=me`) and an expiry-soon view on
  the console knowledge list; the digest links to `view=review_due` today.
- Overdue review reminders with weekly repeats (#684: the plan's `review_overdue` and settings
  for the windows).
- A hard purge of articles (e.g. GDPR erasure) must delete their `kb_reminders` rows (#684, lane
  C's note): the foreign key has no ON DELETE and the app role no DELETE grant, so it goes
  through a definer or the erasure job.
- Import (#688): one owner code instead of `owner_not_found` / `owner_not_staff`, which lets an
  importer tell whether an address belongs to a requester (lane C's note); and prefetching
  (rows call the service one by one, and topic lookups repeat per row).

### [ ] WP-062b (surveys) — Survey admin screens (lane A from D-195, 2026-12-02; about 2 sessions)
Moved from lane C: the designer and the ADM-073 sending rules, on lane A's own survey engine
(SV1-SV3). Starting brief: the "What I'll build on it" section of lane C's answers to the survey
engine API note. The three survey report sources stay with lane C (reports), on lane A's tables.

### [ ] WP-061b — Dashboards V1 (lane A from D-195, 2026-12-02; about 3 sessions in Release 1)
Moved from lane C, after lane A's survey work. Lane C's dashboard notes come before the plan.

### [~] WP-047a — Service requests V1: raising, approvals, fulfilment (lane A, 2026-11-23; 6 sessions; 29 REQs)

Plan approved by the coordinator 2026-11-23 (`~/Extravis/plans/wp-047a-plan-lane-a.md`):
service requests move onto the existing level engine; one migration per session. REQs so far:
**12 done** (019 and 054 before this WP; 015 and 016 in S1; 029, 030, 031 and 032 in S2a; 042
in S2b; 034, 036 and 037 in S3a, draft), **2 partly** (014: AC2 done, AC1 waits for the item
price, REQ-CAT-020; 033: AC1 done, AC2 "below a cost" waits for the price), 15 to come.

- [x] **S1, raising (0193; REQ-SR-014, -015, -016; lane C blocks):** merged (#578, a25887a8d).
  - REQ-SR-014 (Professional, `catalog` checked in the service): an item may ask a quantity up
    to its maximum (`catalog_items.max_quantity`); above it, the same field error in the form
    and the API (`quantity_over_max`, with the max). The estimated cost (AC1) lands with the
    item price (WP-047b or S6), hidden from requesters and approvers until Haider's answer to
    the plan's Q3.
  - REQ-SR-015 (Essentials): an item may ask when it is needed; the expected delivery date is
    the item's SLA on its own calendar (`sla.delivery_at`; 3 business days from a Thursday is
    the Tuesday), shown on the form before submitting and on the record, worked out again when
    approval completes (history and the record's event: live); a needed-by date earlier than
    that is a warning on the form and a flag on the record.
  - REQ-SR-016 (Essentials): "Request again" on one's own past request: the item as it is now,
    the earlier answers filled in (never attachments), answers to removed questions dropped and
    counted, a retired item refused with the reason.
  - The portal returns only the answers to the requester's own questions (filtered in the
    service, default deny), the coordinator's condition 2; a request's subject comes from the
    item's template when none is typed (WP-031 leftover); bulk on requests (assign, take).
- [x] (#582, merged 2026-11-23) **S2a, approval stages (0194; REQ-SR-029, -030, -031, -032; lane C blocks feature
  permissions, lane B reviews the owner ports):** merged (#582, d86ef2cae).
  - The item's approval is a list of up to 10 stages (requests only; staged record types keep
    5). Each stage has its approvers, a rule (any, all, majority; a majority tie rejects, as the
    staged types' engine does, D-146), a backup, comments required, an optional condition and
    an optional parallel group. An item saved before S2a reads as its one stage, unchanged, and
    keeps today's path: no snapshot (the coordinator's condition 5).
  - At submission the stages are snapshotted on the request (`work_items.approval_stages`,
    `{"v": 1, ...}`, configuration only, shape-checked, never names or e-mails). Stages that
    share a parallel group open together; one rejection there ends the request and the others
    are withdrawn. A stage whose condition (the form rules' DSL, now `app/shared/conditions.py`,
    over the answers and the quantity) does not hold is a `skipped` row, shown with its
    condition in words.
  - Approver kinds (031): a person, the requested-for manager, the manager's manager, the
    department head, the request group's lead, a group's members, the person a "person" answer
    names, the asset owner (assets' `owners_of`) and the CI owner (cmdb's `owners_of`). Each
    person must be active and able to sign in. The requester never approves their own request:
    they are left out and audited (`service_request.approver_was_requester`). Nobody left goes
    to the backup, else the approval administrators, with the reason (`no_approver`,
    `self_approval_blocked`, `approver_inactive`).
  - Erasure (ADR-052): the `work_items.references` port drops an erased person from the
    snapshots (`stage_approvers_removed`); a required-port test covers JSON-held person IDs.
  - Editions, each REQ by its own spec edition on the server: 029 (several stages, or a rule
    other than `any`), 030 (parallel), 031 (the new kinds) and 032 (conditions) are
    Professional (`catalog`). Today's single stage stays on every edition.
  - Downgrade from Professional, recorded decision (the coordinator, 2026-11-23): requests in
    flight finish on their snapshot. Saving a staged item is refused (`entitlement_required`),
    but reducing it to one stage is allowed. A NEW request on a still-staged item is refused
    (`entitlement_required`), never run on stage 1 alone, which would skip the approvals the
    later stages ask for.
  - UI: the item's Approval tab edits the stages (add, move, remove, runs alongside the stage
    before, only when..., approver kinds); the request's Approvals tab numbers the stages and
    shows parallel and skipped ones in en/ar/ur.
  - **Follow-ups:**
    - A tenant chair for request stages (D-146 ties). Today a majority tie rejects.
    - The CI owner names nobody until WP-053 S5 links CIs to requests (`work_item_cis`); such a
      stage goes to the approval administrators, recorded.
    - The editor edits one condition per stage; combined conditions set through the API are
      kept and shown, not edited.
- [x] **S2b, automatic approval and adjusting a running approval (0195; REQ-SR-033, -042; lane
  B blocks the right and its defaults, lane C feature permissions and the gate):** merged
  (#593, 436efcfbe, 2026-11-24).
  - REQ-SR-033 (Professional, `catalog`): "approved earlier". Someone who approved an earlier
    stage of the same request is not asked again. The item's switch decides, else the tenant's
    `auto_approve_earlier` (off by default), resolved into the snapshot. Their eligibility is
    checked again first. Each stage can also have up to 5 named rules in the shared DSL, over
    the answers, `quantity` and `requester_groups`; one that holds approves the stage at once.
    The record and the audit name the stage, or the rule and the answer keys it read, never
    the answers. "Below a cost" (AC2) waits for the item price and D-184.
  - REQ-SR-042 (Essentials): `requests.modify_approvers`, seeded for the service desk manager;
    tenant admins hold every right, vendor support never. It covers adding or replacing an
    approver (the old one `replaced`, link revoked, never mailed again), adding a stage, and
    reminding (once every 10 minutes, at most 10 per request). Each needs a reason, recorded
    in the history and audited with IDs only. Requests also get the ad hoc approval route
    (`ad_hoc`), whose decision never moves the request. Without the right, the actions are
    shown disabled with the reason (`modify_refused`).
  - Also fixed: a single stage's condition, kinds and rules are now checked before saving.
  - **Follow-ups:** a History tab for requests in the console (the Approvals panel says why it
    was automatic meanwhile); REQ-SR-033 AC2 with the price.
- [x] (#604, merged 2026-11-24) **S3a, reminders, escalation and clarification (0196; REQ-SR-034, -036 AC2, -037; plan
  `~/Extravis/plans/wp-047a-s3-plan-lane-a.md`, approved 2026-11-24; lane C blocks the sweep,
  the notices and the portal question):** draft.
  - REQ-SR-034 (Essentials): a sweep every 5 minutes reminds each pending named approver of a
    running request on working days (the tenant's operating hours) at the tenant's time of day
    in the approver's time zone. The defaults are Appendix A's: after 2 working days, then 3
    reminders at 10:00, set on the request settings. Each reminder sends the notice again with a
    fresh link and is recorded in the history. The working day after the last one, the stage
    escalates as its item says (`escalate_to`): the backup, the approver's manager, the
    request's group, or nobody. With nobody there it goes to the approval administrators,
    recorded (condition 2). The sweep is claim-once and capped at 200 actions per tenant per
    run (condition 5); a missed reminder expires after 2 days, a due escalation never does.
  - REQ-SR-036 AC2: the escalated approvers get rows next to the primary, who keeps theirs. The
    primary and its escalated rows count as one vote under the stage's rule, and the first to
    decide closes the others.
  - REQ-SR-037 (Essentials): whoever may decide may ask a question instead, to the requester (a
    public reply, mailed, and now shown in the portal's new request conversation with a reply
    box) or to the technician (a private note that mentions them). The stage stays pending and
    its reminders pause; the waiting time moves the plan back. The addressee's next entry
    answers it (a consumer of the conversation's event) and the asker is told. A decision or the
    approval closing ends it. The texts reach only the asker and the request's staff; events
    and notices carry IDs and codes (condition 4).
  - **Follow-ups:** asking from the portal approvals page and the mobile app goes with S4
    (channels); history field names (`approval_reminder_sent`, `approval_escalated`,
    `approval_clarification`) get labels with the requests History tab.
- [x] (#612, merged 2026-11-24) **S3b, delegation and restart (0197; REQ-SR-035, -041; lane B blocks delegation):**
  built 2026-11-24, PR after #604 merges.
  - REQ-SR-035 (Essentials, the coordinator's condition 1): an approver names a delegate for a
    date range (both dates, at most 90 days, one at a time, never oneself). While it is active,
    a new request approval for them goes to the delegate (`on_behalf_of_id`), if the delegate
    is eligible, not the request's own people and not already on the stage. A delegate's own
    delegation is never followed. The approver can still decide, and the inbox keeps it for
    both. A delegate's decision reads "A on behalf of B". When it ends early, or its date comes
    (the reminder sweep), approvals still pending move back with a fresh link. Create, change
    and end are audited, and both people are told. One's own delegation needs no right;
    someone else's needs `requests.manage_delegations` (SDM by default, vendor support never).
    The console has Approvals › Delegations.
  - REQ-SR-041 (Essentials, condition 3): a question may restart approval, and so may the
    quantity or the requested-for person (`restart_on`). `PATCH /service-requests/{id}/answers`
    is staff-only. A marked change while approval is pending or approved, and before fulfilment
    has started:
    - ends this round's pending approvals with the reason in history;
    - tells the round's approvers;
    - revokes every link of the round;
    - moves the request back to awaiting approval;
    - opens round N+1 from stage 1 on the snapshot as raised.

    An unmarked change does nothing, and one after fulfilment started is recorded only.
    `work_items.approval_round` is the round the stages count.
  - **Follow-ups:**
    - requester edits of answers (`requester_edit_fields`) and a console answers editor;
    - delegation for change and release approvals;
    - delegation in the portal for requester-only approvers.
- [x] (#627, merged 2026-11-25) **S4, channels (0203; REQ-SR-017, -038, -039, -043, -044; plan
  `~/Extravis/plans/wp-047a-s4-plan-lane-a.md`, approved 2026-11-25; lane B blocks the 017 link
  and the 038 reply decisions, lane C the mail paths, 043's filtering and 044 in automation):**
  draft #627.
  - REQ-SR-017 (Essentials): a mailbox can make service requests of one catalog item
    (`creates = service_request`, `catalog_item_id`); the item is checked again for every mail
    as the requester would raise it, and an item no longer requestable holds the mail (never an
    incident instead). No answers come from free mail text: required ones missing make the
    request wait (`awaiting_requester`, approval status `awaiting_answers`, no approval yet).
    The requester is told: with the portal page that asks only the missing questions, or (a
    requester made from mail cannot sign in, lane B) with no link and how to get access. Saving
    the answers submits the request as any other. A mail command `item:` is a follow-up.
  - REQ-SR-038 (Essentials): a reply to the approval mail approves or rejects only when it
    answers that mail, the trusted server vouched for the sender (stricter than the spec, the
    coordinator's Q2), the sender is the approver (or the delegate it went to), the approval was
    pending when the mail was sent, and its first line is a clear decision word in English,
    Arabic or Urdu (no AI at V1). Anything else changes nothing and the sender is told why, with
    the app as the way to decide; no new no-sign-in link is ever minted. Every reply is audited.
  - REQ-SR-039: mobile decides on the same routes; push stays WP-M6.
  - REQ-SR-043 (Essentials): an approver sees the questions meant for approvers (it was the
    requester's set) and the public conversation, never a private note; this supersedes the
    QA10-P2-06 rule (the coordinator, 2026-11-25).
  - REQ-SR-044 (Professional): a workflow approval node may time out (1-720 hours, through the
    workflow timers worker): its level expires (links revoked), the node takes `timed_out`, and a
    decision after that is refused (`approval_expired`); a decision that got there first wins.
    A trigger may ask for an approval (`start_approval`): an ad hoc ask under the rule's
    identity that never moves the request, and none while one is pending (the coordinator's
    option a; decision-driven next steps use a one-node workflow through `start_workflow`).
  - **Spec gaps:**
    - REQ-SR-043 AC3's "show cost to approvers" toggle is replaced by D-184: approvers always see
      the estimate; only the requesters' toggle exists.
    - Replies to a service request's own mails are not threaded to the request (the inbound
      target finds incidents only), so they would make a new incident; the S4 mails never ask
      for a reply. Threading request replies is a follow-up.
  - **Follow-ups:** a console screen for service request (and problem, change, release)
    triggers, since Admin › Automation lists incident triggers only, so `start_approval` is
    reachable through the API today; the mail command `item:`; native-speaker checks of the new
    Arabic and Urdu texts.

- [x] **S5, fulfilment (0204; REQ-SR-047..050, -053, -056; lane B approved the hand-over):**
  merged (#630, 2026-11-25), follow-ups merged (#636): ordered plan steps with fields and owners
  by kind, hand-overs, the item's fulfilment workflow (REQ-SR-053), the once-per-wait notice.

### [ ] WP-031 — Service catalog administration (lane A, 2026-11-04; 2 sessions; #200)
- **Plan:** ~/Desktop/wp-031-plan.md (coordinator approved, 2026-11-04). Decisions: D-133
  (edition split), **D-138** (starter catalog), ADR-039 (catalog search in Postgres).
  Migrations 0073 (schema) and 0074 (per-tenant data step: `enabled` → `status`, existing
  tenants marked as seeded), so the PR runs full-ci.
- [x] Session 1 (backend, #200):
  - Category tree (4 levels, no loops; a disabled category hides its items from requesters;
    delete only when empty, 409 with counts).
  - Item life: draft → published → retired → published, with planned `publish_at` /
    `retire_at` (schedule `service_catalog__lifecycle`, every minute, audited). An incomplete
    item stays a draft at its publish time. Copy makes a draft; delete is soft and only without
    requests (409 → retire).
  - Publishing needs English, a category and a group; missing translations are listed for
    managers.
  - D6 question kinds with option words, help text, defaults and audiences (requester,
    technician, approver; a requester never sees or sets the others), plus a subject template.
  - D10 "report a problem" entries: a requester incident template, checked through work_items'
    port.
  - D12 search on the shared port: names, keywords, summaries and descriptions in en/ar/ur, with
    Arabic/Urdu normalisation and typo tolerance; p95 ≤ 500 ms for 1,000 items, tested.
  - D7 tenant setting `hide_default_incident_template`; a GET never writes.
  - D13 starter catalog (D-138): 6 categories and 14 items in en/ar/ur, seeded as drafts on the
    new `organization.tenant.provisioned` event, once per tenant. Also: the "choose a group and
    publish" action, `make catalog-starter TENANT=<slug>`, and the showcase seed publishes them.
  - The WP-030 API stays compatible (`enabled` kept: true publishes, false retires; no OpenAPI
    breaks).
  - Tests: domain 16, API 15 (RLS, tree, life, schedule, audiences, entries, search and its
    budget, settings, starter, tooling, the outbox event).
- [x] Session 2 (console admin and portal wiring, #200):
  - Admin › Service catalog: the category tree (add, nest, move up/down, edit, disable, delete
    only when empty), the items (search, status filter, order, featured, copy, delete with the
    "retire instead" answer), the starter banner with "choose a group and publish" (D-138), and
    the tenant setting "hide the general incident form" (D7).
  - One item's page with tabs (Details, Form, Approval, SLA and assignment, Fulfilment,
    Publishing), each saying in one line what it controls.
    - Editors: questions of all 15 kinds with words per language, help, audiences and keys;
      the plan; the approval stage. More stages show as Professional / later (D8).
    - Behaviour: publish, retire, publish again and planned times; missing translations named
      in words; a save sends only what changed (If-Match, the conflict dialog on 409); a
      preview as a requester sees it, read-only.
  - The portal catalog:
    - browse by category, featured items, search in every language;
    - an item's page shows its description before the form (the password item's
      self-service first), then only the requester's questions;
    - "report a problem" entries open the incident form with their template;
    - live through `service_catalog.changed`, also in the console (it was not listened to
      before).
  - One shared question renderer (`packages/ui/catalog`) for the console raise page, the portal
    and the preview, and answers shown in words on both request pages (rule d: no codes or
    IDs). The console raise page lists published service items only.
  - The service requests list in the UI pass 2 style (QA 2026-11-04 #6): view tiles, labelled
    pickers, channel icon and status tag, a loading state and a real empty state.
  - Fix: the portal report form added each file twice.
  - Tests: console admin 5, portal catalog 3, a D7 DB test; e2e `catalog.spec.ts` ("build,
    preview, publish, request", live in the portal).
- **Not done in WP-031 (recorded for WP-047, V1 of service requests):**
  - The subject template is stored and checked, but a new request doesn't fill its subject from
    it yet. That needs work_items' create to accept an empty subject for an item that has a
    template.
  - Ordering is by keyboard move buttons only (no drag).
  - Missing translations use en/ar/ur; switch to `organization.offered_languages` (new on main
    from WP-042).
  - Person and attachment questions in the portal show a hint for now (no people picker or
    upload in the portal form yet).
- **Notes for later:**
  - Popularity ranking ("most requested") is WP-032.
  - Drop `catalog_items.enabled` in a contract migration once no client sends it.
  - Tenant provisioning, when it is built (lane B, identity), emits
    `organization.tenant.provisioned` once the tenant is ready.
  - `docs/guides/urdu-review.md` gets lane C's section from #183 (union).
  - Arabic and Urdu catalog texts wait for native-speaker review.

### [x] WP-030 — Service requests and the approval engine (lane A, 2026-11-04; 3 sessions; #182, merged 2026-11-04)
- **Plan:** ~/Desktop/wp-030-plan.md (coordinator approved D1, D2, D4/D5, D6, D8, D9).
- **Decided (product owner, 2026-11-04):** D3 in **D-133** (catalog basics in Essentials,
  `service_request`; the advanced catalog in Professional, `catalog`); D7 in **D-132** (e-mail
  approval links work without sign-in by default, a confirmation page first, single use, 72 h,
  bound to the approver, audited; reject needs a reason; "require sign-in for approvals" off by
  default; lane B's precondition: bodies holding a link are cleared once sent).
- [x] Session 1 (2026-11-04): done: the service request life cycle (awaiting_approval,
  fulfilled, rejected; system actions approve/reject; migration 0059); the `service_catalog`
  module (categories and items with form questions, one approval stage, plan, priority, SLA
  policy, group, technician; API with If-Match, audit, RLS; migration 0062); the service request
  type in TYPES (`/api/v1/service-requests`, SR counter; requests.* moved from identity under
  lane B's pins); creation from an item (refused without one, answers checked, awaiting approval
  when needed, item priority marked `catalog_item`, group and technician from the item,
  technician after approval; migration 0063 also widens priority_source and
  custom_fields.entity); SLA record type. Tests: domain (life cycle 4, start 4, items 5), db
  (catalog 5, service requests 7, requests.* pins 4). Then: list filters by item and approval
  status (REQ-SR-009); the console's service requests (list, raise from the catalog, one
  request's item details; REQ-SR-010, REQ-SR-003 AC1; Vitest 3); on behalf of within the
  tenant's scope `on_behalf_scope` (REQ-SR-011, migration 0064; never a deactivated person,
  "any requester" can sign in; lane B approved); labels in module files (#181). Then: built-in
  views per type: service requests add "pending approval" and "awaiting fulfilment" (incidents
  never show them; "from my direct reports" already serves both; the requests page picks a view
  with its live count; db 1, Vitest 1); Admin > Service requests sets the on-behalf scope
  (If-Match, a conflict reloads; Vitest 1). The portal's "for someone else" followed once #178
  landed (see session 3's portal work). Migrations: 0059, 0062, 0063, 0064, 0065 (coordinator).
- [ ] Session 2 (in progress, 2026-11-04): done: the approval engine (`domain/approvals.py`;
  migration 0065 `work_item_approvals`, RLS): the item's stage snapshotted at submission
  (approvers by name or the requested-for person's manager, REQ-SR-022; a later manager change
  never moves it), never the requester or the person it is for unless the item allows
  self-approval (REQ-SR-027, 403 `approval_segregation`), never nobody: the backup, else the
  approval administrators (`work_items.approve_any`) with the reason (REQ-SR-023 AC1); the
  first decision decides the stage, a rejection needs a reason, comments when the item says so,
  private comments for staff only (REQ-SR-028); approve moves it on with the item's technician
  after approval (then "assigned"); reject ends it; withdraw while it waits (REQ-SR-061 AC1);
  a deactivated approver's approvals go to the fallback (the first work_items consumer,
  REQ-SR-023 AC2) and a daily check catches what the event missed (AC3); `requests.approve`
  for requesters and technicians (REQ-SR-022 AC2, -063).
  API: `my-approvals`, `{id}/approvals`, `…/decision` (If-Match), `{id}/withdraw`; outbox event
  `work_items.approval.changed` on the record channel and the approver's personal channel
  (administrators' approvals: one broadcast signal); audit `service_request.approval_decided`,
  `.withdrawn`. Service requests get SLAs; the resolution clock waits in awaiting approval
  (REQ-SR-007 AC1); an item that counts approval time keeps it running (AC2,
  `work_items.sla_counts_approval` in 0065); the item's own SLA policy wins over the conditions
  (REQ-SR-006; `item_sla_policy_id`, the SLA module's `preferred_policy` hook). Console: the
  approvals panel on the request page (each entry, Approve / Reject dialog, Withdraw), the
  header approvals drawer with its live count (REQ-SR-024, -025); Admin › Service requests
  can hide approvals from requesters (REQ-SR-024 AC3, a setting in 0065).
  Tests: domain 6, db 16 (incl. RLS), Vitest 3. **Still to do:** the portal approve / reject
  and withdraw (needs #178's portal); notifications to approvers (WP-023 engine registration,
  with session 3's e-mail approvals under lane B's review). At the merge after #178: drop the duplicate
  `permission_module.work_items` label (both PRs add it).
- [ ] Session 3 (started 2026-11-04): done: fulfilment from the item's plan (D8): the plan
  becomes the request's tasks in order at submission without approval or on approval, never
  before and never after a rejection (REQ-SR-021 AC1, -046 AC1, -060); tasks carry `from_plan`,
  `required`, `internal` (0065); the last required one done fulfils the request when the item
  says so (REQ-SR-058; history automatic, rule `fulfilment`; resolution = the tasks done;
  optional tasks may stay open, a "block" open-work rule still stops it; a refused move leaves
  the task's save standing). Tests: db 3. Signed one-time action links (REQ-NTF-024,
  `app/shared/action_links`, migration 0070; lane B reviewed and approved against their five
  conditions): a 32-byte random token kept only as its SHA-256 (RLS), bound to recipient,
  action, object and version, single use, 72 h; POST peek (never acts) and use (audited,
  refusals too), rate-limited, no-referrer, sign-in required (D7 interim); someone else's
  link answers exactly as an unknown one (lane B); the approval engine decides from a link
  with channel `email_link`, a decided or withdrawn approval revokes its links (REQ-SR-061
  AC2). Console page `/requests/approval-link#token` (the token read from the fragment and
  removed from the address bar). Tests: domain 4, db 4 (incl. RLS), Vitest 2. Approval
  notifications (lane B's design and review): `service_request.approval_requested` to the
  approver (urgent, required; the e-mail carries that approver's own link, made by the
  engine's new `RecordSource.recipient_links` hook during their render, in the delivery's
  transaction, skipped when that e-mail already exists; `SECRET_VARIABLES` shows a
  placeholder everywhere else), `service_request.approval_fallback` to `approve_any` holders
  in-app only without a link; category `approval`. Tests: db 3 (one link per recipient, no
  second link on a redelivery, none in-app, no token in the outbox or the logs).
  **Precondition of any no-sign-in mode (D7, lane B):** mail_messages and
  notification_deliveries keep the rendered body, link included, until purge; safe today as a
  link is recipient-bound and needs sign-in, but bodies with links must be cleared at send
  before that mode exists (to go in WP-030's D-file when D7 is decided). Portal (after #178 landed,
  2026-11-04): "for me / for someone else" on the report form, the search listing only the
  people the on-behalf scope allows, names only (`/portal/incidents/on-behalf-people`); the
  Approvals page (a requester-only approver decides there, REQ-SR-022 AC2) and the portal's
  `/requests/approval-link` page; My service requests (`/portal/service-requests`, `/{id}`,
  `/{id}/steps`): plain statuses (new: waiting for approval, not approved), the item's answers,
  only the approvals the tenant shows requesters, the steps with internal names hidden
  (REQ-SR-051 AC2), Withdraw while it waits, and receipt confirmation of a fulfilled request
  (REQ-SR-059). Tests: db 3 + 1, portal Vitest 6. D-132 built (2026-11-04): e-mailed approval
  links work without sign-in by default on the portal's public page `/approve#token` (a
  confirmation page first, nothing decided until a click); `POST /public/action-links/peek|use`
  find the tenant by the address used, run the action as the recipient (their permissions,
  audit and history), ask the entitlement gate for the action's feature (and read-only), are
  rate-limited per tenant and address, and refuse with `action_link_sign_in_required` when the
  tenant's "require sign-in for approvals" is on (Admin › Service requests; then the signed-in
  page); single use by one atomic UPDATE, 72 h, a used or someone else's link answers as an
  unknown one, a link the step no longer needs is spent ("no longer needed"), refused uses
  capped at 5 (lane B's review). Never stored, never logged (Haider's addition): bodies hold a
  marker and the message keeps only the link request; the mail sender mints the token at send,
  a retry or resend mints a fresh one and revokes the old. Tests: db 6 public + 3 notification,
  portal Vitest 2.
  E2E (`e2e/tests/service-requests.spec.ts`, green on the stack smoke 2026-11-04): raise,
  approve from the console drawer, the plan's task done, fulfilled, receipt confirmed in the
  portal, all live; the e-mailed link approved in a window with nobody signed in, once; the
  portal pages in Arabic with axe. **Still to do:** out of draft after #183 (the final
  re-point of 0059, with the coordinator). (E2E: see below.)
- **Found outside WP-030 (lane A's next polish PR, agreed with lane B 2026-11-04):**
  `work_items/service/conversations.py` decides a reply's delivery state from the global
  `get_settings()`, so a checkout whose `backend/.env` sets SMTP fails `test_reply_delivery`
  and a `test_conversation_api` case locally (CI and clean worktrees pass). Inject the Settings
  where delivery is decided (the API passes `app.state.settings`, the worker its own); lane B
  takes any change needed in `app/shared/mail`.
- **Also for that polish PR (from lane A's #197 review, 2026-11-04; lane C left them to lane A):**
  in `IncidentConversation.tsx` / `PersonalCounters.tsx`:
  - join event lines with the list formatter or a label, not a Latin "; " (Arabic and Urdu
    use "؛");
  - sort timeline rows with `Date.parse`, not `localeCompare`;
  - note that event lines cover only the history pages loaded so far;
  - check the counter tiles' hard-coded tints in dark and high contrast (tokens per mode, or
    one dark view measured).
  - Also drop the e2e PORTAL_URL host/port workaround in service-requests.spec once #202
    (portal links on the portal's origin) has landed.

### [x] WP-028 — Portal: shell, sign-in and requester incidents (lane A, 2026-11-03/04; 2 sessions; #178)
- **Plan:** ~/Desktop/wp-028-plan.md. Coordinator approved D1, D3-D5, D8-D10 (2026-11-03).
  D2 decided in D-129 (option a): engine-level `work_items.view_department` and
  `work_items.view_reports`, behind the one scope check `service/portal.py: viewer()`.
- [x] Session 1 (backend, #178, 2026-11-03/04): `domain/portal.py` (plain status, allow-list,
  reach, live rule); `/api/v1/portal/incidents` list, record, templates, create, public
  conversation, replies, confirm/reject; requester channel `t:{tenant}:portal_wi:{id}` (D4);
  requester-side notifications use the portal status and link to the portal record
  (`RecordContext.public_link`, lane B approved); BFF sends a requester signing in on the console
  to the portal and sessions carry the stored type (D-029; lane B approved); contact details
  setting `people_edit_contact` (migration 0058, lane B approved).
- [x] Session 2 (portal UI, #178): done: My requests (filters, search, show more, live), one
  request (fix, conversation, reply, files, camera, live), Report an issue (files, camera),
  contact details card (both apps) and the Admin > Security toggle, manifest start_url/scope,
  console guard; D5 expected resolution time behind `portal_show_due_time` (off by default).
  E2E (portal.spec en/ar at 360x740 with axe, roles.spec under D-129) runs in #178's full-ci
  run; 0058 revises #172's 0054.
- **Paused 2026-11-04 (Haider).** Resume point: merge main into feat/wp-028, re-point 0058, then the e2e users and specs above.
- **D-129 (product owner, 2026-11-04)** replaces the earlier AC1 reading: any role but
  `requester` opens the console (with a Requester portal link); requester-only people always get
  the portal, enforced at sign-in and at /auth/me (also on a shared host), audited. D2 = option
  (a): engine-level `work_items.view_department` / `work_items.view_reports`. Lane B approved.
  E2E: no new suite users needed; roles.spec reworked (not run yet: the shared stack is in use).
- **Follow-ups (not #178):** revoke the dropped console refresh token at a requester's console
  sign-in (needs an OIDC revocation call); warn an admin who gives a requester a role with
  console permissions; requester rows of a wider reach (reports, department) are not live yet
  (own rows are).
- **Moved out (coordinator, 2026-11-03):** admin "preview the portal as a requester"
  (REQ-INC-147 AC4) to WP-032; knowledge suggestions while typing (REQ-INC-028) to WP-034, the
  form keeps a slot; the portal bell stays in WP-023 session 2 (lane B); the approval delegate
  (REQ-PRT-013) and on-behalf-of in the portal to WP-030.

### [x] WP-049a — Assets: foundations, products, the asset record, life cycle, ownership, components, loans (lane B; D-141; 5 sessions; session 1 built 2026-11-05, draft #216)

- **Scope:** parity 07 §1-7, REQ-AST-001..031, plus 058 (permissions by action), 059
  (notifications) and 062 (warranty), folded in by the approved plan. Licence feature `assets`.
  Migrations 0080-0088 are lane B's.
- [x] **Session 1, module and catalogue:**
  - The `assets` module: ModuleSpec, import-linter contract, outbox events, tenant broadcast
    `assets.catalogue_changed` (no IDs).
  - `assets.view` and `assets.manage` moved from the reserved list into the module; added
    `assets.reinstate` and `config.assets`.
  - Migration 0080: life cycles, states, moves, product types, products, settings. RLS FORCE and
    an RLS test on all six tables.
  - Appendix A seeded per tenant on first use: 35 product types, 7 states, 21 moves, the
    standard life cycle. Names are en/ar/ur data (D-041); every row has a stable lowercase code
    that is never shown.
  - D-141: IT or non-IT and the kind are set on top-level types and inherited below. Price and
    tax are stored apart, the total is worked out, and costs include tax by default.
  - The admin page `/admin/assets` (new "Assets" setup group) with tabs for types, products,
    states, life cycles and settings. Live through the broadcast; If-Match and Idempotency-Key.
- [x] **Session 2, the asset record and vendors:**
  - Minimal `procurement` module (migration 0081): vendors with their own list and API, active
    flag (an inactive vendor stays on old records only), and deletion refused while records name
    a vendor.
  - Migration 0082, assets:
    - tag and serial unique per tenant ignoring case, trash included;
    - tags from the nearest type pattern, else the tenant's, never reused;
    - search over the name, every identifier and the custom text;
    - history, outbox, audit, a live list and record channels, trash and restore.
  - Migration 0083: `asset` custom fields (live-check pattern).
  - D-141 counter: only IT assets of kind asset that aren't disposed take a slot (reserve on
    create, restore, product change).
  - Console: /assets list, /assets/:id (Details, History) and /assets/vendors.
  - Downgrades of 0080-0083 refuse while tenants have data (rule 5h).
  - Region and the hardware tab come with discovery (WP-050).
- [x] Session 3: life cycle in use (#216; migration 0108; REQ-AST-010, 011, 012, 013, 017).
  - Moves along the type's life cycle with reasons, required fields and move permissions
    (assets.reinstate); copy up to the tenant's limit; bulk moves with per-asset results.
  - Dispose with a record (date, method, reason, cost, approver) and a certificate file (owner
    type asset_disposal); a disposed asset is read-only without assets.edit_disposed (admins
    only by default), and every change to it asks for a reason.
  - A guard port for what still holds an asset: loans (session 5) and licence allocations
    (WP-052) register theirs.
  - Console: change state, copy, bulk moves, dispose, the disposal record; a searching product
    picker; custom fields in the form and on the record; the asset's age.
  - **Open:** AC4 of REQ-AST-017 (the disposal cost in the cost table and TCO) comes with the
    cost table (session 4/5).
- **Two PRs (coordinator, 2026-11-06):** #216 holds sessions 1-3 (it passed 14k lines); sessions
  4-5 go on a new PR from main after #216 merges. Session 4 has migrations 0111 (ownership,
  assignments, relationships), 0112 (acknowledgements) and 0113 (asset groups).
- [x] Session 4: ownership, acknowledgement, components, groups, relationships (migrations
  0111-0113; REQ-AST-018, 019, 020 for assets, 023, 024, 025's interfaces, 026, 027, 028).
  - Holders (a person, a department or a parent asset) with the holding history; never fitted
    inside itself; assets follow their owner's site (a consumer of identity's user.updated,
    idempotent); held-by lookups within scope.
  - Acknowledgements (pending, accepted, disputed with a comment; a dispute never touches the
    holding) with an `asset` notification source; My assets in the portal, live.
  - Components (fitted assets; disposing asks to detach or dispose them) and typed links shown
    from both ends with history on both.
  - Static and dynamic groups (the shared filter DSL), counts matching their lists, live.
  - The picker and `can_see` / `asset_refs` / `assets_of` for lane A's work-item forms.
  - Console: "Holder and links" tab, groups page, add-to-group from the list's selection.
  - **Deferred:** 021/022 (auto-assign, workstation mapping) with discovery (WP-050); 020's
    consumables and licences with WP-052; 024 AC2 "report a problem" and 025's forms are lane
    A's, on the picker.
- [x] Session 5: loans, warranty, notifications, e2e (migration 0114; REQ-AST-029, 030, 031,
  059; the PR with session 4 opens from main after #216 merges).
  - Loanable assets (bulk from the list); loans of loanable, in-stock assets to a person until a
    due time, moving them in use and to the borrower; one open loan per asset is a unique
    partial index, so two loans racing for one asset never both win (race test).
  - Returns of some or all assets, to stock or to repair (a comment needed); the last return
    closes the loan; an asset on loan is not disposed of (the disposal guard port).
  - Due and overdue notices to the borrower and the loan's creator, and warranty-ending notices
    to the asset managers within the tenant's notice days (Appendix A: 30, a setting), each
    claimed once by one UPDATE ... RETURNING (two-worker test), from a scheduled sweep.
  - Console loan register (/assets/loans) with New loan and Take back; the portal's My assets
    shows when a loaned asset is due back, red once overdue; all live (loans_changed, and the
    borrower's own channel). Shared page parts only, ready for the UI pass 3 list template.
  - e2e: tests/asset-loans.spec.ts (loanable in bulk, lent, due in the portal, taken back).
  - **Open:** REQ-AST-017 AC4 (a disposal certificate file) waits for the file link of WP-022's
    record attachments on assets; REQ-AST-030's display ID, department borrower, site and
    filters, and REQ-AST-032 (booking ahead), go to WP-049b.
- **Also lane B:** the REL-024 AC2 duty-preview port `register_duties` is #223; the role-editor
  preview UI follows lane C's release lookup.

### [x] WP-049b — Assets: consumables, minimum stock, bookings ahead, the loan's leftovers (lane B; sessions 1-3, 4a and 4b built 2026-11-11; 4c 2026-11-12)

- [x] **Session 1 (migration 0130, down revision 0129; REQ-AST-030's
  leftovers, 032, 033, 034, 035):**
  - Consumables (033): a product of a consumable type (D-141) kept in stock with barcode, vendor,
    unit cost and comment; batch tracking chosen when made, a switch refused with the reason
    (AC3). Stock per product and site (one row each, "no site" included); receiving raises only
    that site's (AC1); lots with lot number, reference, made and expiry dates, an expired lot
    flagged (AC2).
  - Allocations (034) to a person, a department or an asset, with a date and optionally the
    request (an ID only, rule e). One conditional `UPDATE ... WHERE quantity >= n RETURNING`:
    more than there is is refused with the amount available (AC1); of two people taking the
    last unit one wins, the other is told it ran out (AC3, race test); a CHECK keeps stock at
    zero or more. The request's side reads `GET /assets/consumable-allocations?work_item_id=`
    and the `assets.stock.moved` event names the request (AC2).
  - The ledger (receive, allocate, adjust, return) with who, when, why and the balance after;
    append-only (the app role may only SELECT and INSERT; tested).
  - Minimum stock (035) per product type or product and per site or every site, the most
    specific rule winning, with the people told: one notice when stock falls to or below it,
    re-armed only above it (`low_alerted_at`, claimed by one conditional UPDATE; AC1). New
    notification event `asset.stock_low` (en/ar/ur templates). AC2's draft purchase request is
    the `DraftPurchaseRequests` port for procurement (WP-054); until it is registered none is
    made (logged, never faked).
  - Bookings (032) of one specific loanable asset: the asset row is locked, then the period is
    checked against its bookings and its open loan; a clash is refused with the next free day
    (AC1, race test); a loan over a booked time is refused (`asset_booked`); handing over makes
    a loan with the booking's dates (AC2); requesters book in the portal only while
    `asset_settings.portal_booking` is on (default off; AC3).
  - Loans (030's leftovers): display ID `LN-n` on new loans (older loans keep none), a
    department borrower (the department holds the assets, the borrower collects them), a site,
    and register filters by status (open, overdue, closed) and site.
  - Console: `/assets/consumables` and `/assets/consumables/:id` (stock, lots, ledger; receive,
    allocate, adjust, take back; `?allocate_for=<request>` links an allocation), the asset's
    Bookings tab (book, cancel, hand over, take the suggested day), the loan register's columns
    and filters, Admin > Assets "Minimum stock" and the portal-booking setting. Portal: My
    bookings on My assets while booking is on. All live (`assets.consumables_changed`,
    `assets.bookings_changed`); labels en/ar/ur; both new screens in the visual matrix.
  - Permissions reused: `assets.view`, `assets.manage`, `config.assets` (no new rights, no role
    matrix change).
  - **Open:** the request page's own panel for its allocations (lane A's screen, on the API
    above); a calendar screen of availability by product and site (`GET /assets/availability`
    is there, and the portal's picker uses the same query); AC2 of 035 with WP-054.
- [x] **Session 2 (migration 0131 after 0130; REQ-AST-036, 037, 038, 048, 049, 050; branch
  backup/wp-049b-s2, its PR after #367 lands):**
  - Cost lines (move, service, contract, other) in the base currency, the disposal record's cost
    as the only disposal cost (counted once), and the total cost
    of ownership, exact decimals (036 AC1, AC3); depreciation as a pure domain (straight line,
    declining balance 150 %, double declining, sum of the years' digits, none; prorated by month;
    golden-value tests) with the asset's own settings or its product's (037 AC1-AC3); book value
    on any day and the schedule by year; "today" is the tenant's local day (its time zone).
  - Cost centre and GL code (free text; GL from the product) on assets; `asset_valuations` for
    reports by cost centre (038 AC2), refreshed on save and by a daily sweep. Dimension codes for
    lane C: `cost_centre`, `gl_code`; money fields `book_value`, `total_cost`.
  - New right `assets.view_financials` (asset manager, admins) guarding all money in API and UI.
  - Notes with mentions, edit history and "note deleted" lines; attachments as the asset's files
    (050). History sub-views (state, assignment) and filters by field, source, person and days
    (049). The record page gains Financials and Notes and files tabs and the panel's value (048).
  - Guide: docs/guides/asset-financials.md.
  - **Open:** 048's hardware, software, contracts and scan-history tabs (discovery, S3, WP-054);
    049 AC1's `discovery` source (S3); 036 AC2 and 038 AC1 with WP-054.
- [x] **Session 3 (migrations 0134 and 0135 after 0131, re-pointed at the lane's turn; REQ-AST-039,
  042, 043, 054, 056; branch backup/wp-049b-s3):**
  - Shared PDF renderer (agreed with lane C): `app/shared/pdf` holds the bundled fonts, the fetcher
    that refuses every URL but those fonts, `available()` and `render(html)` with page and byte
    caps; analytics keeps its report HTML and its `pdf_not_available` code. The fetcher and
    fonts-only tests moved with `git mv` (history kept); the report-only tests stay in analytics.
    The worker-test image runs the shared and asset PDF tests too.
  - Labels (039): QR (segno) and Code 128 (python-barcode; D-141, CLAUDE.md §3) as inline SVG in
    one PDF per job (up to 500, one label per page; cable and laptop layouts; Arabic right to
    left), built by the consumers worker (`assets.label.requested` → `assets.label.printed`),
    downloaded by the person who asked for a week. The QR holds only the console link (AC2).
    `assets.view` on every asset printed, scoped (404 naming none). Every print and reprint
    writes an append-only `asset_label_prints` row (SELECT, INSERT only; AC3). Vendor codes print
    through the same generator. AC1: 100 assets make one 100-page PDF (pdf test).
  - Audits (042, 043): plan with `assets.manage` (sites, product types with their children,
    asset groups; dates; named auditors); start freezes the expected items (AC1: exactly the
    site's assets); named auditors with `assets.view` mark by scan or by hand while it runs;
    found at another site is the wrong place (043 AC1); unexpected assets added; bulk fixes (move
    site, change state, assign) each through the asset service in a savepoint, history naming
    the audit (043 AC2, `automation_ref` kind `asset_audit`); progress live on
    `t:{tenant}:asset_audit:{id}` (043 AC3); closed is read-only on the server. Self-audits ask
    each holder again through their acknowledgement (one per holding and audit; accepted =
    found, disputed = missing with the holder's comment kept on the item and shown in the
    discrepancy list); a requester sees and answers only their own. View-only people may select
    assets to print labels; every other bulk action stays assets.manage (server-tested).
  - Scans (054): `app.modules.assets.record_scan` (the discovery port; nothing calls it yet),
    the asset's Scans tab, `last_scanned_at`; the daily `assets__scan_cleanup` deletes scans past
    the asset settings' retention (the existing `scan_retention_months`, Appendix A: 6 months),
    per tenant, one audit summary each run; assets and history lines stay (AC2).
  - Overdue rule (056): off by default (`config.assets`), N days, product types, a state or the
    trash (never a delete), preview count before saving (AC2), the hourly
    `assets__overdue_scans` job records each run that changed something with its list and names
    the rule in each history entry (AC1); trashed assets restore with their history (AC3).
    It follows the life cycle: only reachable target states are accepted
    (`asset_overdue_state_unreachable`), and an asset whose state cannot move there is skipped,
    unchanged, and listed in the run with its reason.
  - Migration 0135: `ix_field_changes_change` (tenant_id, change_id), built and dropped
    CONCURRENTLY.
  - Console: Assets › Audits (list) and an audit (record: items, scan box, discrepancies with
    bulk fixes), Print labels on the asset list selection and the asset page, Labels and Scans
    tabs, history lines naming the audit or the rule, the overdue rule in Admin › Assets ›
    Settings. Portal: the self-audit question in My assets. Visual matrix: asset-audits,
    asset-audit, asset-scans; the showcase has a running audit with marks and two scans.
  - Guide: docs/guides/asset-labels-and-audits.md.
  - **Open:** label PDF progress is reported at the end only (the worker renders in one step);
    the API cannot tell beforehand whether a worker can render PDFs (a job without one fails
    with `pdf_not_available`); the label designer (040) and mobile scanning (041) are later;
    discovery calls `record_scan` (WP-050).
- [x] **D-157 follow-up (lane B, 2026-11-11; migration 0136 after 0137;
  branch backup/d157):**
  - A technician changes an asset linked to its own ticket still being worked and held by the
    ticket's requester or department: state, location, notes and fitted parts only
    (`asset_field_not_allowed` otherwise); `GET /assets/{id}/access`; work_items'
    `linked_requester_ids_select` port (additive; lane A reviews).
  - Price, tax and total behind `assets.view_financials` in responses, history (masked) and
    writes.
  - Straight line by default; declining balance with the product type's factor
    (`depreciation_factor`, default 2); double declining stays 200 %.
  - One in-app notice per run to the people who set mail up when e-mails are given up after 7
    days without mail (`outgoing_mail.not_sent`).
  - Review fixes: the ticket path fits only free components and never retires or disposes;
    the on-behalf person counts as a holder (lane A); the mail summary is claimed once per run.
  - 2b: catalogue prices and default depreciation behind `assets.view_financials` (masked in
    product responses, needed to write them).
  - The Purchase manager role will need catalogue prices when procurement is built (WP-054);
    granting it then is Haider's call, not granted now.
  - **Open:** the e2e journey for the technician's path.
- [x] **Session 4a (migration 0140, down revision 0136 after the second main merge; it moves
  to 0139 at the lane's turn; REQ-AST-044, 045, 046, 047; branch backup/wp-049b-s4a):**
  - Shared list-settings store (the coordinator's decision): `app/shared/list_settings` owns the
    `list_settings` table (RLS forced, SELECT/INSERT/UPDATE, soft delete): per person, list and
    view, the columns with widths, sort, page size and a favourite star; a saved view is a row
    keyed `custom:<id>` with a name and the list's own filter (checked as the list checks it).
    Lists register a `ListSpec` (permission, built-in views, fields, licence feature); the system
    module mounts `/api/v1/list-settings/{list_key}` (views, saved views; If-Match, an
    Idempotency-Key on create) and sends `system.list_settings.changed` (IDs and keys only) to the
    person's own channel. Assets (`assets`, `asset_consumables`) use it; work-item lists keep
    their own store until lane A chooses to move (rule 8: the lane tells lane A).
  - Asset list (047): the product type tree beside the list (a node lists its types and every
    type below, with counts per branch from `GET /assets/type-counts`; AC1), its own WAI-ARIA tree
    (roving tabindex, arrows mirrored in right to left, Home/End, Enter/Space; AC2), built-in
    views (all, mine, scan failures, loanable, in stock, warranty ending soon, recently
    discovered: empty until discovery, said so on screen), saved views and favourites (favourites
    first in the picker), the spec's default columns (holder, department, parent asset and
    product named by the list page; additive fields), widths kept per person and view through
    `useColumnWidths` with the new shared kinds (#367's local hook removed; lane C reviews).
    AC3: `ix_assets_type_updated` (tenant_id, product_type_id, updated_at, id; live rows); the
    EXPLAIN test over 50,000 assets shows index scans only (ix_assets_updated for the default
    sort and a large branch, ix_assets_type_updated for a 5,000-asset node), first page well under
    1 s through the API.
  - Picker (046): `GET /assets/picker/search` (filters by product type with its children and by
    site; part of a name, tag, barcode, serial or discovered serial anywhere in it; pages by
    cursor; staff within their asset scope, others only what they hold). The classic
    `/assets/picker` takes the same two filters. Tests: a partial serial (AC1), an asset outside
    the scope (AC2).
  - Linked records (044, **D-158**: the counters count only the records the viewer may see,
    overriding AC3): the assets-side port `LinkedRecords` (`linked_counts`, `linked_page`,
    `asset_ids_of`) with `register_linked_records`; `GET /assets/{id}/linked` ("not available"
    while no port is registered, and the panel hides) and `/linked/{kind}`; live through the
    asset's channel on `work_items.asset_link.changed` and `work_items.work_item.status_changed`.
    Unit-tested with a fake port (a record the viewer may not see is neither counted nor listed).
  - Raise from an asset (045): Raise an incident, service request or change on the asset page,
    a template (or catalogue item) picker listing only what the person may use, then the normal
    create form with the asset and its holder filled in (`?template=`/`?item=`, `?asset=`,
    `?requester=`; small console-only additions to lane A's three create forms, agreed with
    their conditions). Each ID is checked quietly first: an unknown or not-allowed template,
    item, asset or person leaves its field empty (the form's default template), with no banner
    or toast; a known asset shows by tag and name; the server re-checks on submit. The history
    line "INC-1042 raised from this asset" is written by the `assets__raised_from` consumer from
    `work_items.asset_link.changed` with `at_creation: true`, the display ID read at write time
    through the labeler work items register with automation (their public `labels_of`); a record
    already gone gives the generic line.
  - Lane C's checklist: typeahead in the type tree (a printable key moves to the next matching
    row, wrapping; keys within 500 ms form a prefix; locale lower-casing; Arabic and Urdu by the
    first letter), the row's focus ring from the theme's focus colour and width, drawers capped
    at the screen width (390 px); a test that work-item lists keep their own `/list-settings`
    and that Reset widths clears the saved widths in both stores.
  - Guide: docs/guides/asset-list-and-views.md.
  - **Lane A's ports (#389) are on main:** work_items registers the port from its __init__
    (`asset_link_port.py`, a thin adapter over lane A's visible-only `linked_counts`,
    `linked_page` and `asset_ids_of`; no query of its own), so the panel shows. DB test with
    real incidents: a linked incident of the technician's group is counted and listed, one of
    another group neither (D-158); the counters follow a new link live; an incident raised with
    an asset (`at_creation` on the real event) names itself in the asset's history. The display
    ID still comes through automation's labeler until lane A's `labels_of` export (#396) lands.
  - **Open:** a column chooser for the asset list (the store keeps chosen columns; the screen
    shows the default set), renaming a saved view on screen (the API has it), sharing views with
    groups (REQ-INC-107's sharing; the store is per person), the record forms' pickers adopting
    the paged picker (lane A's screens), a change's asset on its create form (changes take no
    asset on create yet).

- [x] **Session 4b (migration 0145, down revision 0140 for now: it moves to main's head at the
  lane's queue turn; REQ-AST-051, 052, 053; branch backup/wp-049b-s4b, from S4a at e52c46f7):**
  - Bulk actions (051): `POST /assets/bulk-jobs` (assets.manage) queues an edit (location, site,
    vendor, product, cost centre, GL code, dates, description; never money or identifiers),
    a state change, an assignment (person, department or no one) or a move to the trash (soft
    delete) of at most 1,000 assets (more: 422 `asset_bulk_too_many`, `max`). The consumers
    worker (`assets__bulk_jobs`, work items' pattern) runs it as the requester in batches of 50,
    each asset through the single-asset call in a savepoint: refused ones are skipped with the
    reason code. History names the job (`batch_id`); progress on the personal channel
    (`assets.bulk_progress`). The old 100-asset `/assets/bulk-moves` stays for API callers.
  - Merge (052): `GET /assets/merge-preview` and `POST /assets/merges` (assets.manage on both,
    within scope: another site's asset `asset_merge_site_not_managed`; another tenant's not
    found). The suggested survivor is the discovered one, then the newest scan; each field's
    side is chosen (money only with assets.view_financials). The survivor takes the chosen
    values through the ordinary update; work-item links move through lane A's
    `repoint_asset_links` (called through the linked-records port: `repoint_links` added to
    the Protocol and to work items' adapter, lane B's file); cost lines, notes, fitted
    components (through the holder change), static groups and relationships move; the merged
    asset goes to the trash with "merged into" history; its tag, serial and barcode stay on it
    and on the merge row as an alias that finds the survivor (list search), and its ID answers
    404 `asset_merged` with the survivor (the asset page opens it). One `asset.merged` audit
    entry holds the field mapping (codes only). A merged asset's restore answers 409
    `asset_restore_merged` until `confirm_merged`; it then comes back alone, the alias ends and
    nothing moves back. Refused: the same asset twice, an open loan, a booking, one fitted to
    the other.
  - Import (053): `POST /assets/imports` (raw body; assets and consumables need assets.manage,
    vendors vendors.create and vendors.manage by mode), dry run first: every row through the
    real service calls in a savepoint that is rolled back (nothing changes), then
    `POST /imports/{id}/run` (If-Match). Modes add, update, add and update; matching on tag or
    serial (assets), product (consumables), name (vendors). WP-021's reader moved to
    `app/shared/sheets.py` (same checks; the people import uses it unchanged at 5 MB) with a
    20,000-row cap here. Per-row problems (row, column, code), the file cleared once read.
    **Interim limit, deliberate (coordinator, 2026-11-11):** asset imports take files up to
    25 MB and 20,000 rows, below the spec's Appendix A (50 MB, no row cap): a 20,000-row sheet
    fits while each import stays one bounded background job. WP-021's column, cell, zip-entry
    and ratio checks are kept; the unpacked cap grows with the file (250 MB). The dialog shows
    the limits and a larger file gets the labelled `asset_import_file_too_large` (with `max_mb`).
    The people import keeps 5 MB. Raising it toward Appendix A waits for the batched path.
    Measured: about 50 ms a row for assets on the loaded shared Mac (2,000 rows: dry run 99 s,
    run 101 s), so 20,000 rows run as one job of about 17 minutes each pass, progress streamed.
    The figure on CI or the stack goes in the PR.
  - **Follow-up (WP-049b):** batched inserts for imports (rows written in batches, not one
    savepoint per row). If a 20,000-row run takes more than about 10 minutes on the stack, this
    is done before the polish round, not after QA (coordinator, 2026-11-11).
  - **S4c result (#434, 2026-11-12): below target.** CI, 20,000 rows: dry run 596 → 425 s, real
    run 936 → 589 s (29.4 ms a row), against targets of 120 s and 240 s. The coordinator shipped it
    as it was (correct, reviewed, 35-40% faster) and asked for a profile by phase.
  - **Profile (2026-11-12):** SQL is about 87% of the time: about 16 statements per created row
    at about 1 ms each, none slow. The dry run costs as much as the run (it writes, then rolls
    back).
  - **Step A (assets only, this PR):** 27,072 → 14,862 statements for a 1,000-row dry run plus
    run (−45%), about 7.4 per created row, all of them inserts:
    - #435's per-transaction definitions memo (custom fields): 2 reads a row gone;
    - the asset limit's advisory lock taken once per transaction (taken again after a rolled-back
      savepoint, which releases it);
    - a new asset's INSERT returns its defaults (no SELECT after it);
    - the product kept for the (sub)transaction;
    - no scope query for a just-saved asset when the manage grant is scope "all" without a
      condition (`unrestricted`);
    - the batch's taken tags and serials in one query (in-batch duplicates still refused);
    - tag numbers in one block per batch, the unused rest handed back before the savepoint is
      released. A dry run takes none, a batch with a refused row redoes row by row, and no gap
      is left (the coordinator's rule; tested).
    CI (Audit scale run 43189974597, 20,000 rows): real run 228.2 s (target 240 s, met), dry run
    219.6 s (target 120 s, not yet: Step B).
  - **Step B (approved by the coordinator and lanes A and C, 2026-11-12):** an import batch's
    outbox events, field history, audit entries (with their personal rows and sealing queue) and
    valuations are buffered (`app/shared/db/deferred.py`, `deferred_writes`, import-only) and
    written as one multi-row INSERT per table, chunked under asyncpg's parameter limit, in
    foreign-key order with the outbox last, before the batch savepoint is released. The dry run
    discards the buffer instead of writing it. Rows are built exactly as before (ids, times and
    entry hashes at the call), so the relay (ORDER BY id) and audit sealing (occurred_at,
    entry_id) see the same order. A savepoint rolled back inside the block drops its rows. A
    guard raises if a buffered table is read or written around the buffer while rows wait.
    Locally: 14,862 → 2,911 statements for 1,000 rows, dry run plus run (about 1.1 per created
    asset). The CI figure goes in the PR.
  - **Merge and links:** the merge moves every live work-item link of the duplicate, including
    records the merging person may not see (only a count comes back to them), inside the
    merge's own transaction (lane A's note).
  - Export (053): the list's Export button uses the reports export (entity `asset`) with the
    list's filter; built-in views other than All are not exportable (said so). Price, tax, book
    value and total cost only for those with assets.view_financials (D-157; the source gains
    `purchase_price` and `purchase_tax` as money fields).
  - Console: the selection bar's Change selected (bulk dialog with live progress and skipped
    reasons) and Merge (exactly two; the field table, swap), the import wizard (upload, check,
    import; problems table and a CSV error file in the person's language), Export, the restore
    warning, the merged asset's redirect, history lines. Labels en/ar/ur. Vitest: 11 new
    (incl. RTL in Arabic and Urdu), the old bulk-move test moved to the job.
  - Tests: tests/db/test_asset_bulk_merge_import_api.py (12: RLS read and write on the three
    tables, the cap, the per-asset skip, the rules of move/assign/delete, the merge with links
    and one audit entry, cross-site refused, cross-tenant not found, the restore warning, the
    dry run, modes, vendors, zip bomb, broken workbook, 20,001 rows, 5 MB, live progress),
    tests/db/test_asset_bulk_merge_import_migration.py, app/modules/assets/tests/test_batch_domain.py.
  - Guide: docs/guides/asset-list-and-views.md (bulk, merge, import, export).
  - **Done (Release 1, no migration, branch feat/ast-051-select-all):** "select all N". With
    every row shown ticked and more matching, the bar offers all N (the list's own
    `estimated_total`, no new count endpoint); `POST /assets/bulk-jobs` with `all_matching` takes
    the list's query parameters and resolves the IDs once, through the list's own builder
    (`views.listed`: scope, ADR-053 rules, view, tree node, search; then the filter DSL and sort),
    frozen on the job like picked IDs. Over 1,000 is a 422 `asset_bulk_too_many` with
    `{max, count}` and no job; the audit entry gains `all_matching` and `matched`. Tests:
    tests/db/test_asset_bulk_select_all_api.py (6), Vitest 5 in batch.test.tsx.
  - **Open:** the spec's other bulk actions
    (change product as such, add to group and loanable stay synchronous, depreciation, labels,
    scan now), ~~field mapping in the import wizard~~ (done 2026-12-05, see "R1 import field
    mapping" below), imports of licences,
    CIs, contracts and POs (their modules), the e2e journey. Loans and bookings moving on
    merge: done (Release 1, below).
- [x] **Session 4c (no migration; faster asset imports, the S4b follow-up; coordinator
  conditions 2026-11-12):** each row still goes through `create_asset` / `update_asset` (or the
  consumable and vendor calls) with its own permission check, history, outbox event and audit
  entry; no bulk INSERT. What changed around them (`service/imports.py`):
  - Product, site and vendor names resolved once per job (`Lookups`: made per job for its
    tenant and importer, refuses any other session, answers as `find_site` / `find_vendor_id`
    do, which apply no person's scope); the records a batch matches read in one query
    (assets by lower(tag or serial), consumables by product, vendors by name through
    procurement's new `find_vendors`).
  - Rows checked first without writing, in the row path's order; the passing rows of a batch
    go through the services in one savepoint (rolled back in a dry run); any refusal rolls it
    back and redoes those rows one by one, each in its own savepoint and checked afresh, so the
    problems are exactly the row path's. A key twice in a batch splits the savepoint there.
  - A transaction ends after 100 rows or about 2 s (`BATCH_SECONDS`), so the tag counter row
    and the asset limit's lock are held briefly; tag numbers still come from the caller's
    transaction, so a dry run gives them all back.
  - The asset service reads tenant configuration (defaults, the default state, settings, the
    type tree, the time zone) once per (sub)transaction (`service/memo.py`), skips reads a new
    asset cannot need (cost lines, disposal, custom-field definitions without custom values,
    a second UPDATE, a second advisory lock), and in an import's batch savepoint counts the
    asset limit once under its lock, then adds one per slot taken (a refusal redoes the rows
    one by one with fresh counts).
  - Measured locally (backend/tests/db/test_asset_import_scale.py, 2,000 rows, the loaded
    shared Mac): before 70.5 s dry run, 75.1 s run (35 and 38 ms a row); after 32.8 s and 33.2 s
    (16 and 17 ms a row). The CI figure for 20,000 rows comes from an audit-scale dispatch
    (`asset_import_rows`), not from this Mac.
  - Tests: tests/db/test_asset_import_batches.py (8: lookups per job, tenant and importer;
    the out-of-scope rows of a mixed batch refused one by one; one refused row in a full batch
    with exact problems; tag numbers untouched by a dry run and one per saved row; a manual add
    waits about one 2 s transaction (measured 2.0 s); consumables matched as before); the S4b
    import tests unchanged.
  - **Open:** the remaining per-row reads are other modules' (custom-field definitions three
    times, the licence count and lock, the audit entry) or the save itself; a further step
    (a per-transaction cache of metadata's definitions, eager server defaults instead of the
    refresh after insert) needs those owners. The import of a site-scoped manager may add
    assets at any site, as `create_asset` allows today (only updates are scope-checked).
- [x] **R1 asset gaps (lane B's R1 scope review; branch fix/r1-asset-gaps-a, 2026-12-04; no
  migration):** closed REQ-AST-015 (giving an in-stock asset to a person or department moves
  it to the default in-use state, taking it back moves it to the default in-stock state, via
  the life cycle's own move with source `system`; repair, retired, disposed, system states and
  open loans untouched; a move the life cycle forbids is skipped silently),
  REQ-AST-059's state-changed notice (`asset.state_changed` to the holder, off by default as
  Appendix A lists it among the events, not the defaults on; en/ar/ur templates) and
  REQ-AST-062 AC2 (the warranty-expiring view looks 90 days ahead, or the notice days when
  longer; the managers' notice stays at 30). REQ-AST-024 AC2 ("report a problem" from a portal
  asset) is lane A's #734 (REQ-PRT-011, same entry point), not built twice here. **Done
  2026-12-08 (branch `feat/ast-015-unassign-choice`, no migration):** REQ-AST-015 AC2's "unless
  the user picks in repair": `POST /assets/{id}/holder/take-back` (`then_state_id`, `reason`
  in the JSON body, never the URL: lane C's #821 review) takes an in-stock or in-repair state
  instead of the automatic move; it is the person's own move along the life cycle (source
  theirs, its reason), refused like any move so the take-back never half-happens
  (`asset_take_back_state_not_allowed`, `asset_state_not_found`, `asset_not_held` when nobody
  holds it); plain `DELETE …/holder` is unchanged; the console's
  Take back dialog offers the allowed in-repair moves. AC3: the Give dialog warns that an asset in
  repair stays in repair and needs a tick first (not for fitting into another asset). **Open:**
  a tenant setting for the
  view's 90 days would need a column (migration); scan-failed notice waits for discovery; with
  `asset.state_changed` switched on, a holder change tells the new holder twice (the assignment
  and its automatic move): fold the automatic move into the assignment notice (lane A's #749
  review).
- [x] **R1 import field mapping (REQ-AST-053 "with field mapping"; lane B's R1 gap "fixed
  headings, no field mapping"; branch feat/ast-053-field-mapping, 2026-12-05; migration 0232):**
  an import may carry a mapping by position: the `mapping` query parameter is a JSON array with
  one field key per file column, in order (`""` = not imported, `custom.<key>` = an asset
  custom field), so the URL stays short and ASCII whatever language the headings are in, and
  blank or repeated headings are fine. Kept in the new nullable `asset_imports.mapping` JSONB
  column (CHECK: an array; NULL = the fixed headings, answers unchanged; `problems` holds only
  row problems, as before). Checked before any row is read: at most 40 entries (4,000
  characters as a backstop), each a known field or `""`, no field twice, the required fields
  present (the match key; name and product when rows may add), one entry per column of the
  file's first row (`asset_import_mapping_columns` with `{expected, found}`); each a labelled
  422 with no import made. Custom cells are read per field type (yes/no words, a choice by its
  code or name in any language, `;` between choices, dates, numbers) and checked by metadata as
  on a create. A row's problem carries `column` (position) and the file's `heading` (left out
  when blank; the UI then says "Column N"). `POST /assets/imports/preview` (raw file, the
  import's rights and limits, stores nothing): every heading in order, up to 5 samples per
  column (100 characters), a suggested mapping by position (fixed headings, custom field keys
  and names in en/ar/ur), the fields and the required ones. The console wizard has a "Match
  columns" step (prefilled; also matches a fixed field's label in en/ar/ur; "Don't import";
  required fields left open block the check). Limits unchanged (25 MB / 20,000 rows). 0232's
  downgrade refuses while any import has a mapping (rule 5h). Tests:
  app/modules/assets/tests/test_import_mapping_domain.py, tests/db/test_asset_import_mapping_api.py,
  tests/db/test_asset_import_mapping_migration.py, the wizard in pages/assets/batch.test.tsx.
  **Open:** a stored per-tenant mapping template.

### [~] WP-057 — Security and audit: sign-in policy, network rules, sign-in log, encryption, service accounts (lane C; D-149; plan approved 2026-11-12; 6 sessions; lane B blocks every PR)

- [x] Session 1a (2026-11-12): IP allow-lists, the sign-in log and the SSO fetch pin. Migration 0151.
  - **REQ-SEC-034 (IP allow-lists), AC1-AC3:**
    - One list per app: console, portal and API (keys).
    - Checked before the person is looked up or created, at sign-in and at a tenant switch. A
      person in several tenants lands in one that admits them.
    - Checked again at every refresh and at the realtime token.
    - A save that would shut out the admin is refused (AC2). Every change is audited.
  - **REQ-AUD-015 (sign-in log):**
    - The BFF writes sign-ins, IP refusals and sign-outs (person only where known; a device
      code, never the User-Agent).
    - Live, behind its own right (`identity.view_sign_ins`, tenant admin only, grantable; each
      read audited).
    - Erasure clears the address and device. Entries go after 90 days.
    - **AC2 met. AC1 (a failed SSO's reason) OPEN until S1b**, with the Keycloak events import.
  - **Audit #3 (fetch part):** set-up checks are pinned through the guarded egress client.
    Private ranges only where the installation lists them.
  - **Tests:** ip_allow_lists (7), network_rules_api (4), sign_in_log_api (4), api_keys (+1),
    auth suites unchanged (109), domain (network 9, sign_in 15), Vitest network (3) and sign-ins
    (3). test_auth_keycloak is split in three (12 pass).
- [x] Session 1b (2026-11-13): SSO required, break-glass, MFA with SSO, the verified sign-in
  method, the Keycloak events import. Migration 0153.
  - **REQ-SEC-009 (SSO required), AC1-AC3:**
    - Off, technicians or everyone. It is judged on the verified token, before anyone is created,
      at sign-in and at a tenant switch.
    - Turning it on needs an emergency (break-glass) administrator (AC2). The last one cannot be
      removed while it is on.
    - Only another tenant admin names one, never yourself, and only an admin with MFA. The IP
      exemption is a separate, audited setting.
    - Every emergency sign-in is audited and alerts the other admins (a required, urgent
      notification). Emergency sign-ins are rate-limited per address.
  - **REQ-SEC-026 (MFA with SSO):**
    - The identity provider's MFA is trusted by default (AC1).
    - With "also require MFA", the tenant's own providers get the post-broker OTP flow (AC2).
      Other tenants' providers are never touched.
  - **The verified method:**
    - The realm mapper `sx_idp` sits on both app clients, added if missing and restored if
      changed.
    - Proved in a real Keycloak: password tokens (browser code flow and direct grant, both apps)
      and directory tokens never carry it; a brokered sign-in carries the alias.
  - **REQ-AUD-015 AC1 (Keycloak events import):**
    - Every 60 s, as `supportx-events` (view-events only). Only the consumers worker and the
      identity Job hold its secret; a rendered-chart test pins this for single-node and HA.
    - Each event goes to the one tenant its provider alias (confirmed under RLS) or address
      names. The shared address is counted, never guessed.
    - The cursor is a millisecond plus an offset, over settled milliseconds only (now - 5 s).
      Writes are idempotent per event, at most 5,000 per run, and the cursor moves only after
      the commit.
  - **Screen:** Single sign-on required card, with the admins' emergency and IP-exemption
    switches, live.
  - **Tests:**
    - Backend: sso_policy_api (5), sso_required_sign_in (4), sign_in_import (3), the
      keycloak_identity tooling (14 + 2).
    - Real Keycloak: idp claim (3) and LDAP federation (4).
    - Chart: events secret, single-node and HA.
    - Vitest: SSO policy card (2).
- [x] Session 2a (2026-11-13): recent re-authentication and the sessions list. No migration.
  - **REQ-SEC-027 (confirm it is you), AC1-AC2:**
    - 28 sensitive routes carry `RecentAuth` and are listed in one constant
      (`app/core/recent_auth.py`). A guard test checks the list both ways.
    - The rule: a browser session that proved who it is in the last 10 minutes. API keys get
      `api_key_not_allowed`, the mobile app `interactive_session_required`, and anyone else
      `reauth_required` (403, so the console never reads it as signed out).
    - `auth_time` is taken only from the verified, nonce-bound ID token, at sign-in and at a
      confirmation, never from a refresh.
    - **The confirmation** (`/auth/confirm`, then Keycloak with `prompt=login`, `max_age=0`,
      and `kc_idp_hint` for SSO people):
      - Single use, 5 minutes, from the same browser and for the same session.
      - `azp` is our client, `sub` is the session's person, and `auth_time` is no older than
        the start.
      - It replaces the session's tokens and never creates a session. A new Keycloak `sid`
        ends the old one.
      - A refusal changes nothing and goes in the sign-in log as `reauth_failed` (AC2).
    - **SSO:** the OIDC brokers SupportX makes pass `max_age` (`passMaxAge`). A real-Keycloak
      test proves the brokered provider is asked again. SAML providers fail closed with
      `reauth_unavailable`.
    - **The pop-up:**
      - The console and portal ask first, and the click opens the pop-up. A blocked pop-up
        confirms in the whole page.
      - The API's COOP cuts `window.opener`, so `/confirmed` answers on a same-origin
        BroadcastChannel tagged with the opener's random attempt id. The answer is only
        `{type, attempt, status}`.
      - The opener takes only its own attempt's answer, then retries the change once with
        the same Idempotency-Key. The way back is always a path on this site.
    - **Routes still to join the list as they are built:** service identities (S4), webhook
      secrets and SMTP settings (WP-055), erasure, and changing your own e-mail.
  - **REQ-SEC-030 (sessions everywhere else):**
    - Each session shows the device and the address it signed in from. Only its owner and
      tenant admins see them.
    - "Sign out everywhere else" is rate-limited and audited with the count only. Each ended
      session's Keycloak session ends too, except this browser's console/portal twin.
  - **Tests:**
    - Backend: confirm_identity (5), sessions_everywhere_else (4), recent_auth_routes (2), the
      auth BFF suite unchanged (68), domain (30).
    - Real Keycloak: auth_keycloak (8), isolation (4), realm (1), the idp claim (4, with the
      brokered provider asked again) and LDAP federation (4).
    - Vitest: the api-client retry (4), the pop-up, `/confirmed` and the way back (22), the
      sessions card (26 with the sign-in log).
    - e2e: `confirm-identity.spec.ts` (AC1 within 5 s, real Keycloak), run by the PR's e2e job.
- [x] Session 2b-1 (2026-11-13): the approximate place, known devices, and the first security
  notices. Migration 0157. D-170 is recorded in this PR.
  - **The place (D-170):** sessions and the sign-in log show where a sign-in came from, in a
    fixed order:
    - an admin-mapped address range shows its site (Admin › Security, the most specific range
      wins, saved whole under the settings version, audited);
    - an internal address shows "Internal network", never a guessed city;
    - otherwise the DB-IP Lite city and country.
    The sign-in log stores no place: it is read from the stored address, so erasure takes both.
    A session keeps the place of its sign-in, worked out again at a tenant switch.
  - **The GeoIP file:** the `maxminddb` reader on the file at `SUPPORTX_GEOIP_DB`.
    - It comes from `geoip.existingClaim`, mounted read-only into the API pods only. The ~126 MB
      file is never in an image.
    - Any failure means no place, never an error.
    - Admins see the file's build date. DB-IP is credited on About (CC BY 4.0), and
      deployment.md says how to provide and refresh it.
  - **Known devices (REQ-SEC-033, part 1):**
    - keyed fingerprints only (HMAC under a known-device key from the session ring; device code
      plus /24 or /48), checked under every ring key, so a rotation never makes devices new;
    - at most 50 per person, deleted by erasure;
    - a new device (never on the first sign-in) raises `NewDeviceSignedIn` and a required,
      urgent, locked security notice to the person: the device and the place, never the
      address, with a link to their sessions.
  - **A changed sign-in e-mail** is mailed to the OLD address: who changed it and when, no link,
    in the person's language and the tenant's brand. The `user.changed` entry records the send.
  - **Tests:**
    - place (22), GeoIP (3, plus 1 with a real file when given), known-device fingerprints (4);
    - RLS for both tables (5), site-map API (5), known devices end to end (2), the old-address
      mail (1), the GeoIP chart (2);
    - the sessions and sign-in log suites unchanged;
    - Vitest: the site-map card (3).
- [ ] Session 2b-2: certificate and secret expiry (REQ-SEC-011), the invite link (REQ-SEC-021),
  and REQ-SEC-033 part 2. Migration 0158.
  - **REQ-SEC-033 part 2:** the lock-out, password-changed and MFA-changed notices, which need
    the Keycloak events import to read those user events (only the types it needs, no other user
    data; lane B reviews that part).
  - **Moved here** from S2b-1 by the coordinator, 2026-11-13.
  - **Built (2026-11-13, draft PR, lane B blocks):**
    - Expiry (REQ-SEC-011): `security_expiry_marks`; a daily schedule alerts tenant admins 30, 7
      and 1 days before, and when it has run out, once each, through a locked notice. It covers
      SAML signing certificates (from Keycloak) and an OIDC `client_secret_expires_at` that admins
      enter on the SSO card.
    - Invite link (REQ-SEC-021), admin side:
      - with no outgoing mail, an invitation is delivered by link;
      - `POST /identity/invitations/{id}/link` (recent sign-in, rate-limited, audited, no-store)
        gives a 32-byte token in the fragment, keeping only its SHA-256;
      - each copy replaces the last, it lasts at most 7 days, and it is cleared by revoke, resend,
        acceptance, stopping sign-in and deactivation;
      - console: "Copy link" and a show-once dialog.
    - REQ-SEC-033 part 2:
      - the same import run reads USER_DISABLED_BY_TEMPORARY_LOCKOUT, UPDATE_CREDENTIAL and
        REMOVE_CREDENTIAL;
      - `security_notice_marks` (once per event, no address, 30-day purge, erasure);
      - `AccountSecurityChanged` feeds four locked notices: a lock-out with the earliest time to
        try again (at most one an hour), password changed (a first password kept quiet), MFA
        added or removed;
      - a hint-less event goes to the one tenant the person is in (each tenant asked under RLS), never guessed among
        several;
      - realm tooling stores the three types, and the lock-out policy lives once in the domain.
  - **Still to do in S2b-2:** the public accept side of the invite link and the `/invite` page in
    both apps. These build on lane A's `app/shared/api/public_links.py` (#485), with lane B's
    public-side conditions.
- [x] Session 3a (2026-11-13): field encryption on the tenant's data keys (ADR-050, D-161).
  No migration.
  - **`app.shared.fields`:**
    - `field_cipher(session, keys, cache)` seals and opens values with the tenant's newest data
      key (files' `tenant_data_keys`, reused), HKDF per declared purpose through the ADR-048
      codec.
    - Values are bound to tenant, table, record and field. Purposes are declared once
      (`purpose(module, what)`).
    - The key-provider Protocol lives in `app.shared.crypto`, which stays a leaf. Import-linter
      enforces it, and modules use only `app.shared.fields`.
  - **What `open` does when it can't open:**
    - Data that doesn't open gives None: a logged, counted security event, with a bad tag
      alerted.
    - An installation key that can't unwrap the data key raises a 503,
      `field_keys_unavailable`, so good data is never called unreadable.
  - **The data-key cache:**
    - A bounded LRU with a 5-minute TTL, in memory only.
    - Each entry carries the tenant's generation, a random token in Valkey compared on every hit.
    - Erasure (`destroy_tenant_keys`) moves it before and after the destroying commit, and fails
      without Valkey. Valkey down while opening means no cache, never a stale hit (lane B's
      conditions).
  - **Tests:** field cipher (8, including the erasure-with-cache case and its control), the cache
    unit tests (7), and two new import contracts.
  - **First users** (not in this session): webhook header values (#406, D-161 item 5) with their
    data step, and lane A's server drafts (REQ-INC-019).
- [ ] Session 3b: masking, the personal-data access log (AUD-017), the ADR-048 users hook (a
  removed installation key that still wraps data keys refuses start-up), webhook headers sealed.
  Split by the coordinator (2026-11-14). One mechanism with ADR-047 for masking.
  - [x] **S3b-1 (migration 0163; draft PR; lane B blocks):**
    - **REQ-AUD-017 personal data access log** (`personal_data_access`, audit module):
      - append-only for the app role; erased and purged only through `audit_erase_access` and
        `audit_purge_access`, with the tenant from `app.tenant_id`;
      - one view per accessor, record and 15 minutes; no values;
      - `audit_settings.personal_data_log` (off by default; the Professional `personal_data_log`
        feature);
      - writes: the person profile and `record_access()`, shared with ADR-047 §9 and ai's masking
        counts;
      - report: `GET /audit/personal-data-access` with `audit.view_personal_data_access`, itself
        audited, live; the Admin › Audit "Personal data access" tab.
    - **Removed-key start check** (ADR-050 addendum): `sx_kek_wraps()`, made by the new owned
      helper `create_definer_function` (D-168), plus `make keys-check`.
  - [ ] **S3b-2 (after ADR-047 slice b):** `sensitive` custom fields sealed at rest, a blind
    index for exact match, `open_custom()` at lane A's redact choke point, re-seal job.
    - [x] **S3b-2a (migration 0171; draft PR; lane B blocks, lane A reviews the call sites):**
      the write path (sealed while `sealing`/`sealed`, never in search text), `visible_custom*`
      as the one reader with its guard test, the blind index (`work_item_field_index`; `eq`/`in`
      only, no sort, withheld fields never rewritten), history sealed per cell (lane B's option
      b), reports withhold non-plain fields, the mentions port opens/redacts/re-seals and logs
      passages (AUD-017 `erasure_passage`). ADR-050 addendum 2.
    - [x] **S3b-2b (no migration; PR after #520; lane B blocks, lane A reviews the
      CustomFieldsTab call site):** the switch on its own route (on needs `field_encryption`;
      off needs a recent sign-in, a reason and the name typed back, and says what it affects),
      search failing closed at the switch's commit, the re-seal job
      (`work_items__custom_field_seal`: batches, compare-and-set, resumable, no history), a key
      outage pausing with one notice, the console switch, tag and dialog. ADR-050 addendum 3.
      Notifications, AI sources and mail commands read no stored custom values today (checked
      2026-11-16); the guard test keeps it so.
- [ ] Session 4: service accounts, key policy, non-person actors, security overview (plan
  approved 2026-11-16; S4a, S4b, S4d, then S4c; lane B blocks each PR).
  - [x] **S4a (migration 0174; #530, merged f5671e4f8):**
    - **Service accounts (REQ-SEC-036):** an owner (an active technician) and a description;
      Admin > Service accounts (template C plus a drawer form); roles through the guarded path
      (a recent sign-in to give or take one, or to change the owner or turn it off or on).
    - **Hand-over (AC3):** a deactivated owner's accounts are flagged `needs_new_owner`, and the
      admins are told once (`identity_access.service_account.needs_owner`, required).
    - **Key policy (REQ-SEC-037):** maximum lifetime (the refusal names the limit), an IP range
      required, unused after N days. Older keys that break it are flagged and listed, never
      revoked, and the card counts them before saving (the coordinator).
    - **Fixes:** a service identity named on a record no longer causes a 500 (`people.py`, lane
      A's OK); `UserCreatedV5` carries the `service_account` source.
  - [x] **S4b (no migration; #531, merged a958e7569):** `record()` names the real actor (REQ-AUD-014): a
    person's API key is the actor with the owner `on_behalf` (the owner keeps the personal data,
    so erasure still finds it), a service account's key is the account, an AI agent acts for a
    person with its version and tools in the details (`AgentActor`; a fake agent in tests).
    Probing counts refusals made on a person's behalf; the audit log names a key by its name.
  - [x] **S4d (no migration; #537; lane B blocks):** the security overview at the top of Admin ›
    Sign-in and security. `GET /identity/security-overview` takes each tile from its own screen's
    service (MFA, SSO policy and expiry, passwords, sessions, network, keys via `key_state`,
    service accounts, seal states, the data key's date, failed and locked sign-ins), counts and
    codes only, plus the optional `SUPPORTX_DATA_REGION` (blank hides it). Weak-choice flags are
    recommendations, never enforced; the PR lists their thresholds.
  - [x] S4c: vendor support access (D-173), DONE: S4c-1 (#552: per-grant accounts, sign-in and
    session checks), S4c-2 (the access allow-list), S4c-3 (#566: the vendor support screens, the
    support account's profile, signing out when access ends) and the D-180 follow-up (migration
    0188): a grant's "Hide people's names too" tick, off by default. On, the engineer's session
    sees "Person hidden" wherever a person shows (incident parts routed through
    `useHiddenPersonLabel`, lane A's OK) and person search is refused; e-mail and phone are never
    shown. The downgrade refuses while a grant has the tick on.
- [ ] Session 5: SIEM streaming (opt-in), system log, roles from IdP groups, DNS proof.
  - [~] **S5c-1a (#620, migration 0201; REQ-SEC-014; lane B blocks, lane A reviews
    integrations): roles and support groups from directory groups.** Plan
    `~/Extravis/plans/wp-057-s5c-plan.md` (lane B's six conditions; D-186, D-187, D-188). Built:
    - **The mappings:** `idp_group_mappings` (one external group ID onto a role or a support
      group), `access_sources` (which mapping holds what) and `managed` on `user_roles` and
      `group_members`. A mapping never removes hand-made access, and managed access can't be
      removed by hand (409, AC3).
    - **`follow()`:** one function for directory sync and, from S5c-1b, sign-in. It holds a
      per-person lock; an incomplete list changes nothing; vendor support, service and
      break-glass accounts are never followed; the last tenant admin is kept (audited); every
      change is audited with its mapping.
    - **Directory sync:** it applies a changed person's whole set of mapped groups, and an empty
      set when they leave. **This fixes a bug: sync used to remove hand-made memberships too.**
      The connector's `group_mappings` JSON moved to the table (the data step keeps today's
      sync-made memberships removable); the connector API keeps its shape, plus `on_held`.
    - **Privileged access needs the tenant opt-in:** tenant admin, or a never_via_idp right
      (`identity.manage`, `audit.manage`, `audit.manage_holds`, `api_keys.manage`,
      `roles.manage`, `users.manage`), directly or through a group, and adding such a role to a
      mapped group. The opt-in needs a recent sign-in and is audited.
    - **Removing a mapping is never silent:** holders keep their access as hand-made ("keep", the
      default) or lose it now ("remove", behind a recent sign-in).
    - **The API:** `/identity/group-mappings` (list, create, holders, remove, settings).
      **SSO-source mappings** are refused as "coming soon" until S5c-1b.
    - **A stale or switched-off directory** that gives managed access is flagged on the security
      overview (`directory_access_stale`); the access stays.
  - [ ] **S5c-1b (no migration):**
    - sign-in reads the per-alias Keycloak attributes (D-187, lane B's realm PR) under the lock:
      read, clear, then apply;
    - freshness and overage, with `idp_groups_unverified`;
    - IdP-managed access only in that IdP's sessions (D-188), with the cache key per source;
    - real-Keycloak cross-tenant tests;
    - the D-188 decision file;
    - deleting `SSO_GROUP_MAPPINGS_READY`.
  - [x] **S5d (#569, migration 0189; the DNS lookup in the follow-up, D-183): REQ-SEC-010 verified
    e-mail domains, DONE.** Built:
    - adding a domain with a TXT record shown once (only its hash kept);
    - one tenant per verified domain (a partial unique index; AC2);
    - Keycloak-native routing (AC3, tested in a real Keycloak): a verified domain marks the
      organisation's domain verified through the outbox; a lapse or delete removes it on a shared
      realm and keeps the routing on a single-tenant one; a daily reconcile;
    - the 3-failures-over-72-hours lapse with a notice to admins, and the console card;
    - **the DNS check (D-183):** dnspython on the installation's own resolver (resolv.conf, never a
      public one), bounded by a query timeout, a lifetime, 20 records and a size limit per record,
      tested against a local fake DNS server (UDP and TCP). A host with no resolver says automatic
      checking isn't possible, which never counts towards a lapse;
    - manual verify on single-tenant installations only (on-prem, air-gapped; a reason, audited).
      On multi-tenant installations DNS is the way, so AC1 is met there too.
    - Open: the CLAUDE.md §3 line for D-183 waits for Haider to confirm it in lane C's session.
- [ ] Session 6: passkeys; the mobile access policy. REQ-SEC-015 (a dedicated realm per
  tenant) moved to LATER (D-165). Plan approved 2026-11-25 (~/Extravis/plans/wp-057-s6-plan.md):
  S6b first, then S6a after a real-Keycloak spike; lane B blocks both.
  - **S6b, the mobile app policy (REQ-SEC-047), migration 0206, built 2026-11-25 (draft PR):**
    - On `identity_settings` beside the web session limits; the Mobile card saves only its own
      fields under the row's version (a stale card gets 409; lane B's condition 1).
    - Server-enforced: AC1 (refused before anyone is provisioned, with the tenant's message on
      the app's return link, cleaned on save and on render; switching off ends mobile sessions
      at once), two-step sign-in on mobile, the mobile session's limits (else the web's).
    - Client-enforced, named so (the coordinator's condition 4): AC2's device unlock and
      clearing data at sign-out, read by the app from `GET /auth/mobile/policy`. The mobile
      team builds the app side (docs/architecture/mobile.md).
    - Tests: domain (11), DB (policy 7, 0206 migration), Vitest (Mobile card 2).
  - **S6a, passkeys (REQ-SEC-023):** waits for the spike; a UV-verified passkey satisfies "MFA
    required" (the coordinator, 2026-11-25); lane B writes the realm part from the spike's JSON.

- [~] **S6a's realm part (lane B, 2026-11-30; REQ-SEC-023, no migration):** the identity step keeps
  the WebAuthn registration actions on, turns the bound flow's WebAuthn second step to ALTERNATIVE
  (never weakening an operator's REQUIRED; a custom flow is skipped), sets each step's `amr` value
  (pwd, otp, hwk), sets the passwordless policy (discoverable, user-verified, no attestation;
  the RP ID set once, never re-set) and puts `amr` in the console and portal ID tokens. Unit tests
  run against lane C's 26.8.1 capture. **Open:** the passwordless browser alternative needs a flow
  restructure (its own decision); the AMR values are proven only by the private-Keycloak run.
  Log: progress-log/2026-11-30-wp-057-s6a-realm-passkeys-lane-b.md.
- [~] **S6a's sign-in part (lane C, #658, 2026-12-01; no migration):** MFA counts only when the
  sign-in's verified `amr` shows `otp` or `hwk`, never because a key is held; a password-free
  passkey is not a second factor. Where MFA is required (and for break-glass) a factor held
  before the sign-in but unused is refused (`mfa_not_used`); a tenant switch is judged the same
  way and refuses a tenant past its grace (`mfa_enrolment_due`), all logged. Ruling (c): passkey
  registration is kept off in the realm until password-free sign-in works, so no passkey-only
  holder exists; ruling (b): a factor added at sign-in beside a held credential is audited and
  the person told.
  **Follow-up, tied to item 30 (a passkey with UV as MFA):** once password-free sign-in works,
  turn `PASSWORDLESS_REGISTRATION` on and refuse a password sign-in by a passkey-only holder on a
  tenant requiring MFA (lane B's option (a)).
- [x] **Item 71, MFA and roles held through groups (lane B, 2026-12-08; branch
  `fix/mfa-group-roles`; no migration; found reviewing #825, confirmed by lane C; R1 security
  fix):** `mfa.person_mode` read only a person's own roles, so a tenant admin only through a group
  (WP-042) got their own roles' mode (for example optional) and escaped the admin policy. Now one
  rule, `policy.held_roles_clause` / `held_role_ids` (own roles, the managed ones a sign-in
  admits, and the roles of active groups they belong to), used by the policy compile and by MFA;
  a DB test asserts the two agree for every person. MFA also counts group holders on the card and
  in a policy change's recompute (`holders_by_role`), and recomputes on group membership,
  group-role and group on/off events. Sweep of direct `UserRole` reads for security decisions:
  fixed `holds_tenant_admin` (the last-admin guard now runs for group-only admins),
  `break_glass_notifications.tenant_admins` (group admins hear of security events) and
  `realtime._role_changed` (revokes group holders' live subscriptions too); already covering
  groups: `policy.holders`, `duties`, `field_access._role_sets`, `users.requester_only`,
  `roles._tenant_admin_holders`; direct on purpose: break-glass marking (an emergency account must
  not depend on a group), vendor-support grants (`require_tenant_admin`, by their own role),
  reactivation's role list and erasure (the person's own rows).
- [~] **ADM-024 (A), explain a person's access (REQ-ADM-024; lane B, 2026-12-08; branch
  `feat/adm-024-explain-access`; no migration; lane C blocks; plan agreed with lane C
  2026-12-08):** "What can this person do, and where does each right come from?"
  - One code path: `PolicyService.collect` reads what the compile reads and tags each raw grant
    with its source; `compile` is `collect(...).explained.subject`, and the domain's
    `explain_subject` is the one merge (`compile_subject` is it without origins). Unit and DB
    tests assert the explanation's grants are exactly the compiled ones for every person and
    both sources (AC3).
  - Origins: own role, default role, a support group's role (named), a sign-in or directory
    group mapping (`only_via_sign_in` when it counts only through that provider, D-188),
    department head, vendor support grant. Dropped grants say why: unknown permission, scope not
    allowed, not licensed, or covered by a broader grant (its scope named). A person holding
    nothing says why (inactive, blocked, owner blocked, support grant closed).
  - `GET /users/{id}/access/explained?source=any|no_sign_in`: `roles.manage`, never a vendor
    support account, other tenants 404, audited `user.access_explained` (the person looked at,
    never the grants); also returns the field rules (ADR-047) and the narrowed resources
    (ADR-053). Labels `access_origin.*`, `access_dropped.*`, `access_blocked.*`,
    `access_explain_source.*`, `access_rule_met.*` in en/ar/ur.
  - For lane C's (B) per-record answer: `explain_rule` (the one definition `meets` now reads)
    and `grant_predicates` (the very per-grant SQL `scope_filter` ORs).
  - Also: reactivating someone refreshes compiled permissions at the commit (the mirror of
    #823's deactivation test, lane C's note).
  - (B), lane C (branch `feat/adm-024-b-record-access`; no migration; lane B blocks, lane A reviews
    work_items): `GET /<type>/{id}/access/{user_id}?action=view|edit` on every work item type.
    The verdict is the API's own check, each grant is judged on the record by its own predicate,
    the stage edit rule is named, and fields are named only when the asker may see them (no
    record value). See docs/progress-log/2026-12-08-adm-024-b-record-access-lane-c.md.
  - (C), lane C (branch `feat/adm-024-c-console`; no backend; reviews lane A for the record
    mounts, lane B for the identity screens): the person drawer's Access tab gains "Why they
    hold this", and every work item record gets "Check someone's access" (More actions; a plain
    button on changes and releases), both for `roles.manage` only. Names and field labels only,
    never a value; right to left. See
    docs/progress-log/2026-12-09-adm-024-c-console-lane-c.md.
- [ ] **Before the first bank goes live: an external penetration test (D-211; the product owner
  arranges it; its budget goes to the CEO for approval).** The security standard is OWASP ASVS Level 2 (REQ-SEC-046); the test is by an
  outside firm before the first go-live and yearly after. Its findings go here as work items until
  fixed or accepted by the product owner.
### [~] WP-064 — Record lifecycle in the tamper-evident audit log (lane B; D-150; ADR-045, ADR-046; sessions 1-2 of 4 built 2026-11-10/11)

- [x] S1: the audit sink port in `app/shared/history.record_changes` and the audit module's sink;
  one entry per save listing all its events (route's code first, merged with the route's entry
  in the same transaction); `events` inside the entry hash only when set (migration 0122, GIN;
  older entries hash as before); the action filter, saved searches and exports match events;
  event tables for assets and the five work-item types (lane A reviewed the field lists;
  statuses by category through work_items' annotator, never stored in history); the subtype
  resolver; catalogue and en/ar/ur labels; tests (unit, DB, the history guard).
- [x] S2 (ADR-046, migration 0129): each save's entry holds two `fp1:` commitments to its
  values in record history (never the values), inside the entry hash only when set: the
  ordinary fields unsalted (they always verify, so an erasure never hides a change to them)
  and the personal fields salted; the canonical
  encoding fixed in ADR-046 with a golden vector; personal fields per record type in
  `audit/domain/lifecycle.py` (work items: free text and save reasons, subjects = requester and on-behalf
  person; assets none; people later) for lanes A and C to review; per-subject salts in
  `audit_subject_salts` (no app rights, definer functions only); the verifier reports
  verified / mismatch / erased on request (runs and the entry view; erased only when the
  ordinary half matches); erasure blanks the
  person's free text in history and destroys the salt; labels en/ar/ur.
- [ ] S3: per-category retention and legal hold (0120), sealing to about 2,000/s, the 10M run,
  the save-latency check.
- [ ] S4: the console (before/after from history beside a verified mark, a filter by record,
  file events in a record's list), e2e, docs.
- Sessions 3 and 4 moved to lane A (D-175, 2026-11-18); hand-over in lane B's notes.

### [~] User cost rates — a person's cost per hour for worklog costs (lane B; for lane A's WP-046a S3, REQ-INC-068; migration 0148; built 2026-11-12)

- [x] `user_cost_rates` (identity_access; migration 0148, down revision 0142, re-pointed at the
  queue turn): rate Numeric(12, 2) ≥ 0, the tenant's base currency when set, `effective_from`;
  RLS forced, no DELETE grant (soft delete), unique live start per person, an index for "the rate
  in force". The downgrade refuses per tenant while any rate exists (removed ones too).
- [x] Rights `users.view_cost_rates` and `users.manage_cost_rates`: no built-in role but the
  tenant admin holds them (role matrix unchanged); grantable to a custom role such as Finance (D-164, Haider 2026-11-12).
- [x] API: `GET /api/v1/users/{id}/cost-rates` (view), `POST` (view + manage,
  Idempotency-Key), `PATCH /api/v1/users/{id}/cost-rates/{rate_id}` and `DELETE` (view + manage,
  If-Match). The current and upcoming rates may change; a superseded one is refused
  (`cost_rate_superseded`), a taken start too (`cost_rate_date_taken`); a service identity
  gets `not_a_person`. Audited as `user.cost_rate_changed` (old and new rate and start), and every read of a person's rates as `user.cost_rate_viewed` (D-164: which rates were shown, never amounts; the worklog cost snapshot through the port is not a view). History
  on the rate; the person's own history gets the rate's ID only. Event
  `identity_access.user_cost_rate.changed` (IDs and the kind of change) on the `user_cost_rates`
  list channel (users.view_cost_rates). Never in the person record, lists, search, exports or
  /me (tested).
- [x] Read port `app.modules.identity_access.cost_rate(session, user_id, at) -> Decimal | None`:
  the rate in force at `at` (aware, else ValueError), through RLS, no permission check (for
  snapshots; the caller gates who sees money).
- [x] Console: the person drawer's "Cost per hour" tab (view right only), with set, change and
  remove for the manage right; live; en/ar/ur.
- [ ] **Follow-up when lane A's `CostRates` port is on main:** add
  `work_items/service/cost_rate_port.py`, the adapter calling `identity_access.cost_rate`. Not
  built here, since lane A's port (default None) is not on main yet.
- [ ] No people admin guide exists yet: the cost rate line goes in when one is written.

### [~] GDPR person erasure and export (lane B; D-171; ADR-052; audit gap #12; S1, S1b built 2026-11-14)

- [x] S1 (migration 0161): `person_erasures` (RLS forced, one open erasure per person, four-eyes
  check), legal hold and erased columns on `users`, DELETE on `user_cost_rates` and
  `list_settings` for the erasure; rights `people.erase`, `people.export` (declared; export is
  S3), `audit.manage_holds` (tenant admins only); legal hold routes; request, approve, reject,
  list and get; **approval always refused with `erasure_report_unavailable` until S1b**, and the
  job refuses an erasure without a report too; the job (steps 0-7, one transaction per step and
  per port batch, resumable, codes only, the schedule `identity_access__person_erasures` with
  backoff and expiry); the `PersonData` registry (`REQUIRED_PORTS`, bands, `ErasureBatch`) and
  lane B's ports (identity_access, organization, audit, files, action links, list settings);
  the shared D2a marker `erased_on_request`; labels en/ar/ur; tests.
- [x] S1b (migration 0164, 2026-11-14): the mentions report (D-171 a): the `PersonMentions` port
  and `REQUIRED_MENTION_PORTS`; `person_erasure_mentions` (RLS forced, found/redacted/left) and
  the report review columns; the report built by the erasure schedule in batches; approval
  refused while the report is incomplete (`erasure_report_unavailable`) or not reviewed
  (`erasure_report_not_reviewed`); review, mentions list, passage (own rights, audited) and
  redaction (marker, version, history without text, audited per mention) routes; lane B's ports
  (other people's profiles, file names, asset notes); labels en/ar/ur. Approval stays refused in
  practice until S2: the required list names S2's modules.
- [x] S1b: the definer functions `history_redact_field` (only a redacted mention's own field;
  fingerprinted rows kept and counted) and `audit_erase_profile_history` (after `erased_at`,
  step 6), in 0164 on #500's helper.
- [x] Signed history redaction (0167, ADR-046 addendum): fingerprinted history rows blanked too,
  their digests kept in `field_change_redactions`, the verifier's `redacted_on_request` status
  (never `verified`; needs the logged redaction), `fingerprints_redacted` per run;
  `SIGNED_HISTORY_REDACTION` on. The refusal stays for any row still kept.
- [x] S2: lane A's and lane C's ports (each adds its module to `REQUIRED_PORTS`) and mentions
  ports (work_items.references, work_items.owned, integrations, knowledge, announcements); a
  retry action for a failed erasure; the erasure screens (report, passage, redaction).
  - [x] Lane C's ports (migration 0165, 2026-11-14): `knowledge` (votes deleted; topics and
    articles to the successor; never-submitted drafts blanked and soft-deleted, and articles
    left empty with them), `analytics.recipients` (band 100: out of others' schedule recipient
    lists), `analytics` (favourites, preferences, exports with their files, private dashboards
    deleted; shared dashboards, reports, folders moved; schedules moved and paused as
    `owner_changed`), `announcements` (follows, dismissals deleted; owned ones moved), `ai`
    (band 900: their AI call text cleared, rows kept as the usage and cost record, D-131;
    then the vectors of the records they requested, via lane A's `records_requested_by`). Every moved object raises its ordinary event (rule c).
    0165 grants DELETE on four tables; `tests/test_erasure_deletes.py` fails on any other hard
    delete of them. Labels en/ar/ur.
  - Summaries: the ai erasure consumer already deletes them (D-131).
  - [x] Lane C's mentions ports (migration 0168, 2026-11-14), both in `REQUIRED_MENTION_PORTS`:
    - `knowledge`: every article version (title, body, keywords, change, internal and reject
      notes), others' feedback comments, withdrawal reasons, topic names and descriptions.
    - `announcements`: title and body.
    - Published versions are frozen (0036). 0168's `kb_redact_version` changes their title,
      body or keywords only for a redacted mention of an open erasure, only into the old text
      with the marker in place (checked in SQL). The freeze lets it through only as the
      function's owner with a one-row transaction flag that it clears at once.
    - History names the field only (`erasure_redaction`); saved events raised; search follows
      (a computed column); too long refused; passages follow the article screen's rights.
- [x] Erasure screens (lane B, 2026-11-17, no migration):
  - Admin › Erasures: the list and the record (Summary, Mentions report with the passage on demand, History; Approve, Reject, Withdraw).
  - PersonDrawer › Privacy: legal hold, and the request drawer with files to keep.
  - Two reads: `GET /people/{id}/legal-hold` (the hold or erasure right) and `GET /people/{id}/uploads` (`people.erase`; metadata only, cursor paging, each page audited).
  - The e2e and the Visual matrix run on a mocked API only. No real erasure runs until Haider says go.
- [ ] Follow-up: "files to keep" shows the owner type only (`file_owner_type.*`), not the record's number (INC-12). It needs a display-ID answer on the files owner port in every owner module (the coordinator, 2026-11-17).
- [ ] S3: the export job (`export_person`, `ExportWriter`, the ZIP).
- [x] Mention polish (lane B, 0170): trashed rows for `people.erase` holders in lane B's ports;
  short one-word names flagged, never stored; task mentions say they reach the record's task
  history; task-history phone match per digit run.
- [x] Assets erasure ports (lane B): off open audits, future bookings cancelled; open
  assignments and loans stay open, the approver sees `holdings` and the asset team is told once;
  a guard test requires a port or a stated exemption for every module naming people.
- [x] Directory sync skips erased people (LDAP and Entra): never written back, revived,
  deactivated or adopted; counted `person_erased` (lane B; approval gate lifted with it).
- **S2, lane A's ports (0166; lane B blocked):**
  - `work_items.references` (150): follows, record roles and board seats removed; chairs to the
    successor; open tasks unassigned; pending approvals to the approval administrators
    (`approver_erased`), never granted, with a required notice (the change fallback notice made
    required too); their address off kept-informed lists and other messages' to/cc.
  - `work_items.owned` (550): list settings, reminders, timers, drafts, private views and
    personal reply templates deleted; shared ones to the successor; records they requested
    lose the requester's text (subject the reserved marker, description, custom free text and
    answers blanked); open records assigned to them back to the group's queue.
  - `notifications` (560): deliveries, entries, rule mentions and preferences.
    `integrations` (570): mail they sent cleared (ledger kept), block rules naming them removed.
    `automation` (580): availability and round-robin rows; owned rules, triggers and workflows to
    the successor. `sla` (190): nothing of theirs (IDs point at the anonymised row).
  - 0166: DELETE on eight private tables, guarded so only the ports delete; `approver_erased`;
    two requester indexes built concurrently. `work_items.records_requested_by` (#504) for
    lane C's ai port.
- **S2, lane A's mentions ports (no migration; lane B blocks; plan and six conditions agreed):**
  - `work_items`: the record's own text (subject, impact details and free-text custom fields
    as plain text; description, resolution and a problem's analysis and review texts as rich
    text), its conversation, tasks and worklogs, in bounded phases (`phase|after`). On a record
    the person requested, the fields their erasure blanks are skipped; its replies, tasks and
    worklogs are still searched (D1a). Fields are named as the field catalogue names them.
  - Redaction: `work_items.redact_fields` (version, history naming the field only, the search
    text recomputed, the usual update event), and for entries and parts the new
    `work_items.conversation.redacted` and the usual `part.changed`. The registry blanks the
    older history itself.
  - Passage: the record's own read (its scope, field rules and older gates); entries and parts
    need the parent record's view.
  - `integrations`: fetched mail's subject only (a row is named by a UUID made from its key),
    mail they sent skipped (their erasure port clears it); the passage needs the email
    connector right.
  - A 100k-record timing test: each find batch p95 under 500 ms with no pre-filter.
- **`service_catalog` erasure port (no migration; lane B blocks; their readiness check):**
  catalog items' owner, named approvers and backup approver pass to the successor; the default
  technician and a planned task's owner are cleared (the group takes them). Band 500 (520), a
  bounded batch per call, history with reason `erased_on_request` and the usual item event.
- **D-171 starter item** "Personal data request (export or erasure)": a draft in People and HR,
  handled by an administrator in Admin › People › Personal data (internal tasks); en/ar/ur.
- The export (S3) and the erasure follow-ups moved to lane A (D-175, 2026-11-18).

### [~] WP-048a — SLA, routing and rules for Release 1 (lane A, 2026-12-04; S1-S4 built)

Trimmed for R1 (coordinator, 2026-12-04). Migrations 0229 (S1), 0230 (S2), 0231 (S3).

- [x] **S1** — SLA by site, breach reasons, the escalation-message switch, the approval pause
  (#747, 0229).
- [x] **S2** — the request's SLA source, the strictest due date on merge, re-applying a new
  policy version as a background job, pause detail; D-205 priority recalculation (#757, 0230).
- [x] **S3** — routing by the site a group serves (REQ-ASG-013), failing-rule alerts and the run
  log (REQ-RUL-027), automation rights by area (REQ-RUL-031), every R1 type in Admin › Automation
  (REQ-RUL-008) (0231; lane B blocked the rights).
  - The failing-rule threshold (3 failures in 60 minutes, told once an hour) is a constant in R1;
    it becomes a tenant setting later (coordinator, 2026-12-06).
  - The run log is live (rule c): it follows the record type's list channel (runs that changed a
    record) and `automation_runs_<type>` (#824: no dot in a list name; failed or partly failed runs, outbox event
    `automation.runs.changed`, record type only). Known gap: a run that changed nothing and did
    not fail does not refresh an open run log until the next change or reopen.
  - Polish (coordinator, 2026-12-06): a read-only badge on routing rules that use a field the
    viewer cannot see. The save-time check already refuses new or edited ones.
  - Rule-step "could not assign" notices go to the record type's area admins too.
  - Polish: a record's own run log (`GET /automation/runs?record_id=`) for area admins.
  - Confirmed by reading (lane B, 2026-12-06): sealed custom fields are offered to rules, so a
    condition or set value on one is stored in clear in the definition's JSONB, and the
    automation read routes return it unmasked. Matching and writing work (rules see opened
    values). Option A for R1 (refuse sealed fields in rules, mask on read, scan existing ones)
    is with the coordinator.
- [x] **S4** — the life cycle editor (no migration):
  - REQ-WF-006: a draft also names a status no move leads to from the first status, a life cycle
    that never reaches resolved or closed, and a move through a turned-off status. They block
    publishing only, as every other problem; published versions are never re-checked. Every
    built-in life cycle passes them (a test). The problem list marks the moves it concerns.
  - REQ-WF-007: a read-only diagram above the table of moves (Admin › life cycle › Show the diagram),
    from the same live data, mirrored in RTL, axe clean (e2e `lifecycle-map.spec.ts`).
  - Post-R1 (coordinator, 2026-12-08): editing moves on the diagram; the table stays the place
    to edit, and the keyboard and screen-reader path.
- [~] **REQ-SLA-006 update cadence (lane A, 2026-12-09; migration 0241; reviews: lane C console,
  lane B migration):** a public update at least every so often, per priority.
  - Each window is a round of the record's `update` clock. A staff member's public reply or public
    note meets the window and opens the next; a private note, an automated note or the
    requester's reply never does.
  - A missed window is an update breach, and its levels run. Breaches are counted apart from
    resolution breaches (`update_breached`, `update_sla_state`, `update_due_at` and
    `last_public_update_at` on the record).
  - It pauses with the record's SLA clock and stops on resolve, close or cancel. A reopen opens a
    fresh window.
  - The first window opens when the SLA applies, at the record's creation (D-222, Haider's
    item 78).
  - Log: progress-log/2026-12-09-sla-006-update-cadence-lane-a.md.
- [~] **REQ-RUL-026 S1, configuration history and restore (#863; 2026-12-09; no migration).**
  - Kinds: business rules, triggers, routing rules, notification rules and SLA policies.
  - What it does: versions, a version against today in words, and restore (If-Match, a
    confirmation listing what changes, audited `<kind>.restored`, through each kind's own save).
  - The shared helper is `app/shared/history/config.py`; lane B reviewed it.
  - Log: progress-log/2026-12-09-rul-026-config-history-lane-a.md.
  - Post-R1 (REQ-RUL-026, the coordinator):
    - workflow and life-cycle draft history, diff and restore into the draft;
    - workflows, webhooks and connections join only after registering their secret paths;
    - actions, targets and levels shown in words in the diff (R1 shows a count).
  - Post-R1 (test setup owner): the whole admin vitest run times out in a few files, different ones
    each run (likely load); each passes alone (coordinator, 2026-12-09).

### [x] WP-048b — Visual workflows: designer and durable runtime (lane C; ADR-043; sessions 1-5 built, #233, #374, #379)

Full-build plan: REQ-WF-008..029 (file 03 §15). Plan approved by the coordinator 2026-11-05.
Numbers: ADR-043; migrations 0105 (S1), 0106 (S2), 0107 (S3, if needed); D-146 (approval chair).

- [x] **S1 — the runtime core (#233).**
  - ADR-043, reviewed by lanes A (§6 work_items touch points, §7 the shared action library)
    and B (§8 the guarded HTTP client, the run-as identity).
  - Definitions and validation (`domain/workflows.py`): the node registry, problems named by node
    or link, the Appendix A limits.
  - The interpreter (`domain/interpreter.py`): a pure step function with tokens, joins, waits
    (overtaken and timeout outputs), timers, commands whose results choose the output, and the
    loop and step limits. 49 automation domain tests.
  - Migration 0105: workflows (with start templates), versions, instances, steps, all with RLS.
  - The runtime (`service/workflow_runtime.py`): start and run, with commands through the
    record type's `run_command` port. work_items implements it through its public services, as
    the workflow's run-as identity; history names the workflow through `history.automated`.
  - The run-as identity: a service identity per workflow, with source "workflow"
    (UserCreatedV4). Roles come only through the guarded path, and a never-list (tenant_admin;
    identity, role, user, preview and API-key management) holds on every path. Lane B approved.
  - Wakers: the `automation__workflow_events` consumer (record changes, template starts) and the
    `automation__workflow_wake` minute sweep; Temporal's `WorkflowInstanceWaker` with
    `workers/workflow_timers`, signalled by `automation__workflow_scheduler`.
  - Admin service and API `/automation/workflows`: create, draft with problems, publish, enable,
    start templates, start on a record, instances and their log; `workflows.manage` and
    `workflows.run` behind the `workflows` licence feature.
  - The trigger action "start a workflow" (REQ-WF-010 AC2; lane A reviewed): checked on save,
    its own savepoint, refusals logged by code; a loop guard through the shared
    `app/shared/events.caused_by` (a workflow command's events name the instance as their cause).
  - Lane B's chart (#268, after #233): a `workflowTimers` Deployment beside slaTimers with
    Temporal.
- **Two PRs (coordinator, 2026-11-06):** S1 lands alone on #233, so lane B's chart (#268) can
  follow; S2-S5 go on a new PR from main after #233 merges. Within S2, the guarded HTTP client is
  its own commit for lane B's review; the function node is the runner port only (§6.7).
- [x] **S2** — built on backup/wp-048b-s2; the PR opens in 0106's migration turn (after 0123).
  - Variables, retries and error outputs, sub-flows (S2a); D-146's chair in the shared level
    outcome and the approval settings (S2b); the guarded HTTP client, reviewed by lane B (S2e).
  - **Approval node:** one level on the record (purpose `workflow`, naming the instance and
    the command); people, groups or roles; administrators when nobody can be named; the chair
    breaks a tie. The decision continues the node through the outbox
    (`automation.command_finished`). Offered on SRs, releases, problems and changes.
  - **Task node:** a checklist of 1-20 tasks with an owner and a due date in working days;
    all done continues it, a canceled or removed task takes its error output.
  - **Function node:** the runner port only, run by a worker (§6.7); offered with SANDBOX and
    CUSTOM_FUNCTIONS and a registered runner (no runner ships: ADR-011).
  - **Webhook node:** one call through the guarded client from a worker, with an idempotency
    key; the status can be kept as a variable.
  - **Notify node:** through the one notification engine (lane A's design): a
    `workflow_audience` resolved at send time, access checked per recipient, the node's own
    words; incidents first (lane A adds SRs and problems after).
  - 0106 adds `work_item_approvals.workflow_command` and the task pair; the downgrade refuses
    while any are set (rule 5h).
  - For lane B's security review: named workflow approvers decide by being named (as stage
    approvers), the egress use, the function port, NotificationCategory.WORKFLOW.
  - Open: run-time error codes (`webhook_*`, `task_canceled`, …) get labels with S4's
    instance view; a task owner that does not exist is refused by a foreign key, not a code.
- [x] **S3** — built on feat/wp-048b-s3 (backup/wp-048b-s3); one PR from main, opened in 0107's
  migration turn (after 0130). Session log: progress-log/2026-11-11-wp-048b-s3-lane-c.md.
  - **S3a, stop, restart, retry (REQ-WF-025 AC2, REQ-WF-026):** on a record, in the workflow domain
    (`domain/operations.py`), audited. Canceling a record stops its workflows (lane A's hook).
  - **S3b, the overview and bulk jobs (REQ-WF-025):** runs by workflow, state and node, failures
    with node and error. Bulk retry and cancel are background jobs (`workflow_jobs`, migration
    0107): a savepoint per run, each result kept, live on the queue channel.
  - **S3c, versions and migration (REQ-WF-021, -027):** runs stay on their version. A migration
    maps occupied nodes; unmapped runs stay and are listed; a dry run changes nothing; the record's
    history shows the version move. Versions show who published and the live runs per node.
  - **S3d, copy, export, import, delete (REQ-WF-027):** a copy is an independent draft. Export and
    import within one tenant give the same definition. Import refuses another tenant's file, other
    shapes, files over 1 MB and template IDs that aren't here. A workflow with live runs is never
    deleted.
  - **S3e, test mode (REQ-WF-022):** the same `advance()` on a record's facts or sample values, in
    `workflow_test_runs` (0107). Commands are shown and answered by hand; timers fire on the run's
    own clock. Nothing reaches the record, its history or the outbox. One live call per run, for a
    webhook or notify node on a record: workflows.manage only, audited with who, node and record.
  - Cross-tenant import is out of scope (coordinator, 2026-11-11). It needs an ID-mapping step
    (templates, people, groups) later.
- [x] **S4** — the designer, test mode and the record's Workflows panel (feat/wp-048b-s4, backup
  branch backup/wp-048b-s4); one PR from main, no migration. Session log:
  progress-log/2026-11-11-wp-048b-s4-lane-c.md.
  - **packages/flow:** @xyflow/react 12.12.0 (companions listed in the PR), the definition ↔
    canvas mapping (a saved definition re-opens to the same diagram, both directions), positions
    stored left to right and mirrored in RTL, an in-house layered layout (no dagre or elkjs),
    undo/redo history (100 steps).
  - **The list** (Admin › Workflows, template C) and **the designer** ("template A header + canvas
    body"):
    - palette (drag, or a button that places the step below the selected one);
    - canvas with labelled, always-visible handles;
    - details with forms for if, switch, notify, timer, wait and set status, plus "Advanced";
    - link details with a clear delete;
    - an outline that builds and unlinks by keyboard (REQ-WF-028 AC1);
    - problems that select their step;
    - save, publish, enable;
    - live on the workflows channel.
  - **Server:** the palette (`node-types`), outputs from the registry (`node-ports`), workflow
    changes on the list channel, typed created responses.
  - **Test mode panel (REQ-WF-022):**
    - a run on a record (display ID) or on sample values;
    - each step answered by hand, a described change, the clock moved on;
    - the path taken and the current step on the canvas (`current_nodes`);
    - the one live call behind a confirm that says it is audited.
  - **The record's Workflows panel (REQ-WF-023, -024, -026)** on incidents, requests, problems,
    changes (placement agreed with lane A) and releases:
    - the diagram with the path and the current step, and the log to the second;
    - a failure banner in words;
    - retry, run again and stop.

    Its endpoint is gated by workflows.run and the record's own view rule (404); the instance
    log got the same gate. Every run-time failure code has a label (tested).
  - **Visual matrix:** admin-workflows, admin-workflow (+ outline), incident-workflows; the
    off_screen check skips controls inside a strip that scrolls sideways.
  - **Bundled (coordinator):**
    - the "Book value by cost centre" and "Total cost of ownership" reports (asset money
      measures, listed only for assets.view_financials);
    - the release downtime delete asks first (lane A's #377).
- [x] **S5** — the runs overview, versions and moving runs, skip, waiting longer than, e2e and
  guides (feat/wp-048b-s5, backup/wp-048b-s5; one PR from main, no migration). Session log:
  progress-log/2026-11-11-wp-048b-s5-lane-c.md.
  - **S5d, skip a failed step (REQ-WF-024 AC2):**
    - goes on through the failed step's "next" output only; a step that decides its own path
      is refused with skip_without_next;
    - POST /instances/{id}/skip: If-Match, may_edit, audited (who, step, record);
    - "Skip this step" on the record panel, behind a confirm.
  - **S5b, waiting longer than (REQ-WF-025 AC3):** `waiting_over_hours` on the overview. It
    reads the last step on workflow_steps' tenant-first primary key, backwards (EXPLAIN checked
    in a test), so no index or migration.
  - **S5a, Admin › Workflows › Runs (template C):**
    - filters for state, record type, workflow, step and waiting longer than;
    - failures in words;
    - a run's record named and linked only for those who may see it, via a read-only `labels`
      port that lane A agreed (rule 8);
    - bulk retry and cancel (with a reason) as jobs, one per workflow, at most 1,000 runs, with
      live progress; the job's audit keeps its kind, run count and reason.
  - **S5c, versions and moving runs (REQ-WF-021):**
    - the designer's Versions tab: who published each version, when, and its live runs;
    - the move dialog maps each occupied step, then a mandatory dry run, then the move as a job;
    - new: `versions/{n}/steps` and the overview's `version_number` filter.
  - **S5e, e2e and guides:**
    - docs/guides/workflows.md;
    - e2e/tests/workflows.spec.ts: a workflow built by keyboard and run on an incident, a test
      run's timer, a failed step skipped;
    - Visual matrix screens for Runs and the versions dialog.
    - **Not a journey:** a webhook failing at its receiver needs the consumers worker and a test
      receiver in the e2e stack. The DB tests cover it (test_workflow_webhooks.py); an e2e
      journey waits for an e2e receiver (follow-up), never a retry loop (the coordinator).
- **Follow-ups noted:** a workflow note in the recipient's language (S2 note templates); the
  `users.preview` test once that permission lands (lane B).

### [~] WP-053 — CMDB (lane B; plan wp-053-cmdb-plan-lane-b.md; built 2026-11-16 to 12-08; REQ-CMDB-022 waits for WP-054)

- [x] **Session 1, the foundation (migration 0173, down revision 0169; REQ-CMDB-001..005, 031,
  024's write side; D-172):**
  - CI types in a tree (built-ins by label, a tenant's own with en/ar/ur names); a type in use
    is never removed (409 with counts); built-ins keep their code and place.
  - No CI attributes here (no second custom-field system, §6.6): a follow-up gives the metadata
    module a type-subtree scope, and CIs use metadata custom fields (`cmdb_cis.custom` is kept).
  - Erasure waits for the CMDB mentions port: `cmdb` is in `REQUIRED_MENTION_PORTS`.
  - CI states, active or end of life; pickers leave end-of-life CIs out by default (setting).
  - CIs (`CI-n`): create (Idempotency-Key), edit (If-Match, the ConflictDialog keeps an open
    edit), copy, change type, trash and restore (both confirmed), history, a snapshot in
    `cmdb_ci_versions` after every save (append-only for the app, never pruned: D-172 c).
  - CIs from up to 100 assets through the assets module's `asset_refs` only.
  - Rights: `cmdb.view`, `cmdb.edit`, `cmdb.delete` with scopes all, site, group (owning or
    managing group), own (D-172); `cmdb.add`, `cmdb.configure`; `cmdb.manage` (reserved before
    S1, keys unchanged) still covers add, edit and delete.
  - Events `cmdb.ci.created/updated/deleted/restored`, `cmdb.config.changed`; realtime
    `t:{tenant}:ci:{id}` and the `cmdb` list channels; audit entries for configuration changes.
  - Public interface `can_see`, `ci_refs` (`CiRef`, hidden or gone marked) and the picker.
  - Erasure port `cmdb` (band 500): owned CIs move to the successor; in `REQUIRED_PORTS`.
  - Console: CMDB home (template C, type tree filter), CI record (A), new CI (B), setup page
    for types, states and settings (E, `/admin/cmdb`).
- [x] Open from S1, since closed: the CMDB mentions port, with snapshots redacted by a definer
  (0176, #533); CI custom fields through metadata's type-subtree scope (0175, #535); the ADR-047
  field catalogue for CIs (#550). The CI's "owned by" is its owner group (REQ-CMDB-002), so no
  person picker is needed.
- [ ] Still open from S1: list followers aren't told when a CI leaves their site or group.
- [x] **WP-053 close-out (lane B, 2026-12-14; audited against parity file 07).** Every V1 CMDB
  requirement is built except REQ-CMDB-022, with the PR that built it:
  - REQ-CMDB-001..005 (types, records, states, create/copy/change, lists and views), 024
    (version history) and 031 (permissions): #524 (S1);
  - 006..009 (relationship types, add/remove, the map, business views): #546 (S2);
  - 010, 011 and 030 (impact by depth and direction, one impact service, restricted items on maps
    and paths): #563 (S3b);
  - 012 (live health from MonetX): #640 (S6) and #746 (chips on CIs and maps);
  - 013 and 014 (topology import; what disappears is stale, then ended, never deleted): #640;
  - 015 and 016 (sync rules from assets and discovery; the source of each attribute): #574 (S4a);
  - 017 and 018 (merge duplicates; import CIs and relationships): #577 (S4b);
  - 019 (associations with counters): #605; 020 (downtime records): #608 (S5b);
  - 023 (rules, triggers and notifications on CIs): #615 (S5d);
  - 025 and 026 (baselines, compare): #641 (S7b);
  - 029 (fine-grained access): #560 (S3a) and #753 (the state criterion);
  - 032 (report sources): #606 (S5a);
  - monitoring problems into incidents (REQ-INT, through cmdb): #660, #680.
  - **Not built:** REQ-CMDB-022 (contracts on CIs). It needs contracts, so it's built in WP-054.
    021, 027 and 028 are LATER.
  - Built isn't counted as done until a QA round passes it (the coordinator, 2026-12-14). Round 4
    (12-12) covered the CMDB list and a CI's Details, Map and Impact tabs only. **Not yet
    QA-covered:** 001 (CI types admin), 003 (states admin, and end-of-life hidden from pickers),
    004 (copy a CI), 006 and 007 (relationship types, adding and removing relationships), 009
    (business views), 012 to 014 (MonetX health, topology runs, a CI going stale and ended: on the
    fixture), 015 and 016 (sync rules, the source of an attribute), 017 (merge), 018 (import), 019
    (associations), 020 (downtimes), 023 (rules and triggers on CIs), 024 (the history tab), 025
    and 026 (baselines and compare), 029 and 030 (access rules, restricted items on the map and
    impact), 032 (CMDB reports), and the monitoring problems admin page.
- [x] **S5a's reports home (lane C, after #606; REQ-CMDB-032, REQ-RPT-015):**
  - a CMDB tab on the reports home, holding both sources' built-in and saved reports;
  - two built-ins, "CIs by type and state" and "CI relationships";
  - the count measure for `cmdb_ci` and `cmdb_relationship`: without it, neither source could
    run a report;
  - labels in en, ar and ur;
  - a DB test: the CI total is the reader's list total, and a link to a CI they may not see is
    not counted.
- [~] **S6 — MonetX health, backend (lane B, migration 0207; REQ-INT-040..042, REQ-CMDB-031):**
  the new `monitoring_integrations` module: connections (`monitoring.manage`), the GET-only
  MonetX client through `shared/egress`, hourly topology import through cmdb's public
  `monitored_*` functions (source `monetx`, stale then ended), and `GET /monitoring/health`
  (visible-only, a 15 s single-flight cache, a breaker per connection, the state code only in
  realtime). Built on the OpenAPI fixture plus FakeMonetX (D-172 d). Log:
  progress-log/2026-11-25-wp-053-s6-monetx-health-lane-b.md. **Open:** the health chips (own
  PR, lane C's design); the token's expiry once MonetX documents one.
- [~] **S7a — MonetX problems into incidents, backend (lane B, migration 0208; REQ-INT-043,
  -044):** a signed webhook at `/monitoring/webhooks/{tenant_id}/{connection_id}` (the tenant from
  the URL only, no cross-tenant read; the shared signer, two-secret rotation, ±5 min, delivery IDs
  kept a day, one fixed 401 with the same HMAC work for anything unverified, limits per address
  and per connection; the URL isn't a secret, the signing secret is), a 5-minute
  cursor catch-up (at most 7 days back), and one idempotent handler by (connection, problem,
  version) that makes the incident through work items' entry point as the policy's service
  account. Policies per connection (`monitoring.manage`; enabling checks the account's rights);
  D-194 basic scope: no screening or simulate, a severity → priority map and a host group →
  support group map with a fallback (devices' `host_group`, 0208), recovery resolves untouched
  by default (Haider, 2026-12-01). `monitoring_problems` keeps IDs
  and codes, never the title. Log: progress-log/2026-12-01-wp-053-s7a-problems-lane-b.md.
  The adapter over #647's entry point is registered at startup (0208 now follows #647's 0210).
  The admin screen (connections, webhook, D-194 mappings) is in. **Open:** an "unmapped device"
  note (not in #647's closed note codes); a catch-up right after the breaker closes.
  **Post-R1:** sign the delivery ID with the body (lane C's #660 note 1), so a replayed body
  can't arrive under a fresh delivery ID inside the five-minute window.
- [~] **INT-045 — MonetX scope by site (lane B, migration 0227; REQ-INT-045, Release 1 part):**
  sites only. AC1 needed no code: health already answers only for CIs the reader may see, and
  topology places each CI on its site through the connection's `site_map` (a DB test proves a
  site-scoped `cmdb.view` reader). AC3: `monitoring_policies.default_site_id` (checked through
  organization's `existing_unit_ids`, 422 `site_not_found`); a problem's incident takes the
  first mapped site of its devices' host groups, then of its own groups, else the policy's
  default; work items' entry point sets it on create only and drops a site gone since with the
  note `external_problem.site_unknown` (lane A's file, rule 8 OK); `GET
  /monitoring/connections/{id}/unmapped-groups` and a console panel that maps a group in place.
  Log: progress-log/2026-12-04-int-045-site-scope-lane-b.md. **R1 note:** AC2 ("customer B's
  problem makes customer B's incident") is not applicable until customers exist: SupportX has no
  customer entity yet (coordinator's ruling; Haider's item 48, 2026-12-04: fine for R1, and a
  customer concept is needed for MSP customers later). **Open:** the unmapped list refreshes on the
  tenant's monitoring signal (connections, topology runs, policies), not on each problem handled.
- [~] **INT-047 — Open in MonetX (lane B, migration 0228; Release 1, D-196).** MonetX has no
  stable deep links yet (the coordinator's ruling (c), 2026-12-04): each connection keeps a
  problem and a device link template (`{problem_id}`, `{host_id}`) an admin sets, validated as
  http(s) on the connection's own host and port, values percent-encoded; `GET /monitoring/links`
  for CIs and incidents (viewer's visibility); the CI page's "Open in MonetX"; `MonetxLink` for
  lane A's incident page. Haider is asked for real URL entry points in MonetX (then defaults).
- [~] **R1 asset/CMDB gap audit, batch B (lane B, 2026-12-04, no migration; REQ-AST-047, 051,
  052, 053, REQ-CMDB-029):** every AC of AST-047, 051, 052 and 053 was already met (WP-049b S4a-c);
  closed here: CMDB-029 AC2 (a person narrowed by a fine-grained rule followed the whole asset or
  CI list channel, which names every changed record: now they follow only the list's ID-free
  signal channel and refetch through the API; the booking message on the tenant channel no longer
  names the asset), plus tests for what had none: a printer-only technician end to end (list,
  both pickers, report source, 404, their access page, no laptop event:
  tests/db/test_cmdb_029_printer_scope.py), 300 assets moved with the life-cycle refusals listed
  and left unchanged and progress per batch (051 AC1-2), the PO link kept on a merge (052 AC1);
  unit tests app/modules/{assets,cmdb}/tests/test_live_list_narrowing.py. **Open:** CMDB-029's
  global search (no search module exists; the state criterion is closed below), user-attribute criteria ("their own department") and advanced
  field/operator/value criteria (ADR-053 follow-up, large); AST-051's bulk depreciation, scan now
  and loanable as a job (the synchronous call takes 50), "select all N"; AST-052's licence
  allocations moving to the survivor (licences not built; loans and bookings done, below); AST-053's field mapping, imports of licences,
  contracts and POs, and Appendix A's 50 MB with no row cap (interim 25 MB and 20,000 rows).
  **AST-047 follow-up (lane B, 2026-12-06, no migration, no API change):** the console's column
  chooser (add, order with buttons, remove; per view in the shared list-settings store, which
  already kept `columns`; money columns only with `assets.view_financials`; tag first and pinned,
  name always shown) and renaming a saved view (PATCH with If-Match; a 409 says so in the drawer
  and keeps the name typed) are closed; a saved view keeps the columns shown. **Open:** sharing
  asset views with groups.
  - [x] **REQ-AST-004 AC3, Release 1 slice (lane B, 2026-12-06, no migration):** "a custom field
    can be filtered on in asset views and exported". The asset report source now carries the
    tenant's live custom asset fields (choice, yes/no and person group; sensitive or sealed
    fields are withheld), with `asset.custom` / `asset.custom_field` names for files, and
    `cmdb_ci.custom_field` for CI export headers. Analytics (lane C's module, coordinator
    approved, lane C reviews): a multiple choice in a records export names each choice and joins
    them, for incidents, CIs and assets alike (it printed the list of codes). The console asset
    list has a "custom field = value" control (pages/assets/CustomFieldFilter.tsx), ANDed into
    the list filter and carried into save-as-view, the export and select-all; the export adds
    the custom columns within the 40-column limit and names any left out. DB tests written, not
    yet run in a slot: tests/db/test_asset_custom_filters_api.py, test_asset_reports.py (export),
    test_cmdb_reports.py (CI headers). **Post-R1:** the full FilterBuilder on the asset list.
    **Open (lane B):** `/cmdb/cis` cannot filter on custom fields (found by lane A with #760).
    The person custom field's filter (text compared with a uuid, refused by PostgreSQL) was
    fixed by lane A's #760; its test here now runs plainly. The console's simple filter still
    leaves person fields out (picking a person needs a search: post-R1). **Open (lane C, reports screen):** pages/reports/names.ts
    names custom fields from incident fields only, so an on-screen asset or CI report using a
    custom field reads "Unknown value" (files are named by the server). **Question for Haider:**
    do custom currency fields on assets fall under D-157 (costs only with
    `assets.view_financials`)? Nothing built for that yet.
- [x] **REQ-AST-052 Release 1 — loans and bookings move on merge (lane B, branch
  feat/ast-052-merge-loans, 2026-12-05; no migration):** the duplicate's open loan and live
  bookings (booked, not yet ended) move to the asset kept in the merge's transaction instead of
  refusing it. The borrower (or the department lent to) then holds the survivor, put in use as a
  new loan puts it, so "my assets" shows it with its due date; the duplicate's holder is cleared
  through the holder path a return uses (holding ended, history), without the automatic move to
  stock, so a restore never brings back a second held copy, and its pending acknowledgements are
  withdrawn (soft delete, event; answered ones stay). A survivor held by someone other than the
  borrower refuses the merge (409 `asset_merge_survivor_held`); held by the same borrower, only
  the loan moves. Each moved loan and booking gets a
  history line (`asset_merged`, the merge's request source) and a new event
  `assets.loan.moved` / `assets.booking.moved` through the outbox (new types: a new `change`
  value would have broken the published schemas), routed to the existing loan and booking
  realtime handlers (tenant, asset and the borrower's own channel). Refused with nothing changed,
  409: `asset_merge_both_on_loan` (the survivor is lent too), `asset_merge_booking_clash` (a
  moving loan or booking shares a moment with one of the survivor's bookings, named by its
  dates) and `asset_merge_loan_clash` (a moving booking over the survivor's open loan, named by
  LN and due date); `asset_merge_on_loan` and `asset_merge_booked` are gone. Returned loans and
  lapsed, cancelled or handed-over bookings stay on the merged asset as its history. The preview
  returns `moving {loans, bookings}` and `refusal {code, params}`; the console dialog says what
  will move (en/ar/ur, plurals) or what is in the way and holds Merge back, refetching live on
  loan and booking changes. The `asset.merged` audit entry gains `loans_moved` and
  `bookings_moved`. Tests: app/modules/assets/tests/test_merge_holds.py (9),
  tests/db/test_asset_merge_loans_bookings.py (written, run in CI/slot), Vitest 2 in
  batch.test.tsx. **Open:** licence allocations (not built).
- [x] **REQ-CMDB-029 Release 1 slice — a state criterion (no migration: `criteria` is JSONB
  with no key CHECK, 0183):** fine-grained rules (ADR-053) may name `state_ids` for assets
  (`assets.state_id`) and CIs (`cmdb_cis.state_id`), ANDed with the other criteria. On save each
  module checks its own states through the criteria port's new `check` (another tenant's or a
  removed state: 422 `criterion_invalid`). The Records tab offers a States pick per resource
  (asset states or CI states) and every rule summary, the person's "rules that apply" too, names
  the values (en/ar/ur). A rule change already tells each holder of the role, directly or through
  a group, `access.changed` on their own channel, and the console then asks for its list
  channels again (vitest). "Managing group" was already on main (0183, D-172). The ID-free
  `.signal` list channel for narrowed people came with #752. **Open:** an admin guide for the
  rules (none covers them yet).

### [~] WP-054 — Contracts and procurement (lane B; S1a #934, migration 0246)

- [x] S1a (#934): contracts (REQ-CON-001), their types with a colour (REQ-CON-002), covered
  items, parents and renewals, expiry, the erasure port, rights `contracts.view` (technicians),
  `create`, `edit`, `cancel`, `delete`, `configure` (admin side), and `contracts.view_costs`
  (D-164 item 1, the coordinator 2026-12-15: admin side only, as contracts have no manager role
  and their writes are admin-only; without it the cost is absent on read, refused on write and
  never filtered or sorted on). Vendor support never holds any of them (lane C's seven entries).
- [ ] S1b: the contracts screens (the console), after #934.
- **Follow-up (tied to the contract history route):** a contract's cost changes are recorded in
  `field_changes`; there is no contract history read route yet. When one is built it must
  withhold `cost` without `contracts.view_costs`, as the record does (D-164). Exports and
  reports of contracts (none yet) follow the same rule.

### [~] WP-058a — Releases: record, stages, templates, roles, planning, approvals (lane C; ADR-041; sessions 1-6 of 6 built 2026-11-05; #214 merged, #219)

Full-build plan (docs/specs/parity/full-build-plan.md): REQ-REL-001..037 (file 06 §1-7). Order agreed
with the coordinator: S1-S5, then S6 without workflows, then WP-048b (workflow designer), then
WP-059-062; REL-020..022 move to WP-058b once lane A's WP-045c lands.

- [x] **S1 — the stage engine and the release record.**
  - ADR-041, reviewed by lane A for changes' reuse.
  - Migrations: 0090 (the five stage tables), 0091 (saved `releases.manage` grants), 0092
    (release details and lists).
  - Releases live at `/api/v1/releases`, with the rail (`/stages`), listed moves (`/moves`) and
    the release's own fields (`/details`).
  - Appendix A seeds.
  - Labels in en, ar and ur.
- [x] **S2 — templates, stage rules, type defaults, copy (#219, migration 0093).**
  - Templates choose the path and carry rules per stage (shown, required, read-only), checked
    on save.
  - Standard and emergency templates are seeded.
  - Read-only per stage is enforced through the API.
  - A release type can set its default template and risk.
  - Copy (REQ-REL-009).
- [x] **S3 — required to leave a stage, stage access (#219, migration 0094).**
  - Required-to-leave checks run in the engine on every path; a move can carry the values.
  - Stage access is an AccessRule in identity_access's policy layer (lane B reviews), applied
    after the scope check. Visibility is never narrowed.
  - Offered moves show their reasons and missing fields; a refused move returns the full list.
  - A group change takes effect without signing in again.
  - Not done: bulk stage moves (REQ-REL-018 AC2) go to WP-058b with the release lists. Record
    roles in stage access come with S4.
- [x] **S4 — roles, plan, schedules, outcomes, downtimes (#219, migration 0095; REQ-REL-023..028).**
  - Roles are held by people or groups, with eligibility through the policy layer; holders
    are part of the own scope. Lane B reviewed the policy part; lane A checked the tables for
    changes.
  - Plan sections have their own If-Match.
  - The engine stamps actual stage dates; corrections need a reason.
  - Stage outcomes: a failed outcome needs its issues.
  - Downtime windows name the affected services and CIs.
  - Not done:
    - Notifying a new role holder (REQ-REL-023 AC1) and the "behind schedule" list column
      (REQ-REL-026 AC3) come with WP-058b's notifications and lists.
    - Copying downtime from a linked change (REQ-REL-027 AC1) needs changes (058b).
    - Listing a person's open roles before a permission is removed (REQ-REL-024 AC2) is
      **lane B's**: identity_access adds `register_duties(lookup)` (as register_owner_access).
      The role editor's "remove permission" and "remove role from user" previews show the
      affected users' open duties, labels only. work_items then registers one lookup: open
      releases where the user holds a role whose eligibility needs that permission. Queued by
      lane B after WP-049a s1; they send the port signature first.
    - REQ-REL-029 (environments) is LATER.
- [x] **S5 — stage approvals, review, sub-releases (#219, migration 0098; REQ-REL-030, -031, -037).**
  - Approvals at each stage run on the WP-030 engine (lane A reviewed): up to five levels of
    people, groups and record roles, each decided by any, all or majority (an exact majority
    split rejects). The final decision sets the outcome through system_stage_move.
  - Named approvers decide by being named; `releases.approve` (admin roles only) is for
    approvals one is not named on. A role nobody holds, or a requester under segregation of
    duties, goes to the approval administrators with the reason shown.
  - Review sections and the review result.
  - Sub-releases: one parent, no loops, and no deployment before the sub-releases pass
    testing.
  - Not done:
    - REQ-REL-034 (incident, request and problem links) waits for lane A's cross-type links
      (#211). REQ-REL-033 (changes) and REQ-REL-035 (CIs and services) go to WP-058b and
      WP-063.
    - REQ-REL-032 reminders, backups and clarification, the review-date reminder, and
      follow-ups as problems or changes go to WP-058b's notifications.
    - The override of the sub-release check is recorded for WP-058b.
- [x] **S6 — console screens, e2e and RTL (#219).**
  - Releases list with the emergency flag, live.
  - New release from its template.
  - The record: the rail, moves with their dialog, and tabs for details, roles, plan,
    schedule, downtime, approvals and sub-releases, live.
  - Console tests, and an e2e spec with axe in English and Arabic.
  - Admin guide: docs/guides/releases.md.
  - Not done:
    - The release screens join the Visual matrix after #219 merges (they would collide with
      the matrix selector fix now).
    - Admin screens for stage access, stage approvals, role definitions and template stage
      rules come with the admin pass (their APIs are in and tested).
- **Not done in S1 (recorded for later sessions):**
  - REQ-REL-003: a type's default template and default risk come with templates in S2.
  - REQ-REL-005 AC2: the "unique versions per service" tenant setting comes with services in
    S5 (REQ-REL-035).
  - REQ-REL-006: custom fields placed per stage come in S2. The `release` entity exists.
  - No console screens yet (S6). The API is complete and public (mobile-ready, the
    coordinator's 2026-11-05 note).
- **Not done in S2:**
  - REQ-REL-010 (import releases) moves to **WP-062b** (data administration and import, file 11
    §11; the coordinator's decision, 2026-11-05).
  - REQ-REL-008: from an incident or problem once lane A's link kinds are on main; from a change
    in WP-058b.
  - Required-to-leave-stage is S3. Tasks and checklists per stage are S4.

### Recorded for WP-062b (lane C: announcements and data administration)

- **Announcement expiry for followers:** lane A's #220 (WP-032 D7) notifies followers when an
  announcement is updated or taken down. A window that simply runs out raises no event, so
  followers are not told; it needs a timer (Temporal or a sweep) to raise "ended" at
  `publish_until`.
- **Release import (REQ-REL-010)**, from WP-058a S2.
- [ ] **ADR-061 S2 (lane C): retire the old asset import run loop.** S1 adds the assets Target
  on the shared import core (target-first, ADR-061 §9) while `/assets/imports` keeps its own job
  and screen. S2's Admin › Data import replaces that screen; the old loop then goes, and a later
  migration contracts `asset_imports`. Two run loops must not outlive S2 (lane A's condition).

### [~] WP-058b — Releases: changes, calendar, guard, stage work, closure, lists, notices, DevOps (lane C; plan approved 2026-11-11; 7 sessions)
- [x] Session 1 (2026-11-11): changes in a release and the shared calendar. Migration 0138.
  - **Changes in a release (REQ-REL-033):**
    - link kind `in_release`;
    - GET/POST/DELETE `/releases/{id}/changes`;
    - a change is in one open release at a time, and adding it to another names the first;
    - history on both records;
    - a change the viewer may not see shows only that it is there;
    - the release page's **Changes** tab.
  - **Calendar (REQ-REL-038, -039):**
    - `/release-calendar` uses lane A's `calendar()`, generalised by planned stage (change
      implementation, release deployment) and scoped by each type's own permission;
    - the change calendar moved to `pages/staged/ScheduleCalendar` with its behaviour kept
      (Move…, role=row, the re-approval preview and conflict path, #381's tests); the Move dialog
      now uses the shared DateField;
    - new: a timeline view and a quick-view drawer; `/releases/calendar`.
    - both types on one calendar: "Show changes" / "Show releases" with a legend (REQ-REL-038
      AC1), each moved by its own stage and rules;
    - the release's scheduler: `/releases/calendar?focus=<id>` from its Schedule tab, opened on
      its deployment with only its changes by default (REQ-REL-039 AC1).
  - Tests: `tests/db/test_release_changes_api.py` (4); Vitest `release-calendar.test.tsx` (3),
    the Changes tab in `releases.test.tsx` (2). Matrix screens: `release-calendar` (+ timeline)
    and the release's Changes tab.
  - **Open:** per-environment guarding (WP-053). A release move has no re-approval preview; the
    type-neutral guard comes in S2 with the ADR-042 addendum. A change does not yet show its
    release on its own page (S3, with the page tabs). REQ-REL-033's copy-downtime-on-add and
    "a change behind its schedule" marker, and REQ-REL-038's service/site/type/group filters
    and stage colours, go to S5 with the lists.
- [x] Session 2 (2026-11-11): the schedule guard for releases, conflicts, acks, the freeze
  override. Migration 0139. ADR-042 addendum A (lane A's OK; their blocking review in the PR).
  - **Guard (REQ-REL-040):** one guard by planned stage (`domain/change_windows.PLANNED_STAGE`). A
    release's deployment window and planned downtimes are refused in a blocking freeze on every
    path, an emergency release too. Its own override (`releases.override_freeze`: the release
    manager and admins; a reason, SECURITY audit, history; window IDs only; a closed release
    refuses) is the only pass. Outside maintenance always warns for a release.
  - **Conflicts (REQ-REL-041):** changes and releases meet across types on group, site or
    downtime service/CI IDs, named by ID and type only; `role_booked` for a release manager or
    engineer on two overlapping deployments. `GET /releases/{id}/conflicts`; acks
    (`POST …/conflicts/acks`, If-Match, audited) keyed on both sides' versions, so they lapse when
    either moves. The calendar's chips carry a conflict count (one batch per range).
  - **Screens:** the release's Schedule tab lists them live, with Acknowledge and the override;
    a release move refused on the calendar offers the override in place. Lane A's
    ConflictsPanel names a release as a release (their ask).
  - **Tests:** test_release_conflicts_api (6), test_release_freeze_override_api (4),
    test_release_override_acks_migration, the role-matrix pin; Vitest releases.test.tsx (2),
    release-calendar.test.tsx (2), schedule.test.tsx (1). EXPLAIN of `_others` at 50k schedules
    in the PR.
  - **Open:** per-environment guarding (WP-053); a release emergency route would be a new
    decision; GiST range index not needed (lane A, 7 ms worst case).
- [x] Session 3 (2026-11-11): stage work for releases. Migration 0142 (#422).
  - **REQ-REL-048:** the stage-task refusal is shared with changes (lane A's OK) and names the
    first open task (`task`, `task_id`, `tasks`, `more`; never its text). Releases can switch it
    off (`open_stage_tasks_block`). The rail shows each stage's tasks done / total, live.
  - **Worklogs:** they carry the staged record's stage, set by the server (lane A's WP-046a S3
    builds on it).
  - **REQ-REL-022 AC1:** trigger event `stage_entered`, with `stage` as a rule field for staged
    types. It runs once per entry and is named in history. Notifications keep their own events
    (lane A's `change.status_entered`); see the workflows guide.
  - **REQ-REL-021 AC1:** a failed workflow step on the release header, with Retry.
  - **Moved:**
    - REQ-REL-020's default release workflows → S6. Their notices need the release-role
      recipients that S6 brings; no stand-ins (the coordinator, 2026-11-11).
    - REQ-REL-022 AC2 waits for custom menu actions (REQ-RUL-024, WP-048a, lane A). The release
      scoping test is theirs to add, with my review.
  - **REQ-REL-048 AC3** (a task from a template is created in the stage): delivered by lane A's
    task templates (#398, WP-046a S1). Proved on a release by their
    `test_req_rel_048_ac3_a_template_task_on_a_staged_record_takes_its_current_stage`.
  - **Template A:** the release page's Stages, Tasks and Worklogs tabs (reusing lane A's parts).
- [x] Session 4 (2026-11-12): closure and rollback. No migration (seed version 5). #428.
  - **Closure codes (REQ-REL-050):** releases close with their own codes (completed, completed
    with issues, rolled back, deferred, rejected, cancelled). Older tenants are topped up once:
    an incident-style code is switched off only while untouched and unused by any release; one
    audit entry (`work_item.settings_topped_up`).
  - **Open work (REQ-REL-052):** new shared kinds `linked_changes` and `child_releases` (warn),
    named "CHG-12 Subject"; the staged move dialog lists open work and moves on only once
    confirmed.
  - **Failure (REQ-REL-053):** a failed deployment shows its backout plan and Mark rolled back;
    Create problem (caused_by_release) and Create follow-up release (follows), listed on the
    release; `POST/GET /releases/{id}/follow-ups` (Idempotency-Key); a Failed view.
  - **Cancel and reopen (REQ-REL-054):** a cancelled release offers to unlink its visible changes;
    reopening keeps the closure in history and on the rail.
  - **Closure rule "review completed" (REQ-REL-051 AC1):** a release's close rule may list it
    (never its resolve rule, never another type's); closing before the review is completed is
    refused with `review_required_to_close`; completing the review in the closing move passes;
    an emergency release always needs it. Stored in `close_requires` (no migration).
  - **Admin › Releases (template E):** closure codes, Closing (release fields and kinds; no
    auto-close or reopen window, which follow requester replies) and Stages
    (`open_stage_tasks_block`). Lane A's PickListEditor and ClosingTab are shared through
    `SettingsBaseContext` and `useSettingsChange(base)`; incident behaviour unchanged.
  - **Tests:** test_release_closure_codes (2), test_release_open_work (3), test_release_flow
    (reopen), test_release_closure_rules (3); Vitest releases.test.tsx (REL-052..054),
    release-settings.test.tsx (5).
  - **Open:**
    - REQ-REL-051 AC2 (bulk close report) goes with S5's bulk actions.
    - REQ-REL-052's offer to close the linked changes the user may close → S5 (the coordinator,
      2026-11-12), through lane A's public `close_change` (one savepoint per change; lane A's
      small PR before S5). The kinds warn and list only until then.
    - Lane A lists `caused_by_release` / `follows` on the problem, incident and request pages in
      their next polish.
- [~] Session 5a (2026-11-12): the release list, views and bulk actions. Migration 0149.
  - **Views (REQ-REL-055 AC1, AC2):** my releases (any release role, both stores), unassigned
    (no manager or engineer), scheduled, unscheduled, deployed (not closed), failed, cancelled,
    closed. The list carries each row's type, version, scheduled end, manager, engineer (named)
    and task progress in a few reads per page.
  - **Bulk (REQ-REL-057):** assign, a new `assign_role` (manager or engineer, through the Roles
    tab's own checks, per release), take, close (the type's closed category, not the change's
    code), cancel and trash; skips with their reasons. The change list's close and cancel dialogs
    and the bulk hooks take a base (lane A's, rule 8 notice sent).
  - **Take (AC2):** makes you the release's Take role: the engineer, or the role the tenant marks
    in Release settings › Roles (`work_item_role_defs.taken_by_take`, one per type).
  - **Manager and engineer in two stores** (release_details.*_id and the role holders): every
    write path (the Roles tab, the details panel, bulk assign_role, Take) writes both in one
    transaction, with one test per path; the details panel now checks eligibility as the Roles
    tab does (the coordinator, after F-02). **Later cleanup:** make them one store.
  - **REQ-REL-052's offer:** a closing release's move dialog closes the changes you may close,
    each through lane A's `close_change` in its own savepoint; each result closed or why not.
  - **Tests:** test_release_bulk_api (4), test_release_people_sync (6), test_release_views_api
    (4), test_release_close_changes_api (1), test_release_bulk_role_migration; Vitest
    releases.test.tsx (2 more), release-close-changes.test.tsx (2), release-settings.test.tsx (1
    more).
- [~] Session 5b (2026-11-12): the board, reporting and the record page's rest. Migration 0150.
  - **Board (REQ-REL-056):** `StageBoard` in packages/ui (domain-free; WP-046 can reuse it):
    drag a card or use its "Move to" menu (keyboard, either direction); a refused move stays and
    says why in a live region (AC1). /releases/board: a drop runs the release's own move through
    its move dialog, or names why not; other viewers see moves live (AC2).
  - **Reporting (REQ-REL-060):** release fields (stage, path, type, reason, risk, manager,
    engineer, deployment ended, deployed on time, stage overdue, approval turnaround), measures
    (open, on-time rate of the deployments that ended (AC2), overdue stages, failed or rolled
    back, approval turnaround), 8 built-in reports, KPIs and the Releases dashboard (AC1).
    Measures count only the releases the viewer may list (group-scope test). No cost fields:
    D-164's `releases.view_costs` gate applies once release costs exist.
  - **0150:** column-level SELECT for supportx_report on release details (not the notes) and on
    approvals (times only); the comment, decider and notes are refused (test), RLS holds.
  - **Drill-down:** a report drills to its own type's list: releases, problems, requests and
    assets as well as changes (the item from polish #433; lane B told for assets).
  - **REQ-REL-058:** live association counts in the side panel (AC3); AC2 holds by design (the
    release page has no inline edit, fields change only through the edit form), so no switch.
  - **Tests:** test_release_reports (4); Vitest board (4), releases.test.tsx board (2),
    release-associations (1), reports drill-down (4).
  - **Board button** on the release list (after #438).
  S6: notices and the release-reply mail (D-156; lane B blocks).
  S7: DevOps links (after WP-055).

### [ ] WP-023 — Notification engine and in-app notifications (lane B, assigned 2026-10-28; D-106; 2 sessions)
- **Plan:** ~/Desktop/wp-023-plan.md. Built on `app/shared/mail` (D-089) and the server labels (D-100 D7).
- [x] Session 1 (2026-10-28): one engine through `app/shared/notifications/ports.py` (REQ-NTF-001; the
  consumer reads every event, `ConsumerSpec.accepts` skips the rest without a claim); incidents
  register from `work_items/service/notifications.py` (lane A reviews); rules per event with
  defaults, conditions, If-Match, audit, reset (REQ-NTF-008); recipients relative to the record, one
  message per person, never the actor (REQ-NTF-009); access at send time, requesters public side
  only, private notes never (REQ-NTF-010); default templates en/ar/ur as labels (REQ-NTF-013 part,
  -014); delivery rows with state and reason, mail-waiting banner and hand-over when mail works
  (REQ-NTF-020 part); centre with live badge, day groups, read one/all, do-not-disturb (REQ-INC-131);
  personal preferences with required events locked (REQ-NTF-016); recipient's language and zone
  (REQ-INC-133); delivery log API for the incident History tab (REQ-INC-134, lane A places it).
  Migration 0033. Tests: `tests/db/test_notifications_api.py` (9), domain (8), console Vitest (6),
  e2e `notifications.spec.ts`.
- [ ] Session 2: template editor (versions, compare, restore, preview, test send, shared
  header/footer; REQ-NTF-011/012/013), throttling and storm protection (REQ-NTF-022), digests
  (REQ-NTF-017), signed action links (REQ-NTF-024; incident confirm/reject with WP-020f), group
  subscriptions and "unpicked for N minutes" (REQ-NTF-026, REQ-INC-130), resend (REQ-NTF-020 AC2),
  retention 90/180 days, the portal bell (WP-028); call WP-020f's `resolution_notified` when
  `incident.resolved` really reaches the requester (e-mail sent; in-app once the portal exists).
- Session 2 (the template editor, preview, versions, throttling, group subscriptions, the portal bell) moved to lane A with WP-056 (D-175, 2026-11-18).

### [~] WP-056 — Notifications for Release 1 (lane A from D-175, 2026-12-08; WP-023 session 2)

Trimmed for R1 (coordinator, 2026-12-08). Reviews: lane B blocking (its module and the template
sandbox); lane C for the console. Plan: the R1 slice of REQ-NTF-003, -011, -012, -013, -026, -028.

- [x] **S1** — templates (REQ-NTF-011, REQ-NTF-013; migration 0239; #835, merged 2026-12-08):
  - a tenant's own template per event and language over the shipped label, with numbered
    versions, restore (audited, who) and reset; an edit is kept and marked "new default
    available" when an upgrade improves the shipped one, never overwritten;
  - a save refuses unknown variables and anything that could reach beyond them (private names,
    calls, `%` formatting, unsafe filters, include, import, extends and macro blocks); rendering
    keeps its sandbox;
  - values reach a template only through `compose`, per recipient, so a field a role withholds
    never shows (no source offers custom fields; a sealed one cannot be named);
  - the shared header and footer per language around every e-mail;
  - Admin › Notification templates: the list, the editor with the variable picker, versions,
    compare and restore, live.
- [x] **S2** — three PRs, merged 2026-12-09:
  - **S2a** (#841): old notifications are removed automatically, centre entries after 90 days and
    finished deliveries after 180, never queued or waiting ones (REQ-NTF-003, -028 AC3). It runs
    per tenant in batches, with an audit count per run, and open centres refetch.
  - **S2b** (#842): a template's preview against a real record, as the admin would see it, in the
    language and its direction, empty values highlighted. A test e-mail goes only to the admin's
    own address, marked "Test", without the record's reply token (REQ-NTF-012).
  - **S2c** (#843, migration 0240): a support group's own subscriptions (members or head) to
    new and updated records in the group, with no other setting (REQ-NTF-026). Only a tenant rule
    saved as off stops them. "Updated" is off by default, counts only saves with history, and a
    burst is coalesced.
  - Log: progress-log/2026-12-09-wp-056-s2{a,b,c}-*-lane-a.md.
- [~] **Follow-ups** (one PR): the group section says a subscription ignores the rule's conditions
  (lane B); a DB test that a group subscriber who cannot see the record gets nothing (coordinator).
- Post-R1 unless Haider decides otherwise: REQ-NTF-022 throttling (the coordinator recommends the
  bulk-assignment summary, AC1, in R1); "unpicked for N minutes"; NTF-015, -019, -027 and -028's
  search.
- Follow-up: an e-mail template as HTML or plain text (REQ-NTF-011): S1 keeps plain text.

### [x] WP-017 — Tenant branding and domains (lane B; D-027, D-090; ADR-031; built 2026-10-27, 1 session)
- **Goal:** Each tenant gets its own address and look without a redesign.
- **Done:** REQ-ADM-055, REQ-PRT-016, REQ-SEC-003, REQ-SEC-004 (docs/architecture/branding.md):
  - tenant colours, product and portal names, welcome text (en/ar/ur), logo, dark logo and icon;
    WCAG AA checked on the server, failing colours refused with the nearest passing one;
  - Pillow variants (logo per theme, icon, favicons) served publicly on versioned URLs;
  - console and portal follow the address's brand before sign-in and the tenant's after it,
    live on save (favicon included); portal name and welcome text on the portal;
  - Keycloak sign-in page branded per organization (template block + per-tenant stylesheet);
  - tenant addresses: subdomain `<slug>.<tenant_base_domain>`, custom domains proved by an HTTP
    token, own certificate upload; sign-in on an address asks for that organization only;
  - e-mail branding contract for the WP-039 mail foundation;
  - Admin › Branding with live preview (light, dark, high contrast) and an Addresses card;
    everything audited (`branding.updated`, `domain.*`).
- **Decided (D-093, ADR-031 accepted):** a separate domain worker with its own minimal service
  account provisions certificates and routes (built with the SaaS cell, WP-014d), ACME only where
  there is internet, never from an air-gapped install; registering custom domains as Keycloak
  redirect URIs comes with it. Offering only the sign-in methods a tenant enabled (REQ-SEC-003
  AC2) needs WP-039 SSO.
- [~] **Tenant addresses as sign-in callbacks (ADR-031 plan A; lane B; #579):** part 1 (the
  domain, the consumer, a fake port) merged as #579. **Part 2 (D-190, ADR-054, migration 0213):**
  - a short job (`workers/sign_in_addresses.py`: a Helm hook Job plus a CronJob every 2 minutes)
    registers every tenant's addresses as `supportx-addresses` (signed-JWT client auth, FGAP v2 on
    the console and portal clients only); the worker only marks tenants pending;
  - the job's own DB role `supportx_addresses` (two definers and its run table only);
  - the drift check against the shipped settings; every run in the platform audit chain (ADR-054).
  Log: progress-log/2026-11-30-579-part2-address-job-lane-b.md.
  **Open:**
  - the Security overview tile and the domain screen's state tag (frontend, staged for a heavy-slot
    commit);
  - the private-Keycloak integration run (client-jwt and FGAP v2 JSON, a verified domain's
    sign-in accepted);
  - the DB tests.
- [ ] **Follow-up (WP-014b S3, the monitoring bundle):** a Prometheus alert rule for the sign-in
  address job (failed Job runs, and `failing` tenants), beside the screens and the event that carry
  it today (D-190 condition 3; lane C). `failing` tenants: the gauge
  `supportx_sign_in_addresses_failing_tenants` (consumer worker, WP-014b PR 1's backend gauges);
  failed Job runs: Kubernetes' own Job status (kube-state-metrics, WP-014b A5, pending Haider).
  The rules come with the monitoring chart.
- [ ] **Follow-up (ADR-054):** a platform-operator screen for the platform audit chain; until then
  it is read with `python -m tooling.platform_audit verify|export` only.
- [ ] **Follow-up (ADR-054, the coordinator 2026-12-01):** an operator setting for the platform
  audit retention (a `deploy_migrate` value, never lower than 400 days). Until then the purge's
  floor is 400 days, and only migrator SQL can lengthen it (`platform_audit_settings`).
- **Depends on:** WP-010, WP-014, WP-016

### [x] WP-039 — Identity: SSO, MFA, invitations, sessions, my account (lane B; D-089, D-094; ADR-036; sessions 1-3 done 2026-10-27/28)
Plan: ~/Desktop/wp-039-plan.md (answers D-089). docs/architecture/identity.md.
- [x] Session 1 — foundations and SSO:
  - service account `supportx-identity` (least privilege, verified on 26.8.1) and its upgrade
    step (chart Job, `make keycloak-identity`, stack-smoke); admin API client;
  - `identity_settings` (migration 0024): console and portal session limits per tenant
    (REQ-SEC-029), people creation on first sign-in (REQ-SEC-013); `prompt=login` after a
    timed-out session;
  - REQ-SEC-031 (deactivation): sessions end and live connections close at once;
  - single sign-on (REQ-SEC-007, 008): Entra ID, Okta, Google, any OIDC, SAML 2.0; connection
    check on save; test in a private window; switch on and off; email domains routed on the
    tenant's organization (Keycloak 26.8 domain routing); department and site from SSO on first
    sign-in (D-089 D6);
  - Admin › Sign-in and security, live, en/ar/ur, axe clean in three themes.
- [x] Session 2 — mail foundation (`app/shared/mail`, D-089 D3), invitations (SEC-018..020),
  reset (SEC-006), installation password policy and breached list (D1 c, D2; SEC-005), rate
  limits (SEC-035). PR #80 (D-099, D-103); e2e `invitations.spec.ts` and the full suite green
  on the shared stack.
  - [x] mail foundation: `app/shared/mail` (outbox `system.mail.queued`, worker send, retry with
    backoff, content purge), interface for lanes A and C in docs/architecture/mail.md;
  - [x] Keycloak's realm SMTP and e-mail theme from the same settings (D-099), en/ar/ur;
  - [x] invitations: invite from the person's record, resend, withdraw, accepted at first sign-in,
    7 days (1 to 30), live list (`invitations` channel);
  - [x] reset page `/password-reset` (console, portal; no session), 5 per address and 20 per
    network address an hour, always 202; admin "require a new password" (sessions end);
  - [x] password policy (installation-wide; read-only on multi-tenant installations) applied by
    the worker as `supportx-realm` (manage-realm only), breached list shipped (46,941 entries),
    Urdu policy messages and Urdu right to left on Keycloak's pages;
  - [x] audit-integrity banner axe fix (failing test first);
  - [x] REQ-SEC-005 AC2's "try again at" lock-out message: session 3. (built 2026-10-28)
- [x] Session 3 — MFA (SEC-022, 024, 025 with recovery codes), my account (SEC-028), idle
  warning and kept drafts (SEC-029 UI), the "everything through SupportX" e2e (SEC-017),
  Security administrator role (D7). Built on `feat/wp-039-session3` (D-104); waiting for: the
  e2e `sign-in-security.spec.ts` on the shared stack (QA lock), PR.
  - [x] lock-out: 15 minutes growing to an hour (LINEAR; Keycloak cannot double, measured), one
    message for every failed sign-in (en/ar/ur; a locked account reads like an unknown one);
  - [x] MFA policy per role (Appendix A defaults), counts, grace period; enforcement at sign-in
    and hourly; recovery codes offered at sign-in; admin reset (never one's own, audited, the
    person e-mailed); Security administrator role;
  - [x] My account (console My profile, portal My account): password, MFA set-up, recovery codes
    on Keycloak's pages with the current password asked; recent sign-ins; MFA reminder banner;
  - [x] idle warning 2 minutes ahead, sign-out at the limit; kept input in New incident (PR #87,
    agreed and reviewed with lane A; the record page and composer are lane A's);
  - [x] proved on Keycloak 26.8.1: TOTP enrolment from a link, wrong and old codes refused,
    recovery codes once each, credentials read and removed through the admin API.
- **Domain proof (D-098):** multi-tenant installations refuse SSO routing for unverified domains
  (guard built); the DNS TXT proof itself is WP-014d's. Session 2 also fixes the audit-integrity
  banner's axe failure (failing test first). OIDC is checked
  end to end by hand against Keycloak as the customer's provider; CI runs the SAML journey (in
  Compose, Keycloak cannot call itself on the browser's address, which OIDC would need).

### [x] WP-040 — Connector framework and directory sync (lane B; D-118; sessions 1-2 built 2026-11-02; AD/LDAP #175, 2026-11-04)
- **Plan:** ~/Desktop/wp-040-plan.md (approved 2026-10-29; decision 1 by the product owner, D-118).
- **Session 1 (built, draft #150, stacked on #134):**
  - [x] Connector registry `app.shared.connectors` and catalogue `GET /integrations/catalogue`
    (REQ-INT-001): categories, live status, edition through `has_feature` only, keywords;
    read-only with a reason without set-up rights (REQ-INT-013 AC1).
  - [x] Secrets store `connector_secrets` (REQ-INT-003, REQ-SEC-042), migration 0045 (expand):
    mailbox secrets copied sealed, never opened; old columns kept and still written; a store
    copy that cannot be read falls back, counted (`supportx_connector_secret_fallback`), logged by
    code and shown as degraded. "Ending in …" for display only, long random secrets and
    certificate thumbprints, never a password (product owner, 2026-11-02; enforced by the table).
  - [x] Runs, health and error list (REQ-INT-004, REQ-INT-005), migration 0049: failing after 3
    failed runs or at once on a refused credential; `connector.failing` / `connector.recovered`
    once each; runs kept 7 days, errors 90; mailbox fetches are runs; each tenant's
    `mailbox.failing` rule copied to `connector.failing` (alias kept until the contract step).
  - [x] Set-up rights per category `integrations.manage_<category>` (REQ-INT-013): permission keys
    are two-part, so not `integrations.<category>.manage` as the plan said (coordinator,
    2026-11-02). `mailboxes.manage` → `integrations.manage_email` by expand/contract (0049 copies
    every grant); `integrations.manage_identity` registered for session 2.
  - [x] Console: Admin › Integrations (catalogue by category, search by keyword, live status on
    `integrations.connectors_changed`, Arabic RTL); Admin › Mail uses the new key.
  - **Moved to session 2 (coordinator, 2026-11-02):** service identities (REQ-INT-012), built with
    directory sync, their first real user. Session 2 tests: kept out of pickers, seat counts
    (entitlement interface only) and sign-in; history tagged "integration".
  - **Later:** tenant-editable defaults (sync interval, rotation reminder, retention, failing
    threshold; D-041) with the session 2 settings screen; generalising the 14-day credential
    warning to every kind; the contract step (drop the mailbox secret columns, `mailbox.failing`,
    `mailboxes.manage`) once the store is proven.
- **Session 2 (in progress on #150):**
  - [x] `identity_access.user.status_changed` gains `reason` and `source` (defaulted, still v1;
    agreed with lane A).
  - [x] Service identities (REQ-INT-012), migration 0052: user type `service`, one per connector
    instance in `connector_identities` (RLS), made with the instance or at its next run, disabled
    (never deleted) when it is removed. A database check keeps it from ever signing in; it takes
    no seat, is left out of people lists, search, pickers and permission holders, and the people
    screens and imports cannot make, change or retype one (`PersonType` input,
    409 `service_identity_managed`). Its history says "integration". `identity_access.user.created`
    v3 carries `service` and `integration`. The downgrade keeps every row (disabled requesters).
  - [x] Entra ID sync (REQ-INT-063), migration 0053, on `feat/wp-040-entra`: a separate
    least-privilege sync app (User.Read.All, GroupMember.Read.All) by client credentials, its
    secret sealed in the store; `/users/delta` and `/groups/delta` (throttling honoured, an
    expired link starts over, Graph-only links); everyone or chosen groups; attribute mapping
    (address, names, job, employee ID, phones, department and site by name or code, never
    created; manager after the round); skips counted by reason and shown; an address match
    adopts the person (no duplicate); `users.directory_source`, directory-owned fields
    read-only in the API and the drawer ("managed by the directory"), imports leave them alone;
    mapped groups follow their directory groups; acts as its own service identity; every 30
    minutes (15 to 1440, per connector) plus "sync now"; catalogue entry; Admin › Integrations
    › Directories; labels in en/ar/ur.
  - [x] Leavers (REQ-INT-064): removed or disabled, or out of every scope group → deactivated,
    never deleted; their sessions and live screens end from the worker; `UserStatusChanged`
    with `reason="directory"`, `source="entra"`; the last administrator is never deactivated by
    a sync (counted as `last_admin_kept`); enabled again → reactivated with what they held.
  - [x] AD/LDAP through Keycloak federation (D-118): merged in #175 (2026-11-04).
  - [x] Tenant-editable connector defaults (D-041) screen: with AD/LDAP. (#175)
  - [ ] Per-organisation LDAP sign-in routing (identity-first), so a directory only ever sees
    its own tenant's sign-ins; needed before LDAP on a multi-tenant installation (D-177, lane B).
    The strict xfail `test_a_name_never_imported_is_not_checked_against_a_directory`
    (tests/federation) turns into its proof.

### [x] WP-017-FIX — WP-017 QA findings (lane B; D-093; done 2026-10-27)
Every bug of ~/Desktop/qa-wp017/QA-REPORT.md has a test named after its ID that failed first
(Vitest `admin/branding/branding.test.tsx` "WP-017-FIX", `tests/test_keycloak_theme.py`, the
Playwright `branding-admin.spec.ts` for the contrast bugs).
- [x] BUG-01 the preview draws the colours a save makes (server rule: own gradient, else the
  primary at both ends, else the default), never the ones saved before.
- [x] BUG-02 domains: a host that is not one is refused at the field as typed; the server's
  refusals (reserved, already used, limit) at the field; the certificate dialog checks PEM as
  pasted and shows the server's reason (wrong host, key mismatch …) and stays open.
- [x] BUG-03 a colour that is not #rrggbb/#rgb is flagged at once, never sent to the check, and
  Save stays disabled; a refused save says why at its fields.
- [x] BUG-04 readable tone tags in the contrast list (and the domain status tags).
- [x] BUG-05 the empty domain list text is readable in dark mode.
- [x] BUG-06 an image card without an upload shows the SupportX default image it stands for.
- [x] BUG-07 removing the logo drops the dark logo's and icon's waiting uploads; Save follows.
- [x] BUG-08 the sign-in page names the organization under the logo (escaped; readable in every
  theme).
- [x] BUG-09 brand images are checked on selection (type from the file's bytes, at most 5 MB and
  25 megapixels, at least 16 px, decoded by the browser; SVG refused, D-090) and never uploaded
  when refused; the server still checks on save.
- Housekeeping: the 8 QA uploads in scan_failed purged through the files service's own purge;
  the shared dev Keycloak recreated (timing agreed with lane A), so its sign-in page is branded.
### [~] WP-025 — SLA v1 on Temporal (lane A; D-115, ADR-037; sessions 1-3 of 4 built 2026-11-03)

Plan: ~/Desktop/wp-025-plan.md (approved). Four sessions (D-115 D1).

- [x] **Session 1 — calendars and business time** (#148, stacked on #144; migration 0044):
  - the `sla` module (feature `sla`, permissions `sla.view` for technicians, `sla.manage`);
  - one business-time service (`sla/domain/calendar.py`): any working week in a time zone,
    split shifts, periods across midnight (one period, owned by the day it starts), full and
    half-day holidays, daylight saving right on its day, around the clock;
  - the published table `docs/architecture/sla-business-time.md` (73 cases, read by a test)
    and a seeded property test `between(a, add(a, s)) == s`;
  - **special working hours for a date range** (product owner 2026-11-02, MVP for Pakistan and
    the Gulf; REQ-SLA-011 brought forward): e.g. Ramadan 09:00-14:00 with a Friday prayer break;
    inside the range its own week replaces the calendar's; holiday > range > week; ranges of one
    calendar never overlap (`exception_ranges_overlap`); table `sla_calendar_exceptions` in 0044;
    14 named rows in the case table (93 cases); the three business-time rules confirmed;
  - calendars, holiday lists and holidays (REQ-SLA-010, 012): two system calendars on first use
    (around the clock; Monday-Friday 09:00-18:00 in the default site's zone, D-115 D2),
    presets, iCalendar import with a skip report (size, line, event and day limits; byte,
    line and structured fuzz tests, and 46 hostile uploads over HTTP that answer 201 or 422),
    copy to next year flagged for review;
  - sites and support groups name their calendar (REQ-ADM-040, D-115 D3): organization stores
    `calendar_id` and asks the sla module through a check sla registers at import
    (`register_calendar_check`), so the packages never import each other in a loop; a
    calendar in use cannot be deleted and its page lists its users;
  - every write permission-checked, versioned (If-Match, 409 naming who), in history,
    audited (9 new actions), on the outbox; screens live via `sla.setup.changed`;
  - Admin › SLA screens (calendars, week editor, holidays, import, copy a year) and the
    calendar picker on the site and group forms; en, ar (all plural forms), ur;
  - tests: 130+ domain, 22 API/DB (RLS for every new table and for the site and group links),
    11 console.
  - **Not yet in session 1:** auto-close on the business-time service (waits for #140, which
    changes the same code); REQ-SLA-010 AC3 (how many open records a calendar change affects)
    needs the per-record SLA state of session 2; the e2e journey is in session 4.
- [x] **Session 2 — policies and due dates without timers** (#152; migration 0047, after 0044
  which now follows main's 0040):
  - policies, ordered targets by priority and kind, calendar source per target, settings
    (warning point, priority-change and reopen rules), the default policy seeded and always
    last (D-074); API with audit, outbox, If-Match and Idempotency-Key; "never matches" flag
    (REQ-SLA-001); conditions in the filter DSL on the incident fields minus SLA fields and
    timestamps, evaluated in memory;
  - the SLA on every incident save, in the same transaction (REQ-SLA-015..020, 029): apply on
    create, choose again when a condition field changes, recalculate or restart on a priority
    change, pause and resume by status category, met (on time, late, at resolution, D-115 D8),
    stopped on close or cancel, reopen resume or restart (a new round), a new site or group
    moves open clocks to its calendar; targets snapshotted on apply (D-115 D7); the record
    stamps its policy and due moments, with history (source `sla`) and events
    `sla.record.applied` and `sla.target.*`;
  - due dates set by hand (REQ-SLA-028, D-115 D11): `PUT /incidents/{id}/due-dates/{kind}`,
    permission `incidents.edit_due_dates` (not for technicians by default; admins hold it; there
    is no built-in group-lead role, so leads get it through a role), a reason, a future moment,
    who and why on the target, kept through priority and policy changes until cleared;
  - the record's SLA panel (`GET /incidents/{id}/sla`, REQ-SLA-038): policy, why, each target's
    state, due, paused, met, overdue, calendar, and "set by hand" with who and why; live under
    the record's history query; a card beside the properties until #159 gives it its section;
  - Admin › SLA › Policies (ordered list, up/down reordering, editor with the shared filter
    builder and the target table) and Settings; "Respond by" as a list field; the views
    "overdue" and "without SLA" read the stamped columns;
  - REQ-SLA-010 AC3: the calendar editor says how many open incidents a change reaches;
  - tests: SLA clock and API 22 DB tests (RLS for every new table), console 269 in the incident
    and admin areas.
  - **Moved to session 3:** "about to breach" and "breached" views and filters, which need the
    warning and breach stamps the timers set; the countdown column.
- [x] **Session 3 — warnings, breaches, escalations, the Temporal waker** (#172; migration 0054,
  after 0047):
  - PostgreSQL holds the truth, Temporal wakes (ADR-037): `sla.fire` stamps a due warning
    (`warned_at`) and breach (at the due moment, `time_passed`; now with `target_changed` after
    a recalculation) and runs due escalation levels, each exactly once, under the record's lock
    (record row first, then its clocks: one lock order for saves and the waker);
    `sla.next_wake` gives the next moment; four concurrent wakers run each level once;
  - the `sla__safety_net` schedule (60 s) fires anything more than two minutes late (D-115 D5);
  - escalation levels (REQ-SLA-022..025) per policy and target kind, at a business-time offset
    from the due time or the warning point, up to 8 per target, snapshotted on the record (D7);
    one run per clock and level (`sla_escalation_runs`, unique); held while paused, moved by a
    resume or a due date set by hand, cancelled when met, resolved, closed or canceled;
    recipients: assignee, group head, assignee's manager, requester's manager, department head,
    support groups, named people (API), with a fallback list when a relative is not set
    (REQ-SLA-023 AC1); actions: reassign to a group or person, raise the priority one step, a
    private note, each in its own savepoint, history from source `sla`, outcome on the run;
  - notifications through the incident source (no engine change; rule 8 notice to lane B):
    `incident.sla_warning`, `sla_breached`, `sla_escalated`, urgent; escalations go to the
    level's recipients (a new recipient kind), access checked at send time (AC3);
  - incidents stamp each target's state (`warning` past its point) and a breached flag that
    stays: list fields, filters, report dimensions, and the built-in views "about to breach"
    (exactly the records in warning, REQ-SLA-019 AC2) and "breached"; a firing writes history
    from source `sla` and a change event, so every open screen turns live;
  - Temporal: one `SlaClock` workflow per record (`sla:<tenant>:<record>`, queue `sla`, no I/O,
    continue-as-new after 100 turns); activities in `workers/sla_timers` (`make worker-sla`);
    the `sla__scheduler` consumer signals or starts it from the outbox's clock events (off
    without Temporal); time-skipping workflow tests with a replay check; Compose's dev Temporal
    creates the `supportx` namespace; Helm runs the `sla-timers` worker when
    `temporal.address` names a Temporal; `temporalio` 1.35 added (D-115) with nexus-rpc,
    protobuf and types-protobuf;
  - Admin › SLA › Policies: an escalation levels editor; the record's SLA panel shows Warning
    and each level in words with its state, time, hold and failed actions; history shows SLA
    states, due times and runs as labels, and why an escalation changed the record;
  - auto-close counts business days on the record's own calendar (its resolution target's,
    else operating hours): WP-020f D4 moved onto the one business-time service;
  - tests: 11 timer DB tests (warning once, breach stamp and AC2, levels once and cancelled,
    pause hold, fallback recipients, views, concurrency, auto-close calendar, RLS), workflow
    and replay, scheduler and escalation-domain unit tests, console 305 in the incident,
    admin and report areas.
  - **Moved to session 4:** the bundled Temporal in Helm (official chart on the CloudNativePG
    cluster, schema by admin-tools, D-017) and its backup and upgrade notes; the countdown
    column; the chaos test with real processes; REQ-SLA-026 tenant switch (V1); named people
    as recipients in the editor (the API takes them).
  - **For the product owner:** REQ-SLA-024 AC2 says a priority raised by a level keeps the
    running targets "unless the policy says so"; today it follows the tenant's priority-change
    rule (recalculate by default). A per-policy option would be a new setting.
- [ ] Session 4 — live panel and list columns, e2e (en, ar, axe, 390 px), load test, docs, QA.

### [~] WP-036 — Home page and live dashboards (lane C; sessions 1-2 of 2 built 2026-10-28)
Built on WP-035's engine: every widget is a report definition run through `POST /reports/run`, so
its numbers equal the report's and each viewer sees their own scope (REQ-DSH-028).
- [x] **Session 1 — backend.** `dashboards` (one versioned document: widgets, places, filter
  defaults), `dashboard_preferences` (home, favourites), `dashboard_role_defaults` (by role key);
  RLS on all three. Built-in "Service desk" and "My work" in code (read-only, copyable); `@me` in
  widget filters is the viewer. Private until shared (`dashboards.share`); homes: own choice, the
  role's (`dashboards.manage_defaults`, audited), the built-in role home. Events saved, deleted,
  home changed; realtime to the owner, or everyone for shared and just un-shared dashboards.
- [x] **Session 2 — console.** `/dashboards` picker (search, favourites first, ready-made, shared,
  mine, private/shared tags, star); dashboard page (home, copy, share, delete, edit layout);
  12-column grid (CSS grid, mirrored in RTL, stacked on narrow screens); edit mode with drag to
  swap, keyboard buttons to move and resize, remove, add widget (search over every report, or a
  quick chart with a live preview), undo, Done saves with If-Match and the conflict dialog; KPI
  tiles with trend against the previous period (good/bad by the measure) and a sparkline; chart
  widgets reuse the report viewer's chart and table, switch type for the viewer only, expand,
  export, open as report; filter bar (site, group, time range) on every widget, "not filtered
  by" marker; drill-down in a side drawer; live via the scope-partitioned list channels (at most
  one refresh a second), connection indicator, polling fallback; the home page shows the home
  dashboard.
- [x] **Follow-up — free-form layout** (D-110): `react-grid-layout` 2.2.4 in edit mode only (lazy),
  drag by the title and resize from the end corner, keyboard buttons kept, RTL mirrored
  (x' = 12 - x - w) and checked by `dashboards-grid.spec.ts` in English and Arabic.
- Not yet: SLA widgets and the SLA dashboard (WP-025); approvals waiting (WP-030);
  tasks and reminders widgets (their features); embedded page, text, availability, MonetX (V1).

### [~] WP-035 — Reporting foundation and built-in reports (lane C; D-100; ADR-033, ADR-034; sessions 1-4 of 4 done 2026-10-28)
Plan: ~/Desktop/wp-035-plan.md (approved with D-100). Branches `feat/reporting-port` (PR #72, the
port alone, so lane A can write the incident provider) and `feat/wp-035-reporting`.
- [x] **Session 1 — engine.**
  - Reporting port `app/shared/reporting` (ADR-033): a module registers a provider whose source is
    its own scope-filtered list query, filter allowlist and groupable fields. Reports therefore
    count exactly what the viewer could list (REQ-RPT-002, D-052), and analytics never names
    another module's tables.
  - `analytics` module: report definition (versioned JSON), compiler (groupings, date buckets in
    the viewer's zone, ageing buckets, measures, drill-down filter per row), standard measures
    defined once (REQ-RPT-004), runner, 23 built-in incident reports (set A), saved reports,
    shared folders, favourites, permissions `reports.view` (moved from the reserved list),
    `reports.create`, `reports.manage_folders`.
  - Read-only reporting: role `supportx_report` (NOLOGIN, SELECT only, checked by the RLS guard),
    entered with `SET LOCAL ROLE`, read-only transaction and `statement_timeout`; its own pool and
    `reporting_database_url` for a replica; per-tenant concurrency cap (in-process).
  - Migration 0027: `report_folders`, `reports`, `report_favourites` (RLS, soft delete, events,
    field history) and SELECT for the reporting role on `work_items`, `work_item_followers`,
    `field_changes`.
  - Server-side labels (ADR-034): `make labels-json`, `app.shared.labels.label()`, checked on
    both sides. Labels for every new code in en, ar and ur.
  - Tests: 10 domain; 11 with Postgres (scope parity for five users incl. drill-down counts,
    tenant isolation, read-only role and timeout, ageing, custom-field grouping, time zones,
    built-ins run without set-up, copy/share/folders/permissions/outbox); labels checks.
- [x] **Session 2 — viewer** (2026-10-27, branch `feat/wp-035-viewer`).
  - Console `/reports`: favourites, built-in reports by module, "My reports", shared folders,
    search in the UI language, folder create/delete with "where do its reports go"
    (REQ-RPT-045), live.
  - Report viewer (REQ-RPT-050): title, description, filters in words, totals, "data as of" and
    time zone; filter builder, grouping (date buckets incl. ageing), second grouping, measures
    with their definitions, chart type, chart/table toggle; table with totals row; chart with a
    data-table alternative and keyboard drill-down on rows (REQ-DSH-047); drill-down drawer on
    the incident list with the row's filter (REQ-RPT-037); "save as my report", save changes,
    delete, star (REQ-RPT-019); live refresh on the counted list, at most once a second.
  - `packages/forms` FilterBuilder (D-100 D6): generic over the API's field allowlist; a
    condition without a value blocks running and saving, with the reason (REQ-RPT-029 AC2).
  - `packages/charts` kit (REQ-RPT-044): bar, stacked bar, line, area, doughnut, gauge, KPI and
    table; P1 has one colour everywhere (priority colours now in `incidents/priorityColours.ts`);
    LTTB sampling for large series.
  - Reports library live: a private report change reaches only its owner's channel, a shared
    one an ID-free tenant broadcast.
  - Tests: 5 filter builder, 3 chart kit, 3 console (home, viewer with drill-down, blocked run),
    2 realtime routes.
  - Carried to session 3: Sunday week start for Arabic tenants and tenant-editable query limits
    (both need the per-tenant report settings that export adds); e2e and axe in English and
    Arabic (needs the shared dev stack and the QA lock).
- [x] **Session 3 — export and settings** (2026-10-28, branch `feat/wp-035-export`).
  - Exports are background jobs (REQ-RPT-058): the API validates and records the request
    (`reports.export`, 503 without storage); the consumers worker rebuilds the requester's
    subject (`identity_access.subject_for`, lane B #82), runs the report read-only as
    supportx_report with the background time limit, streams rows into the file, uploads it and
    marks it ready or failed with a reason shown in "My exports" (REQ-RPT-056). Downloads only by
    the requester, signed in, until expiry; exported and downloaded are audited (AC3).
  - CSV with BOM, XLSX through openpyxl write-only (RTL sheets for ar/ur, typed numbers and dates,
    summary and records sheets), PDF with WeasyPrint: bundled Noto Sans and Noto Naskh Arabic
    (OFL), inline SVG chart, a URL fetcher that serves only the bundled fonts, with tests that
    nothing else is fetched (D-100 D8). Formula injection neutralised in every text cell (D-100).
  - Worker image: `worker` target with Pango and the `pdf` dependency group; the API image has no
    WeasyPrint (checked). Consumers Deployment, `make images`, k3d import, Trivy and SBOM use it;
    CI job `pdf (worker image)` runs the PDF tests in the `worker-test` target.
  - Per-tenant report settings (D-041): week start (Sunday when the default site speaks Arabic),
    interactive time limit, export link days, rows per file; migration 0029.
  - Server-side names: a resolver registry in the reporting port; resolvers in organization,
    work_items and metadata (written by lane C for lane A's review), registered at import so the
    consumers worker has them.
  - Console: Export dialog, live "My exports", report settings for admins.
  - Tests: 9 writers, 5 PDF (local with Pango and in the worker image), 5 database (scope-limited
    CSV with names and neutralised formulas, Arabic XLSX, permission and storage, PDF without the
    worker image fails visibly, settings and Sunday weeks), 1 console.
  - Volume (D-100 D5): `tests/db/test_reports_scale.py`, every built-in report and the widget
    totals at 1M incidents as an admin and a group-scoped technician, median ≤ 2 s, in the
    opt-in workflow `report-scale.yml` (nightly and on demand; never on a laptop, product owner
    2026-10-28). Results in the session log.
- [x] **Session 4 — scheduled reports** (2026-10-28, branch `feat/wp-035-schedules`; D-100 D3).
  - Schedules (REQ-RPT-052): daily (optionally on chosen weekdays), weekly, monthly (day 1-28),
    at a wall-clock time in the schedule's own time zone, from a start date to an optional end;
    the next run is computed on the wall clock, so it stays at 07:00 local across DST changes.
    Pure domain `analytics/domain/schedule.py`.
  - Recipients are people (up to 50) and groups (up to 200 people once expanded). Each gets
    their own file, built with their own scope and language (REQ-RPT-053): the worker rebuilds
    each recipient's subject, renders through the export path (`render_file`, formula
    neutralisation included), and queues one mail per person through lane B's
    `app.shared.mail.queue_mail` (D-089), branded, attachment ≤ the mail limit.
  - `identity_access.mail_recipients` (written by lane C for lane B's review): active users with
    an address, in their language.
  - Every run records its result (sent, failed and why); 3 failed runs in a row, a removed report
    or an owner who lost access pause the schedule with the reason (REQ-RPT-056); resume, pause
    and delete with If-Match. Without outgoing mail, schedules cannot be made (409) and the UI
    says why (REQ-RPT-055).
  - Minute sweep (`analytics__report_schedules`, every tenant) writes a `report_schedule.due`
    event per due schedule; the consumers worker runs it. Owner sees changes live (personal
    channel). Permission `reports.schedule` (admins by default).
  - Migration 0031 `report_schedules` (RLS, soft delete, partial due index).
  - Console: "Schedule" on a report, "Scheduled reports" drawer on the reports home with next
    run, last result and pause/resume/delete.
  - Tests: 5 domain (DST, monthly, weekdays, end date, validation); 6 database (no mail → 409,
    per-recipient scope and language with group expansion, removed report pauses and resume,
    validation codes, mail_recipients, RLS); 1 console.
- [ ] Report set B with lane A's WP-020e (worklogs), WP-020f (reopen, FCR, completion), WP-025
  (SLA), WP-030 (service requests, approvals); backlog over time and time in status (field
  history source).
- Lane A's incident provider `work_items/service/reporting.py` and the report indexes are on main
  (#74, migration 0025); the report DB tests run through it (2026-10-28, no test stand-in left).
- E2E (`reports.spec.ts`, 2026-10-28, under the QA lock): home and built-in report in English and
  Arabic with axe; schedules drawer live. Found and fixed: status tags below contrast (now
  `ToneTag`); a worker without a service it needs left exports "running" for ever, now they fail
  visibly ("report_failed"), schedule runs record the failure, and a minute sweep fails exports
  lost by a crashed worker. Found for lane B: `subject_for` needed the entitlement service the
  consumers worker never installed (lane B #91).
- CSV export journey added after lane B's #91 (2026-10-28): the file turns ready live and
  downloads with labels; `reports.spec.ts` 4/4 on the shared stack.
- 1M-row volume test: GitHub workflow `report-scale.yml` (see Session 3).
- [~] **ADR-056 projections, lane B (REQ-RPT-025; migration 0234 on 0214, re-pointed at its turn;
  branch `feat/adr-056-lane-b-projections`, on main after the port #773):** `rpt_identity_access_person`
  (name only; erased people as their placeholder), `rpt_assets_asset` (money through
  `view_financials` only) with the helper view `rpt_assets_product_type_tree`, and `rpt_cmdb_ci`;
  registered as `identity_access.person`, `assets.asset`, `cmdb.ci`. `visible_rows` is the list's
  own predicate (`asset_scope`, `ci_scope`) moved onto the view (`identity_access.rebound`). The
  asset reporting source's type subtree now reads the tree view too (a type-narrowed viewer's
  asset report no longer fails). Unit tests pass (40); the DB tests
  (`tests/db/test_report_projections_lane_b.py`, one in `test_asset_reports.py`) passed 20/20 with
  38 regression tests (slot 2026-12-06 12:08Z, before the rebase onto main).
- R1 visual builder, S4a (2026-12-07, lane C, plan approved by the coordinator): the matrix view
  (RPT-033), two groupings as rows and columns with row, column and grand totals, a date axis
  with its empty periods, at most 24 columns. D-199: one withheld cell hides every total and an
  empty cell is blank, not 0 (lane B blocks); the matrix inherits Haider's answer on
  cross-report differencing (open item 56).
  - **Post-R1 follow-up (S4 option A):** `hour_of_day` / `day_of_week` operators in the shared
    filter DSL (with the viewer's zone), so those buckets drill to the entity's list as other
    groupings do. R1 drills them to the report's own records view with a typed cell instead
    (option B, S4b).
- S4b (2026-12-07, lane C): hour of the day and day of the week buckets (DSH-044) on the viewer's
  clock, weekdays from the tenant's first day, every hour and day shown; one time may be grouped
  twice with two buckets (the busy-hours heatmap). Their rows drill to the report's records by a
  typed `cell` (`POST /reports/records`), each key checked against its grouping (lane B's four
  conditions; the cell is in the cursor's fingerprint). Exports name an hour as "09:00" and a
  weekday by its label.
- S5 (2026-12-07, lane C; REQ-RPT-039): the builder's live preview cancels a run it has moved
  past (the query's AbortSignal, so no stale run holds a tenant report slot), and saving says why
  it waits, in words the save buttons name (aria-describedby): no right to create reports, a
  filter left without a value, or the server's own reason for refusing the definition (a busy
  queue or a slow run never blocks saving). The 1M-incident 2 s target stays with RPT-066's k6
  run on the seeded perf DB.
- D-210 (2026-12-07, lane C; Haider's answer to open item 56, closed): where D-202 applies, a
  report on anonymous survey results pins exactly one survey (lane B's #800 review), has one
  grouping (a matrix is refused) and filters otherwise on dates only, refused with a reason
  before any query in every path (run, records,
  export, schedule, saved report, widget); saved definitions are never changed. No part of a
  result (all of it, or an answer value's question) keeps exactly one withheld group: its next
  smallest goes too. The built-in answers report groups by the answer value alone. No migration.
- S6a (2026-12-07, lane C; REQ-RPT-025 AC1, ADR-056; plan approved by the coordinator, lane B
  blocks): related records' fields in reports, one hop ("requester.name", "group.id",
  "department.site_id"). Analytics widens every source (the one place each path takes it) with
  what the owners' projections offer the viewer, and LEFT-joins a relation only when a definition
  names it, on the owner's `visible_rows`: a related row the viewer may not see reads exactly as
  none (the "Not set" bucket, never found by a filter). A field the owner withholds (D-180 masked
  names, ADR-047) is refused as not permitted; a deeper path is unknown. Person relations count in
  DSH-040's per-person check. A related grouping drills by its cell. New `DimensionKind.TEXT`
  (a name shown as it is; an allow-list test keeps codes out). The builder names them "Requester:
  Name".
- S6b (2026-12-07, lane C; REQ-RPT-025 AC2): one-to-many relations as figures per record,
  "tasks.count" and the latest and earliest of each child date ("tasks.done_at.latest"), as
  correlated subqueries over the child's own view, never joined (a record is never multiplied).
  A child counts only when its owner's `visible_rows` shows it, and with `points_at` only when the
  CI or asset it points at is visible too (lane A's condition; lane B's B6). Only dates get a
  latest/earliest, never a person or a code. They group, filter, sort and fill records and
  exports, headed "Tasks (count)"; files and the records view name related fields as the screen
  does. Survey sources have no relations (pinned on the real sources).
  A figure the viewer may read none of (no CMDB or assets right) is withheld, never shown as 0
  (the coordinator on #810).
  - **Cost note (lane B):** each figure is one correlated subquery per record, so an export of
    many records with several figures runs that many index lookups on `work_item_id`; the
    1M-incident check (RPT-066's k6 run) should include an export with `tasks.count`.
  - **Follow-up:** "one row per task" waits for a task reporting source.

### [x] WP-027 — Search and record pickers (lane B; D-085; ADR-029; done 2026-10-26, 1 session)
Branch `feat/wp-027-search`. REQ-INC-085.
- Search port `app/shared/search`, with PostgreSQL full-text and pg_trgm as the MVP engine
  (D-085). Migration 0020 adds:
  - pg_trgm, `sx_search_normalize` and `sx_search_vector`;
  - generated search columns and GIN indexes on `work_items` and `users`, declared as
    `unmapped_column` so the ORM never loads or returns them.
- One normalisation for Arabic, Urdu and Latin text (diacritics, letter variants, digits), in
  SQL and Python; a test proves they agree.
- Matching: every word must match, by prefix, English or Arabic stem, or trigram typo tolerance
  (subjects and names). Urdu word forms match by prefix.
- `GET /incidents/search` (`q`, `ids`, `requester_id`, `status_category`). It starts from the
  list's own scope query (`staff_rows`), so results equal the list for every scope rule (D-052,
  D-068; tested for IDs too). It matches by display ID (Arabic and Urdu digits too, any status or
  assignee, ranked first), subject and description words, and requester or on-behalf-of name or
  email.
- People search: `GET /users?q=`, the user pickers, the admin Users page and the assignee picker
  (`policy.holders`). Half names, typos, Arabic hamza forms, Urdu letters typed as Arabic, email
  parts.
- Console:
  - Ctrl+K palette: incidents found by ID, words or person, with requester and status in words;
    recently viewed incidents while nothing is typed (kept per user in the browser); live while
    open.
  - `IncidentPicker` for link and merge dialogs: recent, same requester, search, status filter,
    never the record itself, live.
  - People pickers keep the email on the second line.
- Labels in en, ar and ur (including the palette's Urdu labels).
- Tests: 12 unit; 10 with Postgres (search), plus the users, incidents and migration suites;
  4 console; e2e `search.spec.ts` (Arabic word form, typo, recent, axe in light, dark, high contrast and
  Arabic).
- Follow-ups:
  - the link, merge and parent dialogs (WP-020e, V1) use `IncidentPicker`;
  - search in the incidents list (WP-020d, lane A) can switch from the `contains` filter to the
    port;
  - custom-field text joins the vector in WP-026 (lane A, migration 0021).
  - 2026-12-07 (nightly search.spec:40): cluster installs inherited CloudNativePG's `C` ctype, so
    pg_trgm saw no Arabic or Urdu letters. Fixed: the database is created with `C.UTF-8`, `/ready`
    warns on `C`/`POSIX`, and tests/db/test_text_locale.py pins it (existing installs: fresh
    cluster and logical restore only, docs/deployment.md "Upgrade notes");
  - **known gap:** an indefinite Arabic plural typed against a definite singular ("طابعات" for
    "الطابعة") is not found. The stemmer gives "طابعا" against "طابعه", and the trigram score is
    under 0.5. `KNOWN_ARABIC_GAPS` in tests/db/test_search_api.py lists it. Lane C's idea: on the trigram side, after stemming,
    fold the plural ending ـات to ـه.

### [x] WP-022 — Files and safe attachments (lane B; D-082; ADR-028; done 2026-10-26, 3 sessions)
Plan: ~/Desktop/wp-022-plan.md (approved with D-082). Branch `feat/wp-022-files`.
- [x] **Session 1 (backend core, 2026-10-26):**
  - shared platform service `app/shared/files`, mounted by the `system` module;
  - migration 0018: `files`, `file_links`, `tenant_data_keys`, `tenant_storage_usage`,
    `file_settings`, all with RLS;
  - real-type sniffing and blocking (default list of executables and scripts, tenant-editable);
  - safe names; chunked AES-256-GCM with range reads; per-tenant data keys wrapped by the
    installation key ring (`SUPPORTX_FILES_KEYS`; rotation and re-wrap);
  - streaming upload through the API (size, quota, type checked before storing; S3 multipart);
  - scan consumer and sweep with clamd, no-scanner and fake adapters (retries, "could not be
    checked", rescan);
  - lossless EXIF/GPS/XMP stripping (orientation kept) and Pillow thumbnails under bomb limits;
  - links valid 5 minutes, bound to the user; ranged content route with nosniff and sandbox CSP;
  - inline images and thumbnails; delete with a 24 h grace; purge; purge with the record;
  - `storage_gb` licence limit; rules, usage and scanning status for administrators (warnings
    for no scanner, unreachable scanner, signatures older than 7 days, unscanned and failed
    files); hourly scanner check with a metric;
  - the work_items access port (private-note files for staff only);
  - audit actions; labels en/ar/ur; dev key ring and clamd address; chart env wiring;
  - `docs/architecture/files.md` (backup and restore of the key ring, rotation);
  - tests: 35 unit, 19 with Postgres and S3 storage.
- [x] **Session 2 (screens and editor, 2026-10-26):**
  - api-client `files.ts`: raw-body uploads with progress (XHR, same CSRF, client and idempotency
    headers), record files, links, delete, drafts attach, rules, usage, status, rescan;
  - `@supportx/ui` `files/`: `Attachments` (drag and drop, picker, paste; the tenant's size and
    type rules checked before sending; at most 3 uploads at once with progress; live state in
    words; preview, download, delete, rescan; "Staff only" for private notes), `FilePreview`
    (image in the dialog, PDF in the browser's viewer via a fresh link), `FileStateTag`;
  - incident page: the record's files under the description; each reply's or note's files on its
    card; the composer takes files and pasted images as drafts and attaches them to the saved
    entry; the description's pasted images too; live through `files.changed` on the record
    channel (drafts: the personal channel, `usePersonalChannel`);
  - editor: `@tiptap/extension-image` node holding only `data-file-id` (uploading, checking,
    blocked or image), paste and drop of image files; lane A's placeholder replaced; the
    server sanitiser keeps `<img data-file-id alt>` only (UUID-checked, no `src`, no remote or
    `data:` images); read-only view fills the address from the ID;
  - Admin > Files (rules with If-Match, usage against `storage_gb`, scanning status) and the
    administrators' banner (`files.manage`);
  - inline PDFs are served without CSP `sandbox` (browsers refuse their PDF viewer in a sandbox;
    still `default-src 'none'`), every other file with it;
  - labels en/ar/ur; tests: ui 10, console 4, API 21, sanitiser.
- [x] **Session 3 (platform and hardening, 2026-10-26):**
  - ClamAV chart component: clamd and freshclam as non-root, signatures init container, PVC,
    network policy, private mirror value; `deploy/scripts/clamav-signatures.sh` for air-gapped
    signature bundles; verified 2/2 Running on k3d, EICAR found by the real clamd;
  - operator commands `python -m tooling.files_keys check|rewrap|rotate` (tested);
  - uploads reworked for load: owner, size and quota in a short transaction of their own, the
    stream with no database connection held, at most 8 writing per process
    (`SUPPORTX_FILES_UPLOAD_CONCURRENCY`), 5 MiB S3 parts; load check 50 x 25 MB all stored,
    57 MB/s, peak 389 MB;
  - scans stream to clamd (no whole file in the worker); image processing only up to 50 MB;
    consumers memory limit 768Mi;
  - stack-smoke runs a real ClamAV (signatures cached weekly); Playwright journey
    `files.spec.ts`: checking then ready live, image preview, EICAR blocked, too-large refused,
    axe in light, dark, high contrast and Arabic, Admin › Files;
  - `docs/architecture/files.md`: memory and connections, ClamAV, offline signatures, key
    commands.
  - Not built: a per-tenant "rotate data key" button for administrators. D-082 D2 rotation is
    covered by the operator command; a tenant button adds little (data keys are wrapped by the
    installation key either way). **V1** (D-084).

### [x] BRAND — SupportX branding (lane B; product owner request; D-078; done 2026-10-26)
- **Goal:** The SupportX logo and colours everywhere SupportX shows its own brand, from one place
  that WP-017 replaces per tenant.
- **Done:** `make brand-assets` (`backend/tooling/brand_assets.py`, standard library only) makes
  every asset from `docs/brand/supportx-logo-dark-text.png`: logos with dark text, with white
  text and in one colour, icon, `favicon.ico` (16/32/48), 180/192/512 px icons, `site.webmanifest`,
  Keycloak login theme `supportx`, and `docs/brand/preview.png` (everything on white and
  #141414). Colours in `packages/ui/src/brand/palette.json`: primary #7e40d1, gradient
  #6060de → #951ab6, all pairs AA (high contrast AAA); `make lint` checks them. Logo in the
  console top bar and sidebars (icon when compact), portal header, portal welcome band in the
  gradient, header gradient accent, favicons, pre-load splash, session, sign-in-error and crash
  screens, a new About dialog (version from `/api/v1/health`), and the Keycloak login page
  (Compose mount, Helm ConfigMap, realm `loginTheme`). Links use the brand colour in every mode
  (Ant Design's default blue was 4.1:1). Product name label "SupportX". e2e `branding.spec.ts`
  (axe in light, dark, high contrast, Arabic RTL). `docs/architecture/branding.md`.
- **Upgrade step (2026-10-26, product owner request):** `tooling/keycloak_theme.py` gives a realm
  without a login theme the `supportx` theme and never replaces a chosen one; a chart Job per Helm
  revision (`keycloak.setLoginTheme`) and `make keycloak-theme` for Compose. Applied to the shared
  dev Keycloak (container recreated with the theme mount) and to k3d (Helm upgrade).
- **Not done:** e-mail templates (none exist yet; WP-023/WP-024 use the same files). Per-tenant
  branding is WP-017.

### [x] WP-018 — Tamper-evident audit log (D-034; MVP per D-058; D-076; ADR-027; done 2026-10-26)
Plan: ~/Desktop/wp-018-plan.md (approved with D-076). Three sessions.
- [x] Session 1 (backend core): module `audit`, migration 0014 (numbered 0013 until lane A's
  0013 merged first) (partitioned `audit_entries`,
  queue, chain, personal data, anchors, settings, verification runs; definer functions
  `audit_seal`, `audit_erase_subject`, `audit_tenant_ids`, `audit_ensure_partitions`),
  `audited` / `audit_read` route dependencies, refused-attempt observer and probing alert,
  sealing consumer, module schedules in the consumers worker (seal sweep, anchors, daily and
  weekly verification, partitions), Ed25519 anchors with key rotation, verification, erasure,
  Auditor system role, API (`/audit/entries`, `/audit/status`, `/audit/verification-runs`,
  `/audit/settings`), wiring of every existing privileged route and sign-in, labels en/ar/ur,
  ADR-027, D-076.
- [x] Session 2: shared storage component (`app/shared/storage`, aioboto3, S3 API only) and a
  minimal single-node SeaweedFS 4.48 in the Helm chart (dev and single-node profiles; smoke-
  tested on k3d in a throwaway namespace, auth enforced); exports (JSONL/CSV, signed manifest,
  standalone `verify_export.py`, 7-day expiry, visible failures), saved searches, realtime list
  channel, history link on incidents (REQ-AUD-006), console screens (Admin › Audit log: log with
  filters and the live "new entries" pill, entry drawer, integrity panel, exports, settings) and
  the console banner; signing key and storage keys in the chart and `deploy/scripts/secrets.sh`
  (missing keys are added to an existing Secret, existing values never changed); CI runs
  SeaweedFS for the export tests.
- [x] Session 3: retention (`audit__retention`, daily): whole months past retention archived to
  `audit/archive/<tenant>/<yyyy-mm>.zip`, read back and verified, then `audit_advance_cutoff()`
  hides them by RLS and deletes their personal rows; `audit_drop_expired_partitions()` drops a
  month once every tenant has passed it. Failures (no or failing storage, unsealed entries, out-
  of-order positions, unverifiable archive) leave a failed row, an audit entry, the
  `archive_failed` banner, a metric and an error log. Restore for investigation
  (`audit_restored`, 7 days, verified again), Admin › Audit log › Archives tab, labels en/ar/ur.
  Verification and exports start after the archived positions; entry lookups are bounded by
  time (18x faster verification). Volume test: 100k in CI, 10M nightly
  (`.github/workflows/audit-scale.yml`). `docs/architecture/audit.md`, e2e journey
  `audit.spec.ts`.
- **Not done in WP-018 (follow-ups):**
  - partitioning and retention of `field_changes` (the WP-012 field history). It is the work
    item engine's table, owned by lane A. Rule decided (D-077): kept while the record exists,
    purged with the record (audited); monthly partitioning later;
  - WI-020 AC3 (purge records after retention), which waited for this WP;
  - archives hold at most 1M entries per month (the export limit) and are built in memory. A
    month above that fails visibly (`audit_export_too_large`); a streaming archive is needed
    before a tenant reaches that volume.
  - **10M sealing throughput (fixed, migration 0017, branch `fix/audit-seal-volume`):** the
    first full 10M run on GitHub (run 40280703924) sealed all 10M entries but at 875/s. Measured
    on one batch of 5,000 at 10M (98 partitions): the batch query read the tenant's whole log
    (hash join or entry-driven nested loop, about 10 s) and was JIT-compiled on every call
    (677 functions, 2.1-2.5 s). Not the partition count as such: the test's 98 partitions are
    realistic for long retention, so the test spread stays. Fix: batch from the queue, entries by
    key (LATERAL), `jit = off` on `audit_seal`. After: one batch query 11.9 ms; sealing at 10M
    18,000-29,000/s locally (was about 1,100-2,000/s locally with the old function); 100k test
    44,572/s (was 8,415/s).
- **Goal:** The §7.4 audit log: who did what, when, from where, provably unchanged.
- **Scope:** Append-only audit records for privileged actions and record changes (built on the
  WP-012 field history), each hashed with the previous record's hash per tenant (hash chain),
  periodic anchors, a verification tool and an export for auditors; retention and archiving
  (partitioning of `field_changes` and the audit table); GDPR erasure that keeps the chain
  verifiable.
- **Acceptance:** Editing or deleting any stored audit row is detected by the verifier; export
  of a tenant's log for a date range; retention job tested on 10M rows.
- **Depends on:** WP-012, WP-014

## Session log (newest first)

One file per session in `docs/progress-log/` (D-123); `make progress-log` renders them
newest first to `docs/_build/PROGRESS-log.md`. Add an entry as a new file, never here.
