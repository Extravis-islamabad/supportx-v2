# Local development setup

This guide gets the SupportX v2 backing services (database, auth, messaging, storage and so on)
running on your machine with Docker Compose. It is for **local development only**. Real
environments (SaaS, private cloud, on-prem) are deployed with the Helm chart (WP-014).

Everything lives in `deploy/compose/` and is driven from the repository root with `make`.

## 1. Prerequisites

| What | Notes |
|---|---|
| Docker Desktop (Mac or Windows) or Docker Engine (Linux) | Docker Compose v2 (`docker compose`) is included. |
| **At least 8 GB of memory for Docker** | Docker Desktop → Settings → Resources → Memory. The core set needs about 1 GB and the full set about 3.5 GB, but other containers and Docker's own VM need room too. |
| About 6 GB free disk | For images (≈ 4 GB) and data volumes. |
| `make`, `bash`, `curl`, `openssl` | Already present on macOS and most Linux systems. |
| uv and pnpm | Only for the application code (see `README.md` and `make setup`), not for this stack. |

Apple Silicon (M1–M4) Macs are fully supported: every image used is multi-arch (amd64 + arm64).

## 2. First-time setup

**Generated files (D-127).** The OpenAPI contract, the TypeScript API types
(`frontend/packages/api-client/openapi.json`, `src/schema.ts`) and the backend's label dictionary
(`backend/app/shared/labels/resources.json`) are generated, never committed. `make setup` writes
them; after pulling or changing an API or a label, run `make generated` (the frontend's lint,
typecheck, test and build scripts also write them when they are missing). They are never merged by
hand: on a conflict there is nothing to merge, just regenerate.

```bash
make dev-init     # creates deploy/compose/.env with random passwords (never overwrites it)
make dev-up       # starts the core services and waits until all are healthy (~1 min first time)
make dev-check    # proves each service works; prints a PASS/FAIL table
```

The first `make dev-up` downloads the images, which can take several minutes on a slow link.

`deploy/compose/.env` holds every dev password. It is git-ignored, unique to your machine, and
readable only by you. Look there whenever you need a password (see the table below).

## 3. Daily use

| Command | What it does |
|---|---|
| `make dev-up` | Start the **core** services (enough for most backend and frontend work). |
| `make dev-up-full` | Start core **plus** Temporal, Temporal UI, OpenSearch, ClickHouse and ClamAV. The first start takes several minutes because ClamAV downloads its virus signatures. `make backend-env` points the API at ClamAV only when clamd answers, so run it after this (a core-only stack has no scanner: files wait as "scanning" and /ready lists no malware_signatures check). |
| `make dev-up-scan` | Start **only ClamAV** (from the full set) beside a running core stack, without Temporal, OpenSearch or ClickHouse. It needs about 1-1.5 GB of RAM, and the first start takes a few minutes while it downloads the virus signatures (`make dev-ps` shows it healthy when done; then run `make backend-env`). Without a scanner, uploaded files wait as "scanning". |
| `make dev-ps` | Show every service and whether it is healthy. |
| `make dev-logs` | Follow all logs. One service only: `make dev-logs s=keycloak`. |
| `make dev-check` | Check every running service end to end. Services from the full set that are not running are reported as SKIP. |
| `make dev-down` | Stop everything. **Your data is kept** and is there again on the next `make dev-up`. |

You can switch between core and full at any time: `make dev-up` after `make dev-up-full` leaves
the full services running. Use `make dev-down` to stop everything.

### Running the console and portal (WP-010)

```bash
make backend-dev                                     # API on 127.0.0.1:8000
make worker-relay & make worker-consumers            # events (plan changes, cache refresh)
make worker-fanout                                   # live screens (WP-011): events → Centrifugo
make worker-indexes                                  # custom field indexes on request (D-088)
cd frontend && pnpm --filter @supportx/console dev   # http://localhost:5173
cd frontend && pnpm --filter @supportx/portal dev    # http://localhost:5174
```

Sign in with the dev users from section 4. Things to try: the navigation and **Ctrl+K**;
**Appearance** (navigation: top bar / side bar / compact side bar, stored on the server; light /
dark / high contrast, right-to-left, language); the tenant switcher
(multi@demo.test belongs to both companies); **Admin › Users** (as admin@demo.test); **My
profile** in the user menu (open it in two browsers and save in both to see the conflict
dialog); `/dev/components` (development builds only: chart, every error message). Licence states
are driven with `make dev-subscription` (see "Plans and licence limits"). Playwright: `make e2e`
(frontend/e2e/README.md), or `make e2e-smoke` for the ~5-minute `@smoke` subset. How the
frontend is built: docs/architecture/frontend.md.

## 4. Services, ports and logins

All ports are bound to `127.0.0.1` only, so nothing is reachable from your network. They are in
the 2xxxx range to avoid clashing with other projects; each one can be changed in
`deploy/compose/.env`.

