# Entitlements: features, limits and licence state

What a customer may use (architecture.md §13; WP-009; ADR-021). One interface answers every
entitlement question, so SaaS and on-prem behave the same way and no code ever asks "am I running
as SaaS?" (CLAUDE.md rule f).

## In one paragraph

Every tenant has an **entitlement**: an edition (Essentials, Professional, Enterprise), the
features that edition includes plus any add-ons, counted limits (technicians, assets, department
desks, MSP customers, AI agent runs per month) and a term (start, expiry, maintenance end, grace
days). Where it comes from depends on configuration: a subscription row in SaaS, a licence file
on-prem. Everything else in the product only asks the licensing module: *is this feature
included? is there room for one more technician? may this tenant make changes right now?*

## Editions and features

The catalogue lives in one file: `backend/app/modules/licensing/domain/catalogue.py`. Each edition
includes everything in the one below it (product-plan.md §9).

| Edition | Adds these features | Default limits (technicians / assets / department desks / MSP customers / AI runs per month) |
|---|---|---|
| Essentials | incident, service_request, knowledge, sla, ai_assist | 10 / 1,000 / 1 / 0 / 500 |
| Professional | problem, change, release, catalog, cmdb, assets, discovery, procurement, workflows, ai_agents, monetx_integration, field_access, personal_data_log, field_encryption | 50 / 10,000 / 1 / 0 / 5,000 |
| Enterprise | projects, esm, msp, advanced_reporting, sandbox, config_as_code, custom_functions, local_ai_runtime, compliance_packs | 250 / 50,000 / unlimited / 25 / 50,000 |

The default limits are placeholders until there is commercial input; a subscription or licence
that names a limit always wins. Requesters (end users) are never counted. On screen, every code
appears through labels: `feature.change` → "Change Management", `edition.enterprise` →
"Enterprise", `limit.technicians` → "Technicians" (English and Arabic, CI-checked).

## Licence states

The state is never stored. It is worked out from the term each time it is needed, so a licence
moves from active to grace to read-only on time without any background job:

| State | When | What happens |
|---|---|---|
| **active** | inside the term | everything the plan includes works |
| **grace** | expired (or, from WP-013, the licence stopped matching the machine) for at most `grace_days` (default 14) | everything still works; admins see a warning |
| **read_only** | after the grace period, or the subscription is suspended | people can view and export everything; every change is refused. Nothing is deleted or hidden. |
| **invalid** | no subscription or licence at all, or not valid yet | no features, no changes |

## Read-only mode and background work (ADR-055, D-201)

HTTP refuses changes from a read-only tenant in the route gate. Background work follows the same
rule through `app/shared/tenants.py`, and declares what it does for a tenant whose licence does
not allow writes (`licensing.may_write`: active or grace):

| Policy | Meaning | Where it's applied |
|---|---|---|
| `Keep("D-201: <why>")` | runs as normal: an exception D-201 lists (intake, SLA measuring and notifications, backups, audit, security, directory sync) | nothing to do |
| `Skip(PausedCategory.X)` | not run for that tenant; the admin banner lists `X` as paused | `each_tenant` leaves the tenant out; the consumer runner acks the event as `skipped_read_only` |
| `Refuse(PausedCategory.QUEUED_JOBS)` | queued-job runners: each job is refused with `read_only_mode` and can be re-run after restore | `each_tenant` yields a `TenantTurn`; the runner stores `turn.refusal()` |

**A new schedule** passes `when_read_only=` on its `ScheduleSpec` and walks tenants with the same
policy, never with `SELECT audit_tenant_ids()` itself:

```python
WHEN_READ_ONLY = Skip(PausedCategory.REPORTS)

async def report_schedule(database: Database, settings: Settings) -> None:
    async for tenant in each_tenant(
        database, purpose="analytics__report_schedules", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            ...

ScheduleSpec("analytics__report_schedules", 60, report_schedule, when_read_only=WHEN_READ_ONLY)
```