| Service | Set | Local address | Dev login (password variable in `.env`) |
|---|---|---|---|
| PostgreSQL 16 + pgvector | core | `localhost:25432`, databases `supportx`, `keycloak`, `temporal`, `temporal_visibility` | App: `supportx_app` / `SUPPORTX_APP_PASSWORD`. Outbox relay: `supportx_relay` / `SUPPORTX_RELAY_PASSWORD`. Migrations: `supportx_migrator` / `SUPPORTX_MIGRATOR_PASSWORD`. Admin: `postgres` / `POSTGRES_SUPERUSER_PASSWORD` |
| PgBouncer (transaction mode) | core | `localhost:26432`, database `supportx` | `supportx_app` / `SUPPORTX_APP_PASSWORD` |
| Valkey | core | `localhost:26379` | password `VALKEY_PASSWORD` (no username) |
| NATS + JetStream | core | `nats://localhost:24222`, monitoring <http://localhost:28222> | none (dev) |
| Keycloak (dev mode) | core | <http://localhost:28080> (admin console), health <http://localhost:28090/health>; realm `supportx` imported from `deploy/helm/supportx/files/keycloak/dev/` | `admin` / `KEYCLOAK_ADMIN_PASSWORD`; test users below |
| Centrifugo | core | <http://localhost:28000> (admin UI at `/`), WebSocket `ws://localhost:28000/connection/websocket` | admin UI password `CENTRIFUGO_ADMIN_PASSWORD`; server API key `CENTRIFUGO_API_KEY` |
| MinIO (S3) | core | API <http://localhost:29000>, console <http://localhost:29001>, bucket `attachments` | `supportx` / `MINIO_ROOT_PASSWORD` |
| Mailpit (fake email) | core | web inbox <http://localhost:28025>, SMTP `localhost:21025` | none; SMTP accepts any login |
| Temporal | full | gRPC `localhost:27233`, namespace `default` | none (dev) |
| Temporal UI | full | <http://localhost:28233> | none (dev) |
| OpenSearch | full | <http://localhost:29200> | none: security plugin disabled for dev |
| ClickHouse | full | HTTP <http://localhost:28123>, native `localhost:29010`, database `supportx_analytics` | `supportx` / `CLICKHOUSE_PASSWORD` |
| ClamAV (clamd) | full | `localhost:23310` | none |

Quick connection examples:

```bash
source deploy/compose/.env
psql "postgresql://supportx_app:$SUPPORTX_APP_PASSWORD@localhost:26432/supportx"   # via PgBouncer
valkey-cli -p 26379 -a "$VALKEY_PASSWORD" ping                                     # or redis-cli
curl -u "supportx:$CLICKHOUSE_PASSWORD" 'http://localhost:28123/?query=SELECT%20version()'
```

### Database roles (why there are four)

- `supportx_app` is what the API and the consumer worker use. It is **not** a superuser, owns nothing and has
  **no `BYPASSRLS`**, so PostgreSQL row-level security always applies to it. This is what keeps one
  tenant's data invisible to another (CLAUDE.md rule a). `make dev-check` proves it.
- `supportx_migrator` owns the `supportx` database and schema; Alembic migrations run as this role.
  Tables it creates are automatically usable (read/write, no DDL) by `supportx_app`.
- `supportx_relay` is used only by the outbox relay (WP-007). It can read and mark the rows of
  `outbox_events` for every tenant and has **no access to any other table** (not even `users`).
  See [docs/architecture/events.md](architecture/events.md#database-roles).
- `postgres` is the bootstrap superuser, used only by the init script, `db-bootstrap` and
  `dev-check`.

The app connects through PgBouncer (transaction pooling). Migrations, the outbox relay, Keycloak
and Temporal connect to PostgreSQL directly.

**Upgrading an existing dev stack to WP-007:** run `make dev-init backend-env` (adds the relay
password and URL to your `.env` files without touching existing values), then `make db-migrate`.
`db-migrate` first runs `make db-bootstrap`, which creates any role your data volume does not
have yet (here `supportx_relay`); it never changes existing passwords or data.

### Database: migrations and demo data

```bash
make backend-env    # writes/updates backend/.env (adds missing settings, never overwrites)
make db-migrate     # create/upgrade tables (as supportx_migrator, directly to PostgreSQL)
make db-seed        # dev tenants + plans (idempotent, never deletes or changes existing data)
make showcase-seed  # Showcase Company for demos (see below)
```

Both seeds finish by registering each tenant's own host (`demo.localhost`, `other.localhost`,
`showcase.localhost`) as a sign-in address on the console and portal clients, through the real
D-190 job (`make sign-in-addresses mode=deploy`), as production does. Without it, the first
normal sign-in on a tenant host (for example after signing out of a quick sign-in) ends on
Keycloak's "Invalid parameter: redirect_uri". **An existing stack:** run `make keycloak-identity`
once if you never have, then `make sign-in-addresses mode=deploy`.

```bash
make db-guard       # check that every table is tenant-isolated (RLS)
make db-current     # which migration the database is at
make db-bootstrap   # create missing roles/grants (run automatically by db-migrate)
```

### Showcase Company (demos, D-124)

`make showcase-seed` fills a separate tenant, **Showcase Company** (slug `showcase`), with data to
show: two sites, three support groups, ten people, sixty incidents in realistic states with
replies, and a shared dashboard. It is for demos only: the e2e suite keeps Demo Company (`demo`)
and the isolation tests Other Company (`other`); the seed refuses any other slug and never touches
them. It is idempotent: a second run adds only what is missing and changes nothing.

1. Set `SHOWCASE_PASSWORD` in `deploy/compose/.env` (12+ characters, upper and lower case, a
   digit and a special character).
2. `make showcase-seed`. It creates the Keycloak organization and its two sign-ins through the
   admin API when they are missing (fresh installs already have them from the dev realm file,
   without a password), sets the password only where there is none, signs both in once, then
   adds the data through the public API as the showcase admin.
3. Sign in to the console as `admin@showcase.test` (tenant admin) or `tech@showcase.test`
   (technician) with that password.

Records carry the date the seed ran: the API never backdates.

### Quick sign-in for QA (DEV ONLY, D-151)

> **Warning: for the local dev stack only.** Never switch this on for a shared, staging or
> production installation. The API refuses to start with it under any profile but `dev`, and the
> Helm chart refuses to render it, but those are guards, not reasons to try.

`/dev/sign-in` on the console (<http://localhost:5173/dev/sign-in>) and the portal shows one
button per Showcase Company persona, so a browser-driving QA run signs in with one click:

| Persona | Signs in as | App |
|---|---|---|
| Administrator | admin@showcase.test (tenant admin) | Console |
| Technician | tech@showcase.test (Service desk, Network and access; not Business applications) | Console |
| Team lead | lead@showcase.test (service desk manager, lead of Service desk) | Console |
| Approver | approver@showcase.test (head of Finance) | Portal |
| Requester | requester@showcase.test (Finance; the approver is their manager) | Portal |
| New starter | newstarter@showcase.test: **sets up two-step sign-in**. The button e-mails Keycloak's own set-up link; open it in Mailpit within 15 minutes | Portal |

1. Set `SHOWCASE_PASSWORD` in `deploy/compose/.env` (see Showcase Company above).
2. `make dev-quick-sign-in`. This puts a random `SHOWCASE_TOTP_KEY` and
   `KEYCLOAK_QUICK_SIGN_IN_CLIENT_SECRET` in `deploy/compose/.env` (only if it has none; never
   shown), switches the quick sign-in on in `backend/.env` with that client secret, and runs
   `make keycloak-dev-sync` (below).
3. `make showcase-seed`: adds the personas and enrols their authenticators. (`make
   dev-quick-sign-in` runs it, and then `make qa-tenants`.)
4. `make qa-tenants` (D-245): the showcase and the bank, when seeded, become **QA tenants** by ID
   (`SUPPORTX_QA_TENANT_IDS` in `backend/.env`, a JSON list) and each one's own quick sign-in
   switch is turned on, audited. `make qa-tenants TENANTS=showcase` names just one.
5. Restart the API (`make backend-dev`) and open `/dev/sign-in`.

**Moving an existing stack past D-245 (a stack-move step):** after pulling main with D-245 part 1,
the stack's quick sign-in is **off for every tenant** (no tenant is on the QA list yet, and every
switch starts off). Run `make qa-tenants` once (it needs the tenants seeded), then restart the API
(`make backend-dev`); `/dev/sign-in` offers the personas again. On the shared stack and the test
VM, the coordinator runs it.

**D-245 (Haider 12-25):** only a tenant on the QA list may have the quick sign-in, and only while
its own switch is on (off by default). An admin switches it on the tenant's **Sign-in and
security** page ("Quick sign-in (QA only)"), shown on the dev stack only; every switch is in the
audit log. Switched off, `/dev/sign-in` shows no persona for that tenant at all: that is how the
live 8 Jan demo hid the bank's, until D-255 (below). A quick sign-in session shows a tag in the
header (**Demo mode** since D-255). Until D-245's second part, the personas' passwords and keys
still sit in `.env` files on dev stacks; they move into the encrypted store next.

**D-255 (Haider 12-27): the 8 Jan demo signs in through the quick sign-in after all.**
`/demo-signin` on the console or portal opens the same page as `/dev/sign-in` (never linked from
the normal sign-in page). A session signed in this way shows **Demo mode** in the header, may sit
idle for 2 hours and lasts 8 hours in all. The bank's personas are its Technician (Kamran
Aslam), Requester (Saima Qureshi, the portal), Approver, Buyer, Storekeeper, Asset manager,
Contract manager and Finance; its **admin is not a persona** and keeps real two-step sign-in,
which a person enrols (the seed removes its own authenticator from the admin). The page answers
only a browser on the same machine, so a demo laptop reaches the VM through an SSH tunnel, never
by the VM's address:

```sh
# The VM's console, portal and Keycloak ports, each to the same port on the laptop:
ssh -N -L 5173:127.0.0.1:5173 -L 5174:127.0.0.1:5174 -L 28080:127.0.0.1:28080 <user>@<vm>
# then open http://bank.localhost:5173/demo-signin (*.localhost is the laptop itself)
```

How it works:
- Each button signs the persona in through Keycloak (the password grant) and then the normal
  session path, so the session, MFA policy, revocation and logout are the real ones.
- The password grant goes to the quick sign-in's **own client**, `supportx-quick-sign-in` (D-200),
  which only the dev realm has. The console and portal clients never allow the password grant,
  here or anywhere; the session refreshes and signs out through the client that signed it in.
- The second step's code comes from the persona's authenticator secret, derived from
  `SHOWCASE_TOTP_KEY`.
- Every quick sign-in is in the audit log ("Signed in with the dev quick sign-in").
- It works only from this machine (loopback, nothing forwarded), and each host offers only its
  own tenant's personas, from a fixed list: `localhost` and `showcase.localhost` the showcase's,
  `bank.localhost` Northwind Islamic Bank's (D-242). A persona is refused on another tenant's host.