A `Keep` schedule only declares its policy (`ScheduleSpec(..., when_read_only=Keep("D-201: ..."))`):
it runs for every tenant as before, so it may keep its own tenant loop, and many are not per
tenant at all (audit partitions, the session-key announcement). The guard checks the walk for
`Skip` and `Refuse` schedules only.

**A new consumer** passes `ConsumerSpec(..., when_read_only=Skip(...))` or `Keep("D-201: ...")`.
With `Skip` the handler is never called for a read-only tenant. The event is claimed in
`processed_events` with the outcome `skipped_read_only` and its type, one coalesced line goes to
the system log (`licensing.read_only.events_skipped`), and the event is acknowledged and never
replayed. Only a transactional consumer can `Skip`, and no consumer can `Refuse`.

**A Temporal activity** that changes records wraps itself with `workers/read_only.py`'s
`guarded(policy, purpose=..., tenant_of=..., when_skipped=...)`, which returns a normal result the
workflow understands. The workflow timers use it: `fire` answers False, and `next_wake` answers
"in 15 minutes", so nothing spins. The SLA timers are `Keep`.

- **The guard:** `backend/tests/test_read_only_guard.py` fails for a schedule or consumer that
  doesn't declare a policy. Those that existed before D-201 are on its allow-list and count as
  `Keep` until their lane converts them (the trim; no ratchet).
- **Restore:** `RESTORE_WINDOW` (24 hours) and `stale_on_restore(due_at, now)` let an action that
  came due long ago be recorded as skipped instead of run (ADR-055 §6).
- **No licence check in a process** (licensing not imported, or no entitlement service
  installed): every tenant counts as writable, with one warning. A tenant whose state can't be
  read is left out of that run and asked again next time.
- **Seeing it:** `GET /api/v1/entitlements/paused` (`licence.manage`) answers
  `{writable, state, state_reason, paused}`. The read-only banner lists `paused` for licence
  admins (`read_only_paused.*` labels). The metrics are
  `supportx_read_only_skipped_runs_total{purpose,category}` and
  `supportx_consumer_skipped_read_only_events_total{consumer}`.

## How a module declares its feature

One line in the module's `ModuleSpec` (`backend/app/modules/<module>/__init__.py`):

```python
module = ModuleSpec(name="changes", routers=[router], feature="change")
```

That is all. The module registry wraps every route of the module with the entitlement guard
(`backend/app/core/entitlements.py`): a tenant whose plan lacks `change` gets 403 for every route
of the module, reads included. The feature key must exist in the catalogue or the app refuses to
start. Modules without `feature` (identity, organization, licensing, system) are available in every
edition.

Two decorators mark exceptions on single endpoints:

- `@read_only_exempt`: a POST that must keep working in read-only mode (exports, "download my
  data"). GET, HEAD and OPTIONS never need it.
- `@entitlement_exempt`: a route that runs before there is a tenant (health probes, the login flow).

Inside services, ask the interface directly (all in `app.modules.licensing`):

```python
await licensing.require_feature(tenant_id, Feature.AI_AGENTS)   # 403 entitlement_required
if await licensing.has_feature(tenant_id, "cmdb"): ...
state = await licensing.current_state(tenant_id)                 # active / grace / read_only / invalid
check = await licensing.check_limit(session, LimitKey.ASSETS)    # advisory: used, limit, allowed
left = await licensing.remaining(session, LimitKey.ASSETS)       # None = unlimited
```

## Counted limits (adding a technician, an asset, a desk)

The module that owns the records counts them; licensing never reads another module's tables. The
owner registers a counter in its `ModuleSpec`:

```python
module = ModuleSpec(..., usage_counters={"technicians": count_technicians})
```

Before adding one, in the **same transaction** that inserts it:

```python
await licensing.reserve_capacity(session, LimitKey.TECHNICIANS, code="technician_limit_reached")
```

`reserve_capacity` takes a PostgreSQL advisory lock for (tenant, limit), counts, and refuses with
403 when the limit would be exceeded. Concurrent additions queue on the lock, so two (or twenty)
people signing in at the same moment can never go over the limit: proven by a 20-way race test.
`hold_limit` takes the same lock earlier, when the caller must first look at its own data (e.g.
"is this user already a technician?").

Technicians are checked at just-in-time provisioning (`identity_access/service/users.py`): only a
**new** technician seat is checked (a new user, or a requester promoted to technician in
Keycloak). Existing technicians are never re-checked, so lowering the limit below current use
locks nobody out (§13.6); it only stops further additions.

## What users see when blocked

Every refusal is an RFC 9457 problem with a code the UI turns into a translated message:

| Code | When | English message |
|---|---|---|
| `entitlement_required` (params: `feature`) | the plan does not include the module | "Your plan does not include this feature." (plus the feature's label) |
| `read_only_mode` (params: `reason`) | any change while read-only or invalid | "Your organisation is in read-only mode. You can view and export data, but changes are paused until the licence is renewed." |
| `technician_limit_reached` (params: `limit`, `max`) | a new technician signs in or switches in, and all seats are taken | "All technician seats in your organisation’s plan are in use. Ask your administrator to free a seat or add more." |
| `limit_reached` (params: `limit`, `max`) | any other counted limit | "Your plan’s limit for this has been reached. Ask your administrator to extend the plan." |

A browser login that is refused lands back on the app with `?auth_error=technician_limit_reached`
and the same translated message (never raw JSON).

During the grace period, responses to tenant admins carry `SupportX-Licence-State: grace`,
`SupportX-Licence-Grace-Ends` and `SupportX-Licence-Days-Left`, and `GET /api/v1/entitlements`
returns `admin_warning: true`, so the console can show a banner ("Licence warning: renew before the
grace period ends to avoid read-only mode.").

## Warnings before limits and expiry (REQ-ADM-110)

Tenant admins hear about a problem before it happens:

- **In the console** (`packages/ui` `LicenceBanners`), admins only, each dismissible for the
  browser session until it changes. It shows a counted limit at 90 % use (9 of 10 technicians)
  and the licence ending 30, 7 and 1 days ahead. It only displays what `GET /api/v1/entitlements`
  says (rule 5f).
- **As a notification** (`licensing__warnings`, hourly), to the holders of `licence.manage` only,
  with counts and dates only. The events are `licensing.limit_warning.raised` and
  `licensing.expiry_warning.raised`, and the notifications are `licence.limit_warning` and
  `licence.expiry_warning`. It runs in read-only mode too (D-201: licence notices are kept).

Each notice is claimed once in `processed_events` (no table of its own), keyed in
`licensing/domain/warnings.py`:

- **Limit:** tenant, limit, the limit's value, the term and the UTC month. A raised limit or a
  new or renewed term warns again at once. While use stays at 90 % or more, admins are told **at
  most once a month**.
- **Expiry:** tenant, term and step (30, 7, 1). Each step is told once per term.

Claims live as long as `processed_events_retention_days` (30 by default, 7 at least). **If
retention is set below 31 days, the limit notice can repeat about once per retention period**
while use stays at 90 % or more, because the month's claim is pruned before the month ends. The
console banner shows the ongoing state in between.

## GET /api/v1/entitlements

For the UI to hide menus it cannot use and show notices. The server stays the real enforcement.

```json
{
  "edition": "professional", "state": "active", "state_reason": null, "writable": true,
  "grace_ends_at": null, "days_left": null, "admin_warning": false,
  "features": ["ai_agents", "ai_assist", "assets", "catalog", "change", "..."],
  "limits": [{"key": "technicians", "limit": 25, "used": 7, "remaining": 18}, "..."],
  "term": {"starts_at": "...", "expires_at": null, "maintenance_until": null, "grace_days": 14}
}
```

`used` is shown to technicians and admins only (requesters get `null`), and stays `null` for limits
no module counts yet (assets, departments, MSP customers, AI runs). No secrets: no signature,
customer name, licence ID, installation ID or fingerprint.

## Where the data comes from: providers

`SUPPORTX_ENTITLEMENT_PROVIDER` picks one (read only inside the licensing module):

| Value | Provider | Source |
|---|---|---|
| `subscription` (default) | `SubscriptionProvider` | `tenant_subscriptions`: one row per tenant (edition, add-on features, limit overrides, term, status). A platform table: the app reads only its own tenant's row and can never write it; plans are written by platform tooling as the migrator role (`make db-seed`, `make dev-subscription`, later the SaaS control plane, §13.8). No row = no entitlement. |
| `licence_file` | `LicenceFileProvider` | the licence JSON at `SUPPORTX_LICENCE_FILE` (§13.3 format), read and verified at startup; the same licence applies to every tenant of the installation. |

Tests use `StaticProvider` (fixed entitlements per tenant).

**The licence core (WP-013, ADR-057).** `licensing/infra/onprem.py` verifies the file with the
compiled `supportx_licence` wheel (private repository, pinned in `deploy/licence-core.lock`) and
hands the provider only the fields the signature covers. An unsigned licence is accepted only in
the `dev` and `test` profiles. A dev build of the core (one that accepts the dev-test key) is used
only with `SUPPORTX_LICENCE_ALLOW_DEV_CORE=true`, which the settings refuse outside dev and test.

**A refused licence is read-only, never a refusal to start (D-212).** No core in the image, a dev
core outside dev and test, an unreadable or malformed file, an unsigned licence in production, or
a signature that is malformed, unknown or invalid: the provider keeps the reason code
(`provider.refusal`, `licensing.licence_refusal()`), every tenant is read-only with the reason
`licence_refused` (`Entitlement.refused_licence()`: every module readable, nothing writable), the
API logs `licence_refused reason=<code>`, each start writes `licensing.check_failed` to every
tenant's system log, and `/ready` reports `licence: licence_refused` as a warning. Only the state
and the reason code are shown, never the licence's contents or the fingerprint.

## Caching

Entitlements are cached per tenant in Valkey (`<prefix>ent:<tenant>`, TTL
`SUPPORTX_ENTITLEMENT_CACHE_TTL_SECONDS`, default 300 s). Every plan change writes
`licensing.entitlement.changed` to the outbox in the same transaction; the consumer
`licensing__invalidate_cache` bumps the tenant's cache generation, and every API process reads the
new plan on its next request (about a second end to end on the dev stack). A generation counter
stops a request that read the old plan just before the change from writing it back afterwards.
If Valkey is down, the provider is asked directly; Valkey never decides an entitlement. Rate-limit
budgets (WP-008) are multiplied by edition: Essentials ×1, Professional ×2, Enterprise ×4.

## Where WP-013 plugs in

WP-013's public half comes in two parts; nothing outside the licensing module changes.

1. **Signature (S2a, done).** `build_provider()` uses `LicenceCoreVerifier` (`infra/onprem.py`).
   Contract (`service/ports.py`, `LicenceVerifier.verify(raw) -> bytes`): the fields the
   signature covers, as JSON, or `LicenceRejectedError(reason=...)`; the provider parses only
   what this returns, never the raw file.
2. **The installation binding (S2b; 0238, 0242; D-213).** API processes never read the
   installation key, so they never decide the binding: the **licence worker**
   (`workers/licence_check.py`, its own ServiceAccount, the only reader of the key Secret)
   does, once at start and every 15 minutes (`service/licence_check.py`), one runner at a time
   (a transaction-level advisory lock):
   - the stored licence (`licence_state.document`; it wins over the mounted file, which stays
     the bootstrap and break-glass copy), verified by the core, and **anti-rollback first**: its
     stamp, built from the verified payload only, against the seal Secret's (an older one is
     `licence_rolled_back`, whoever wrote it);
   - the core's verdict (the clock seals, the `k8s-v1` fingerprint, the binding), then the
     keystore rules (the seal gone after activation, or a key that is not the recorded one:
     read-only at once; an unread one: an alert only);
   - transitions only, against the STORED last decision (a restart never announces twice), to
     the platform audit chain; the decision to `licence_state`; **then** the seal (a crash
     between leaves the seal older, which is harmless; never newer, which would read as a
     rollback); then `licensing.entitlement.changed` in each tenant's outbox.
   Each API process reads the stored decision at most every 30 s (`infra/stored_binding.py`,
   `domain/stored_decision.py`): read-only with the worker's codes (`licence_binding`), or a
   grace clock; a missing row after activation is read-only (`licence_state_missing`), a decision
   older than 45 minutes (the worker stopped) is `licence_unverified` with grace from when it was
   decided, and a failed read keeps the last known state (a cold start: grace, never active).
   The licence's own end date still comes from the verified licence on every request (D-212).
3. **Licence import (§13.2).** `python -m workers.licence_check --import FILE`, in the licence
   worker's pod; refused when older than the seal's or the database's accepted licence (a
   same-day one needs its signed `supersedes`); audited (`licensing.licence_imported`), then one
   check. Works while read-only (D-212). The upload screen follows D-217 (home-organisation
   admins, a recent sign-in, audited, on the Security overview).

**Threat notes (lane C, 12-11).** A database superuser can `UPDATE licence_state SET last_state =
'active'`: the licence worker rewrites the decision within 15 minutes, and the seal Secret outside
the database (the accepted stamp, the last-seen seal, the chain head) stays the anchor a database
edit cannot move. Deleting the row is read-only (`licence_state_missing`), never a fall-back to
the file. Stopping the worker ends in read-only after the grace period, never in "active forever".

**Upgrades (§13.5).** `app.modules.licensing.upgrade_check` runs as a Helm pre-upgrade hook in the
new image and stops a release dated after `maintenance_until`; see docs/deployment.md,
"Upgrading: the licence check". The running release enforces the same rule itself: with
its release date (`app/build_info.py`, fixed at image build and never an environment variable an operator could override), a licence whose `maintenance_until` ends before it
makes every tenant read-only with the reason `maintenance_expired` (`Entitlement.maintenance_expired`),
so stepping around the hook never ends writable (lane C's #833 review).

## Guards

- **No deployment-mode checks**: `app/modules/licensing/tests/test_deployment_mode_guard.py` parses
  every Python file in `app/` and `workers/` and fails on identifiers or strings like `saas`,
  `on_prem`, `air_gapped`, `deployment_mode`, or use of the provider settings, outside the
  licensing module.
- **Only licensing touches providers**: import-linter contract "Only the licensing module touches
  entitlement providers" (`backend/pyproject.toml`).
- **No self-granted plans**: the application role has SELECT only on `tenant_subscriptions`, and
  only for its own tenant (RLS guard + tests).

## Known gaps

- On-prem limits are counted per tenant. An installation with several tenants (MSP on-prem) would
  need installation-wide counting through a platform-level usage counter.
- Assets, department desks, MSP customers and AI agent runs have no counters yet; they arrive
  with their modules (`usage_counters`), and AI runs need a monthly meter.
- The UI does not read `/api/v1/entitlements` yet (menus, banners): WP-010/WP-015. Live refresh of
  open consoles on `licensing.entitlement.changed` comes with the realtime fan-out (WP-011).
- Admin targeting uses the `tenant_admin` realm role until the policy layer exists (WP-016).
- Deleted users do not exist yet; when they do, re-provisioning a soft-deleted technician must
  take a seat again.