- **Northwind Islamic Bank (D-242):** `make dev-quick-sign-in` also puts a random `BANK_PASSWORD`
  and `BANK_TOTP_KEY` in `deploy/compose/.env` (only if empty; never shown) and copies them into
  `backend/.env` as `SUPPORTX_BANK_PASSWORD` and `SUPPORTX_BANK_TOTP_KEY`. Then `make bank-seed`
  adds the bank's seven console personas and enrols them from the bank's own key, and
  <http://bank.localhost:5173/dev/sign-in> shows their buttons after an API restart. Without both
  bank settings the bank host offers nothing (never the showcase's key).
- **Every persona refused with `mfa_not_used`?** The realm has no `amr` references yet: a freshly
  imported or reset dev realm gets them only from `make keycloak-identity` (the sign-in steps'
  `amr` values and the app clients' `amr` mapper). Run it after any realm import or reset. A
  refusal after Keycloak said yes is logged as `quick_sign_in_refused` with the code, the token's
  `amr` and the roles.

**A dev stack made before D-200** has a realm without the quick sign-in's own client (and, from
D-151, the console and portal allowing the password grant): Keycloak imports the realm file only
when the realm does not exist yet. `make keycloak-dev-sync` (run by `make dev-quick-sign-in`)
fixes it in place, with no reset and no data lost. Through the admin API it sets only:
- the `supportx-quick-sign-in` client, added with the realm file's settings, mappers and fixed ID,
  and its secret from `KEYCLOAK_QUICK_SIGN_IN_CLIENT_SECRET`;
- the password grant **off** on the console and portal clients;
- remember-me, and SSO idle and max lifespans of at least 7 days.
It never touches users or data and prints no secret, and reads every change back. It refuses
unless Keycloak is on this machine, the quick sign-in is switched on, and both clients redirect
only to localhost. Running it again changes nothing.

On an existing stack, once: `make dev-init` (adds `KEYCLOAK_QUICK_SIGN_IN_CLIENT_SECRET` to an
older `deploy/compose/.env`), `make dev-quick-sign-in` (copies it into `backend/.env` as
`SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_SECRET` and runs `make keycloak-dev-sync`), then restart the
API. Until then a button says the quick sign-in isn't set up here.

If a button says the password or key doesn't match, run `make showcase-seed` again; a changed key
re-enrols the personas. A persona Keycloak locked after failed attempts unlocks after a few
minutes. To switch it off, set `SUPPORTX_DEV_QUICK_SIGN_IN=false` in `backend/.env`.

### Plans and licence limits (WP-009)

`make db-seed` also gives each dev tenant a subscription (only if it has none; it never changes an
existing plan):

| Tenant | Plan | Technician seats |
|---|---|---|
| Demo Company | Enterprise, no expiry | 250 (edition default) |
| Other Company | Professional, no expiry | **2** (low on purpose) |

Show or change a dev tenant's plan with `make dev-subscription` (runs as the migrator role, writes
the `licensing.entitlement.changed` event in the same transaction; with `make worker-relay` and
`make worker-consumers` running, the API picks the change up within about a second):

```bash
make dev-subscription TENANT=other                                  # show the plan
make dev-subscription TENANT=other ARGS="--technicians 1"           # 1 technician seat
make dev-subscription TENANT=demo  ARGS="--expires 2026-10-19"      # expired: grace period
make dev-subscription TENANT=other ARGS="--expires 2026-09-01"      # past grace: read-only
make dev-subscription TENANT=other ARGS="--status suspended"        # suspended: read-only
make dev-subscription TENANT=other ARGS="--edition essentials"      # fewer features
make dev-subscription TENANT=other ARGS="--expires never --status active --technicians 2"  # reset
```

Other options: `--assets`, `--departments`, `--msp-customers`, `--ai-agent-runs-per-month` (a
number or `unlimited`) and `--grace-days`. `TENANT` is `demo`, `other` or a tenant UUID. The tool
refuses to run in the production profile.

Trying the technician limit by hand (Other Company: other@other.test already holds one seat):

1. `make dev-subscription TENANT=other ARGS="--technicians 1"`.
2. Sign in to the console as multi@demo.test (lands in Demo Company) and switch to Other Company:
   refused with "All technician seats in your organisation’s plan are in use. Ask your
   administrator to free a seat or add more." (`technician_limit_reached`). A direct login that
   is refused lands on the console with the same message.
3. Sign in as other@other.test: still works (existing technicians are never locked out).
4. `make dev-subscription TENANT=other ARGS="--technicians 2"`, switch again: allowed.
5. Lower it back to 1: both technicians keep working; only a third new one would be refused.

`GET /api/v1/entitlements` (signed in) shows edition, features, limits with usage, state and term.
Licence files instead of plans: `SUPPORTX_ENTITLEMENT_PROVIDER=licence_file` and
`SUPPORTX_LICENCE_FILE=/path/licence.json` (an unsigned file is accepted in dev/test only); see
docs/architecture/entitlements.md.

### Roles and permissions (WP-016)

SupportX, not Keycloak, decides what users may do (D-029). At each user's first login after
WP-016 their Keycloak roles are mapped once: admin@demo.test → Tenant administrator,
tech@demo.test / multi@demo.test / other@other.test → Technician, user@demo.test → Requester.
After that, change access in **Admin › Roles** and **Admin › Users** (click a user). With
`make worker-fanout` running, the user's open browser updates by itself within about a second
(menus, pages); without it, on their next request. How it works:
docs/architecture/authorization.md.

### Live updates (WP-011)

Every screen updates by itself when data changes (`make worker-fanout` must run; Centrifugo is
part of `make dev-up`; the Vite dev servers proxy `/connection` to it). Try two browsers side by
side: Admin › Users in one, sign in as another user in the other; My profile in both (presence
avatars, and a notice when the other one saves); `make dev-subscription` while a page is open
(the banner appears without a reload). How it works and how to make a new screen live:
docs/architecture/realtime.md.

### Local AI model (WP-037)

The AI features talk to a model server through the AI gateway. By default the API uses the
**recorded fake** (no model at all), and CI always does. To try them against a real model on
this Mac, run the model **natively with Metal**. **Never run a model in Docker on a developer
Mac**: a large model in a container starves everything else (product owner, 2026-11-04).

**Install** (once): `brew install llama.cpp`. This gives you `llama-server`.

**Start the development model**: `make ai-dev-model`. This starts two servers:

| Server | Model | Size | Address |
|---|---|---|---|
| Chat | Qwen3-4B, Q4_K_M | ~2.5 GB | `127.0.0.1:8081` |
| Embeddings | bge-m3, Q8_0 | ~0.6 GB | `127.0.0.1:8082` |

The first start downloads both models from Hugging Face into llama.cpp's cache: the official
Qwen GGUF files, and bge-m3 as converted by gpustack. Later starts take seconds. The command
also points `backend/.env` at the servers. Only its `SUPPORTX_AI_*` lines change, and the
first run copies the file to `backend/.env.before-ai`. Restart the API afterwards.

**Check it**: `make ai-model-status` shows what runs, free memory and the AI settings. Then, in
the console, Admin › AI names the model, and a reply draft or summary comes from it.

**For a demo**: `make ai-demo-model` switches the chat server to Qwen3-14B (Q4_K_M, about 9 GB).
- Pause the lanes and close large apps first. It warns when lane work is running, and refuses
  (keeping the 4B model) when less than 12 GB is free.
- Switch back with `make ai-dev-model`.

**Stop**: `make ai-model-stop` stops both servers and puts the API back on the recorded fake.

**Memory, on a 24 GB Mac**:
- The 4B model plus embeddings use about 4 GB with their context, fine beside daily work.
- The 14B model uses about 11 GB, for demos only.
- Logs are in `~/.cache/supportx/ai/`.

Choosing and swapping models, and what is approved: docs/guides/ai-models.md.

### Events: watching them flow (WP-007)

Four terminals (the API, the relay, the consumers, a live view):

```bash
make backend-dev        # 1: the API (writes events to the outbox)
make worker-relay       # 2: outbox -> NATS JetStream
make worker-consumers   # 3: runs module consumers; in dev it logs every event it receives
make events-tail        # 4: prints every event as it arrives (Ctrl+C to stop)
```

Sign in and out of the console (<http://localhost:5173>) and you see
`identity_access.user.logged_in` / `identity_access.user.logged_out` appear within a second in
terminals 3 and 4. Other commands: `make events-tail since=10m`, `make events-tail
type=identity_access.>`, `make events-stats`, `make dlq-list`, `make dlq-replay seq=<n>`. Full
guide: [docs/architecture/events.md](architecture/events.md).

The dev tenants always have the same IDs; they match the Keycloak organizations' `tenant_id`
attribute:

| Tenant | Slug | ID |
|---|---|---|
| Demo Company | `demo` | `01900000-0000-7000-8000-00000000de30` |
| Other Company | `other` | `01900000-0000-7000-8000-00000000a7e2` |

### Signing in (WP-006)

```bash
make dev-up backend-env db-migrate db-seed   # once
make backend-dev                              # API on 127.0.0.1:8000
cd frontend && pnpm --filter @supportx/console dev   # console on http://localhost:5173
cd frontend && pnpm --filter @supportx/portal dev    # portal on http://localhost:5174
```

Open the console or portal: you are sent to Keycloak (realm `supportx`). Enter the email, then the
password (two steps). These **test users** are imported with the realm (dev only):

| Email | Password | Organization | Role | Locale |
|---|---|---|---|---|
| `admin@demo.test` | `Admin-Demo-2026!` | Demo Company | tenant admin + technician | en |
| `tech@demo.test` | `Tech-Demo-2026!` | Demo Company | technician | en |
| `user@demo.test` | `User-Demo-2026!` | Demo Company | requester | **ar** (UI opens right-to-left) |
| `other@other.test` | `Other-Corp-2026!` | Other Company | technician | en |
| `multi@demo.test` | `Multi-Org-2026!` | Demo Company **and** Other Company | technician | en |
| `nobody@nowhere.test` | `No-Org-User-2026!` | none (shows the "no organisation" message) | requester | en |

Keycloak admin console: <http://localhost:28080> (`admin` / `KEYCLOAK_ADMIN_PASSWORD`). Five wrong
passwords lock a user for a while (brute-force protection is on even in dev). The realm is imported
only when it does not exist yet: after changing `deploy/helm/supportx/files/keycloak/dev/supportx-realm.json`,
delete the `supportx` realm in the admin console (or `make dev-reset`) and restart Keycloak. Both
wipe the realm's users. For the quick sign-in's settings alone, `make keycloak-dev-sync` is enough
and keeps everything.

The API's tenant comes from the login session. For scripts and quick `curl` tests you can still let
the API trust an `X-Tenant-ID` header, but only by opting in: add `SUPPORTX_DEV_TENANT_HEADER=true`
to `backend/.env` (dev profile only; production always ignores the header). How it all works:
`docs/architecture/authentication.md` and `docs/architecture/tenancy.md`.

`make db-downgrade` rolls back one migration and asks you to type `yes` first, because it can drop
tables and their data. Backend tests never touch the `supportx` database: they create throwaway
`supportx_test_*` databases and drop them afterwards.

### Incoming e-mail on dev (QA6-NTF-01)

Mailpit only catches **outgoing** mail, so the dev stack has no mailbox to fetch from. To test
"an e-mail creates an incident" or "a reply by e-mail lands on its record", feed a message into
the real inbound pipeline (the same claim, routing, create or reply, and held queue as fetched
mail):

```sh
make mail-inbound-test ARGS="--create"            # first time: a dev mailbox, then one mail
make mail-inbound-test ARGS="--from rana@demo.test --subject 'Printer jam' --body 'It jams.'"
make mail-inbound-test ARGS="--in-reply-to '<message-id@...>'"   # a reply on its record
make mail-inbound-test ARGS="--eml ~/Downloads/message.eml"      # a real message as it is
```

`--create` adds `dev-inbound@<tenant>.test` with an unreachable IMAP host, so its scheduled fetch
shows that it can't connect: expected. Sending the same `.eml` twice is skipped the second time
(one Message-ID, once), as for fetched mail.

## 5. Resetting safely

`make dev-down` never deletes data. To wipe **all** local dev data and start fresh:

```bash
make dev-reset
```

It lists the exact volumes it will delete (only `supportx_dev_*` volumes owned by this stack) and
does nothing unless you type `yes`. Your `.env` file is kept. Then run `make dev-up` again.

When you need a reset:

- You changed a password in `.env`. Passwords are written into the databases on first start only,
  so services fail to log in until the volumes are recreated.
- You changed `deploy/compose/postgres/initdb/` (the script runs only on an empty database).
- A volume is corrupted or you simply want a clean slate.

To create a brand-new `.env` too, delete `deploy/compose/.env` **after** `make dev-reset`, then run
`make dev-init`.

## 6. Troubleshooting

**"port is already allocated" / "address already in use"**
Another program or container is using that port. Find it with `lsof -nP -iTCP:<port> -sTCP:LISTEN`
(or `docker ps`), then either stop it or change the port in `deploy/compose/.env` (for example
`POSTGRES_PORT=25433`) and run `make dev-up` again. Only the host side of the port changes; the
services still talk to each other on their normal ports.

**A service keeps restarting, or exits with code 137 (out of memory)**
Docker has run out of memory. Check `docker stats`. Give Docker Desktop more memory (Settings →
Resources, 8 GB or more), stop other projects' containers, or use `make dev-up` (core) instead of
`make dev-up-full`. OpenSearch, ClamAV, Keycloak and ClickHouse are the heaviest services and each
has a memory limit in `docker-compose.yml`.

**`make dev-up` says "container ... is unhealthy" or times out**
Run `make dev-logs s=<service>` to see why. Keycloak and OpenSearch can take a minute on a cold
start. ClamAV's first start downloads signatures (~300 MB) and can take several minutes;
`make dev-up-full` waits up to 15 minutes.

**PDF report exports fail with "PDF export is not available on this server"**
PDFs are made by WeasyPrint, which is only in the worker image (D-100 D8), so `make
worker-consumers` cannot make them. Install Pango once (`brew install pango`), stop the consumers
and run `make worker-consumers-pdf` instead: the same worker, with the `pdf` dependency group and
the library path WeasyPrint needs. CSV and XLSX work with either. `make backend-test-pdf` runs
the PDF tests the same way.

**Apple Silicon: "no matching manifest for linux/arm64"**
All images in `docker-compose.yml` support arm64. If you add or upgrade one, check first:
`docker buildx imagetools inspect <image>:<tag>` must list `linux/arm64`. Don't use
`platform: linux/amd64` emulation for databases: it is slow and unreliable. Note that ClamAV's
default `latest` tag is amd64-only; we use the multi-arch `-debian` tag.

**Login fails for `supportx_app`, Keycloak or Temporal after editing `.env`**
See section 5: the old password is still stored in the volume. Run `make dev-reset`.

**The sign-in page is Keycloak's own, not the SupportX one**
The realm still uses the `supportx` theme (`make keycloak-theme` says so), but the container no
longer sees the theme folder: on macOS a bind mount goes empty when its host folder is deleted and
created again (a branch switch can do that). `docker compose -f deploy/compose/docker-compose.yml
restart keycloak` mounts it again; no data is touched. `docker exec supportx-dev-keycloak-1 ls
/opt/keycloak/themes/supportx` must list `login`.

**OpenSearch fails with "max virtual memory areas vm.max_map_count is too low" (Linux only)**
Run `sudo sysctl -w vm.max_map_count=262144`. Docker Desktop on Mac and Windows already sets this.

## 7. A second stack beside the shared one

The shared dev stack's data volumes are named `supportx_dev_*`. A second stack from this compose
file (a throwaway e2e stack, another lane's) must never mount them: two PostgreSQL servers on one
data directory corrupt it (2026-11-20). So:

- start compose through `deploy/compose/scripts/compose.sh` (every `make dev-*` target does). It
  refuses a project name other than `supportx-dev` unless `SUPPORTX_VOLUME_PREFIX` names volumes
  of its own, and refuses the shared project with a foreign prefix:

  ```
  SUPPORTX_VOLUME_PREFIX=throwaway_e2e deploy/compose/scripts/compose.sh -p throwaway-e2e up -d
  ```

  Its ports must differ too (a second `.env`, `--env-file`).
- Local database tests never use the shared stack unless asked: point `SUPPORTX_TEST_ADMIN_URL`
  and the role passwords (`SUPPORTX_TEST_APP_PASSWORD`, `..._MIGRATOR_PASSWORD`,
  `..._RELAY_PASSWORD`) at a standalone throwaway PostgreSQL (a plain `docker run` of the stack's
  image on its own port, no named volume), or set `SUPPORTX_TEST_ALLOW_DEV_STACK=1` to use the
  shared one on purpose. The same opt-in covers the Valkey, NATS and MinIO fallbacks.

## 8. Notes

- Image versions are pinned. Upgrade them deliberately: change the tag, run `make dev-up-full` and
  `make dev-check`.
- MinIO no longer publishes community images. The stack uses `pgsty/minio`, a maintained community
  build of the same open-source code, for dev only. The production object-store choice is tracked
  in ADR-012.
- Temporal's `auto-setup` image stopped at 1.29.7 (newer server versions ship without it). It is
  fine for dev; how Temporal is deployed in real environments is decided in WP-014.

## Continuous integration on docs-only changes

Every pull request gets all required checks, also when it changes only `docs/` or Markdown: the
heavy jobs (the dev stack with end-to-end tests, the cluster images) start with a "changes" step
(`.github/actions/changes`) and finish at once with "skipped: docs-only change". A new push to a
pull request cancels that pull request's older runs; runs on `main` and nightly runs are never
cancelled.

## Backend tests on pull requests: only what the change reaches

The merge queue, the nightly run, manual runs and pull requests labelled `full-ci` always run
the whole backend suite on all 8 shards and check the combined 90% coverage. A pull request run
(once it is out of draft) runs only the test files its changes can affect, on as few shards as
those files need (about ten minutes of tests a shard). The `backend paths` job decides, with
`backend/tooling/test_select.py`:

- No backend test at all: changes only to `frontend/`, `docs/`, `mobile/`, Markdown,
  `deploy/helm/`, `deploy/k3s/`, `deploy/k3d/` or workflows other than `ci.yml` (the label and
  CI guard tests still run in `backend checks`).
- Everything: any change to `backend/app/core/`, `backend/app/shared/`, `backend/app/main.py`,
  `backend/workers/`, `backend/migrations/`, `backend/tooling/`, any `conftest.py`,
  `backend/tests/db/shared_world.py`, the backend's project files (`pyproject.toml`, `uv.lock`,
  `alembic.ini`), any backend file that is not a `.py` file in `app/modules/` or `tests/`,
  `deploy/compose/`, `ci.yml`, `.github/actions/`, the `Makefile` or `.pre-commit-config.yaml`.
- Otherwise the test files whose imports (grimp's import graph, without the app factory
  `app.main`) reach a changed module package `app.modules.<m>` or a changed test file or test
  helper, plus the quick `tests/test_*.py`.

Tests that reach a module only through HTTP on `create_app` are not selected for it; the queue's
full run catches those. On a selecting run, coverage is checked per changed app file instead:
at most 1 point below the newest nightly's (`backend-coverage-baseline`), 90% for a new file
(`backend/tooling/coverage_compare.py`). `make ci-metrics DAYS=7` prints, read-only, the daily
queue runs, merged pull requests, merge-group size and the PR shard minutes.
`backend/tests/test_ci_triggers.py` guards that only an unlabelled pull request run selects.

## Heavy optional jobs on pull requests: by what changed (the CI-load fix)

GitHub Free runs about 20 jobs at once for the whole organisation, so a pull request starts only
the heavy jobs its changes need. A small `decide` job (Cluster, Stack smoke) or `backend paths`
(CI) reads the pull request's files once and asks `backend/tooling/ci_required.py`; the lists
live only there, and the tests read the same lists.

| Job | On a ready pull request, runs when it changed |
|---|---|
| Cluster `images`, `k3d install and smoke test`; CI `pdf (worker image)` | the deployment or its images: `deploy/`, Dockerfiles, `Makefile`, `licence-core/`, the backend's and frontend's dependency files, the API and worker entrypoints |
| Cluster `k3d HA smoke`; CI `valkey failover` | the deployment, or the backend's Valkey and session code (`core/valkey.py`, the session store and key ring, `tests/ha/`) |
| Stack smoke `core profile, integration and e2e` | sign-in, sessions or tenancy, front to back: `identity_access/`, the BFF, `core/recent_auth.py`, `core/tenancy.py`, the Keycloak realm and tooling, the console's, portal's and mobile app's sign-in and session code, the sign-in journeys; and (D-206) the console's and portal's sources, the `ui`, `api-client`, `realtime`, `forms`, `flow` and `charts` packages' sources and the e2e journeys (`frontend/e2e/`), not unit tests alone. Not a required check. |

When the decide step fails or cannot read the files, these jobs run (never a skip). Drafts never
run them. Nightly and manual runs always run them, and the merge queue is the full gate: every
required check and all 8 backend shards, whatever a pull request ran before.

**Docs checks.** A change of documentation only (`docs/`, Markdown) skips the shards' tests, on a
pull request and in a docs-only queue group alike. The tests that validate committed docs
(session-log and decision entries, the event schemas, the route-permission map, the accepted
OpenAPI breaks, the brand files, `docs/api/keys.md`, this page) therefore run in `backend paths`,
which every run has and the required `backend` check needs: on a pull request the ones its docs
changes reach, in the queue, nightly and manual runs all of them (about 20 seconds). The list is
`DOCS_TESTS` in `backend/tooling/ci_required.py`; a new top-level test that reads `docs/` must be
added there (a test fails otherwise). #707's malformed session-log entry is why.

**The `full-ci` label** runs everything on a pull request (all 8 shards and these jobs, except the
HA jobs, which follow paths only). It is mandatory for a pull request that holds the migration
turn (a dropped queue group costs the turn) and for changes to the CI gate or the workflows;
otherwise add it when a reviewer asks, or when a change spans many modules.

## Merging

`main` takes changes only through GitHub's merge queue (the `main` ruleset: pull request required,
the 8 required checks below, merge queue with the merge method "merge", no force push, no
deletion, nobody can bypass it).

Required checks: `backend`, `frontend`, `pre-commit`, `chart`, `core profile, integration and e2e`,
`dependency audit (pip-audit, pnpm audit)`, `filesystem scan (Trivy)`, `secret scan (gitleaks)`.
Their workflows (`ci.yml`, `security.yml`, `stack-smoke.yml`) trigger on `merge_group` as well as
`pull_request`; a required check without that trigger would stall the queue
(`backend/tests/test_ci_triggers.py` guards it). Docs-only groups take the fast path.

`static analysis (Semgrep)` (`security.yml`, audit row 27) is not required yet: it runs the
repo's own rules in `.semgrep.yml` (never the online registry) on ready pull requests, queue
groups and nightly. Run it locally with `make semgrep` from the main checkout (inside a git
worktree the container cannot read the shared `.git`). A safe finding gets
`nosemgrep: <rule id> - <reason>` on the line before it.

How to merge a pull request:

1. Merge the latest `main` into the branch if it conflicts or needs a renumber (migrations,
   decision numbers); being merely behind `main` is fine, the queue tests on top of it.
2. `gh pr merge <number> --auto`. Auto-merge waits for the pull request's own required checks,
   then adds it to the queue. The queue picks the merge method; don't pass `--squash` or
   `--rebase`.
3. The queue builds the pull request on top of `main` and the entries ahead of it (up to 2 groups
   at once, up to 3 merged together, after waiting up to 5 minutes for company), runs the same
   required checks on a `gh-readonly-queue/main/...` branch and merges it as a merge commit when
   they pass. A check that has not reported after 60 minutes fails the entry.
4. A failing entry leaves the queue (auto-merge is turned off) and the entries behind it are tested
   again without it. Fix the branch and run step 2 again. Two pull requests that each pass alone
   but break together (two migrations with the same number, for example) fail in the queue, not
   on `main`.

Useful commands: `gh pr view <number> --json autoMergeRequest,mergeStateStatus` (waiting for
checks), the queue page at https://github.com/Extravis-islamabad/supportx-v2/queue/main (position
and the group's runs), `gh pr merge <number> --disable-auto` (take a pull request out again).
Never `--admin` and never force-push: the ruleset refuses both, and asking for a bypass is a
product owner decision.

## Security code owners (D-168)

`.github/CODEOWNERS` names `@supportx-reviewer`, the security reviewer's account, for the code
that decides who gets in and what they may see: sign-in, sessions and tokens (the BFF, the session
cipher and store, OIDC, API keys, MFA, SSO, password reset), the policy layer, roles and the
identity permission catalogue, the generated route-permission map (below), tenant isolation (`app/core/tenancy.py`, `app/shared/db/rls.py`,
`migrations/helpers.py`, the RLS guard), the request edge (settings, middleware, trusted proxies,
rate limits), the shared crypto, egress and files packages, the audit and licensing modules, the
deployment secrets script, network policies and Keycloak files, and the security scans with
`CODEOWNERS` itself. Nothing else is owned: D-168 dropped D-007's catch-all `* @devhat-pm`, since
every lane pushes as that account and it can't approve its own PRs. A mistake in
these files can leak one tenant's data to another or let someone in, so a second pair of eyes is
required there, and only there, to keep reviews fast elsewhere.

The file takes effect once Haider has created the reviewer account and turned on "Require review
from code owners" in the `main` ruleset; until then it only requests reviews. Nobody but Haider
handles that account or its sign-in.

Module `api/` folders and permission catalogues are not owned (Haider, 2026-11-13), as nearly every
feature PR touches them. Instead `docs/security/route-permissions.md` is: every `/api/v1` route
with the access it declares (`require_permission` keys, `signed_in` or `public`) and the scopes
each permission takes, then every built-in role's permissions and scopes. It is generated from
code, never edited by hand: after adding a route, changing a route's permission, adding a
permission or changing a role default, run `make route-permissions` and commit the result.
`backend/tests/test_route_permission_map.py` fails on a stale file, so such a PR changes an owned
file and gets the security review; a feature PR that leaves access alone doesn't.

Migrations are not code-owned as a whole, since nearly every work package adds one. Instead (option
(b)), SQL that decides table access (`CREATE`/`ALTER`/`DROP POLICY`, `GRANT`, `REVOKE`,
`ALTER DEFAULT PRIVILEGES`) appears only in the owned helpers: `migrations/helpers.py`
(`enable_tenant_rls`, `grant_app`, `grant_report`, ...), which runs the statements
`app/shared/db/rls.py` builds. `backend/tests/test_migration_policy_sql.py` fails on any such SQL
in `migrations/versions/` outside the merged migrations that already had it (a fixed list, as
merged migrations are never edited). Need something the helpers can't do? Add a helper; that
change gets the security review.

## Tool versions

Every tool has an exact version, so an upstream release never changes a build: Node in `.nvmrc`,
Python in `backend/.python-version`, pnpm in `package.json` and `frontend/package.json`
(`packageManager`, which Corepack reads from anywhere in the repo), uv in the backend setup action
and image, actions and pre-commit hooks by commit SHA, container images by exact tag.
`backend/tests/test_tool_pins.py` fails when one floats or two places disagree. Upgrades come as
deliberate PRs (Dependabot proposes them weekly).

## Repository

The repository lives at https://github.com/Extravis-islamabad/supportx-v2 (moved from
`devhat-pm` on 2026-10-29; GitHub redirects the old address). Point an existing clone at it once:
`git remote set-url origin https://github.com/Extravis-islamabad/supportx-v2.git`. Container
images, when pushed to a registry, are named `ghcr.io/extravis-islamabad/supportx-<backend|worker|web>`
(GHCR names are lowercase).
