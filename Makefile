# SupportX v2 task runner. `make check` must be green before any task is reported done (CLAUDE.md).
.DEFAULT_GOAL := help
.PHONY: notices installer-test bundle-budget ai-bundle ai-dev-model ai-demo-model ai-model-stop ai-model-status ai-eval help decisions progress-log api-errors route-permissions setup lint typecheck test format check build precommit audit audit-backend audit-frontend not-shipped-check licence-check semgrep labels-json backend-test-timings backend-shard-weights ci-metrics \
	backend-dev backend-env generated generated-backend generated-frontend openapi openapi-check openapi-diff \
	db-bootstrap db-migrate db-downgrade db-revision db-current db-seed showcase-seed bank-seed dev-quick-sign-in qa-tenants catalog-starter db-guard custom-field-indexes dev-subscription mail-inbound-test e2e e2e-smoke e2e-signin \
	worker-relay worker-consumers worker-consumers-pdf worker-fanout worker-indexes worker-sla worker-workflows events-tail events-stats dlq-list dlq-replay events-schemas events-check \
	dev-init dev-up dev-up-full dev-up-scan dev-down dev-ps dev-logs dev-check dev-reset \
	backend-lint backend-typecheck backend-test frontend-lint frontend-typecheck frontend-test frontend-test-console frontend-test-others \
	frontend-install-check keys-check labels-sort mobile-install-check mobile-lint mobile-typecheck mobile-test keycloak-realm keycloak-theme keycloak-identity keycloak-dev-sync keycloak-trust-apply sign-in-addresses brand-assets chart-deps chart-lint images cluster-up cluster-secrets \
	deploy-dev cluster-test cluster-tls-check encryption-check cluster-e2e cluster-down

BACKEND := cd backend &&
FRONTEND := cd frontend &&
# The mobile app is its own pnpm project (React 19, D-157; docs/architecture/mobile.md).
MOBILE := cd mobile &&
# Expo telemetry stays off (Haider, 2026-11-06; ADR-044 item 7): nothing goes to Expo's servers.
# Exported by make itself, so it reaches every recipe in any shell (cmd.exe on Windows has no
# `export`).
export EXPO_NO_TELEMETRY := 1
PIP_AUDIT_VERSION := 2.10.1
# Semgrep (audit row 27): the official image, pinned by version and digest; CI runs `make semgrep`.
SEMGREP_IMAGE := semgrep/semgrep:1.182.1@sha256:451b3d875c00dac7ed5db5293e584a07de11449a409c10b3c2d2652f429630b6
OPENAPI_FILE := ../frontend/packages/api-client/openapi.json
# Generated, never committed (D-127): regenerated, never hand-merged.
LABELS_JSON := backend/app/shared/labels/resources.json
EVENT_SCHEMAS := ../docs/architecture/event-schemas.json
EVENTS_CLI := $(BACKEND) uv run python -m workers.events_cli
# Local dev stack (WP-002, docs/dev-setup.md). `--profile full` on down/ps/logs so they cover every
# service whichever profile started it; it never starts anything by itself.
DEV_DIR := deploy/compose
# Through the guard: a second project never mounts the shared stack's volumes (scripts/compose.sh).
COMPOSE := $(DEV_DIR)/scripts/compose.sh
DEV_ENV := $(DEV_DIR)/.env
# The dev sign-in address job's key pair (D-190; deploy/scripts/sign-in-key.sh), never committed.
SIGN_IN_KEY_DIR := $(CURDIR)/$(DEV_DIR)/.sign-in-key

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-20s %s\n", $$1, $$2}'

setup: ## Install backend (uv, Python 3.12), frontend and mobile (pnpm) deps, install git hooks
	$(BACKEND) uv sync
	$(FRONTEND) pnpm install --frozen-lockfile
	$(MOBILE) pnpm install --frozen-lockfile
	uv run --project backend pre-commit install
	$(MAKE) generated

lint: backend-lint frontend-lint mobile-lint ## Lint everything (ruff, import-linter, OpenAPI + event schema drift, ESLint, Prettier)

typecheck: backend-typecheck frontend-typecheck mobile-typecheck ## Type-check everything (mypy strict, tsc strict)

test: backend-test frontend-test mobile-test ## Run all tests (pytest, Vitest, Jest for mobile)

check: frontend-install-check mobile-install-check lint typecheck test ## Lockfile install as CI does, then lint + typecheck + test

format: ## Auto-format and auto-fix everything
	$(BACKEND) uv run ruff format . && uv run ruff check --fix .
	$(FRONTEND) pnpm format
	$(MOBILE) pnpm format

backend-env: ## Create backend/.env pointing the API at the local dev stack (never overwrites)
	@bash $(DEV_DIR)/scripts/backend-env.sh

backend-dev: ## Run the API with auto-reload on http://127.0.0.1:8000 (needs backend/.env for /ready)
	@test -f backend/.env || bash $(DEV_DIR)/scripts/backend-env.sh || true
	$(BACKEND) uv run uvicorn app.main:create_app --factory --reload --host 127.0.0.1 --port 8000 \
		--no-access-log --no-server-header

# --- Database (WP-005). Alembic runs as supportx_migrator straight to PostgreSQL, using
# SUPPORTX_MIGRATION_DATABASE_URL (backend/.env from `make backend-env`, or the environment).

db-bootstrap: ## Create missing database roles/grants (idempotent; never changes data or passwords)
	$(BACKEND) uv run python -m tooling.db_bootstrap --database supportx

db-migrate: db-bootstrap ## Apply all migrations (upgrade to head)
	$(BACKEND) uv run alembic upgrade head

db-downgrade: ## Roll back ONE migration (asks you to type "yes"; may drop tables and data)
	@cd backend && uv run alembic current
	@printf 'This rolls back the latest migration and can DROP tables and their data.\nType "yes" to continue: '; \
	read answer; if [ "$$answer" != "yes" ]; then echo "Cancelled. Nothing was changed."; exit 1; fi
	$(BACKEND) uv run alembic downgrade -1

db-revision: ## New autogenerated migration: make db-revision m="add work items"
	@test -n "$(m)" || { echo 'usage: make db-revision m="short description"'; exit 2; }
	$(BACKEND) uv run alembic revision --autogenerate -m "$(m)"

db-current: ## Show the database's current migration
	$(BACKEND) uv run alembic current

db-seed: ## Create the dev tenants and their plans if missing (idempotent, never deletes or updates)
	$(BACKEND) uv run python -m tooling.seed_dev
	@$(MAKE) --no-print-directory sign-in-addresses-if-ready

catalog-starter: ## Add the starter catalog (D-138) to an existing tenant with an empty catalog: TENANT=<slug>
	$(BACKEND) uv run python -m tooling.catalog_starter $(TENANT)

showcase-seed: $(DEV_ENV) ## Fill Showcase Company (slug showcase) for demos; idempotent, never touches demo or other (D-124)
	@env_value() { grep "^$$1=" $(CURDIR)/$(DEV_ENV) | cut -d= -f2-; }; \
	cd backend && SUPPORTX_KEYCLOAK_URL="http://localhost:$$(env_value KEYCLOAK_PORT || echo 28080)" \
	SUPPORTX_KEYCLOAK_ADMIN_USER="$$(env_value KEYCLOAK_ADMIN_USER)" \
	SUPPORTX_KEYCLOAK_ADMIN_PASSWORD="$$(env_value KEYCLOAK_ADMIN_PASSWORD)" \
	SUPPORTX_SHOWCASE_PASSWORD="$$(env_value SHOWCASE_PASSWORD)" \
	SUPPORTX_SHOWCASE_TOTP_KEY="$$(env_value SHOWCASE_TOTP_KEY)" \
	uv run python -m tooling.showcase_seed showcase
	@$(MAKE) --no-print-directory sign-in-addresses-if-ready

bank-seed: $(DEV_ENV) ## Fill Northwind Islamic Bank (slug bank) for the 8 Jan demo; idempotent (D-242)
	@env_value() { grep "^$$1=" $(CURDIR)/$(DEV_ENV) | cut -d= -f2-; }; \
	cd backend && SUPPORTX_KEYCLOAK_URL="http://localhost:$$(env_value KEYCLOAK_PORT || echo 28080)" \
	SUPPORTX_KEYCLOAK_ADMIN_USER="$$(env_value KEYCLOAK_ADMIN_USER)" \
	SUPPORTX_KEYCLOAK_ADMIN_PASSWORD="$$(env_value KEYCLOAK_ADMIN_PASSWORD)" \
	SUPPORTX_BANK_PASSWORD="$$(env_value BANK_PASSWORD)" \
	SUPPORTX_BANK_TOTP_KEY="$$(env_value BANK_TOTP_KEY)" \
	uv run python -m tooling.showcase_seed bank
	@$(MAKE) --no-print-directory sign-in-addresses-if-ready

dev-quick-sign-in: $(DEV_ENV) ## DEV ONLY: one-click sign-in per showcase persona at /dev/sign-in (D-151; never production)
	@bash $(DEV_DIR)/scripts/dev-quick-sign-in.sh
	@$(MAKE) --no-print-directory keycloak-dev-sync

keycloak-dev-sync: $(DEV_ENV) ## DEV ONLY: give an existing local dev realm the quick sign-in's own client (D-200), keeping its data (idempotent)
	@env_value() { grep "^$$1=" $(CURDIR)/$(DEV_ENV) | cut -d= -f2-; }; \
	cd backend && SUPPORTX_KEYCLOAK_URL="http://localhost:$$(env_value KEYCLOAK_PORT || echo 28080)" \
	SUPPORTX_KEYCLOAK_ADMIN_USER="$$(env_value KEYCLOAK_ADMIN_USER)" \
	SUPPORTX_KEYCLOAK_ADMIN_PASSWORD="$$(env_value KEYCLOAK_ADMIN_PASSWORD)" \
	SUPPORTX_DEV_QUICK_SIGN_IN="$$(env_value DEV_QUICK_SIGN_IN)" \
	SUPPORTX_DEV_QUICK_SIGN_IN_CLIENT_SECRET="$$(env_value KEYCLOAK_QUICK_SIGN_IN_CLIENT_SECRET)" \
	uv run python -m tooling.keycloak_dev_sync
	@$(MAKE) --no-print-directory showcase-seed
	@$(MAKE) --no-print-directory qa-tenants
	@echo "Restart the API (make backend-dev), then open http://localhost:5173/dev/sign-in"

qa-tenants: ## DEV ONLY: the demo tenants become QA tenants (by ID) with their quick sign-in on, audited (D-245)
	@ids="$$(cd backend && uv run python -m tooling.qa_tenants $(TENANTS))" && \
	test -n "$$ids" && \
	if grep -q '^SUPPORTX_QA_TENANT_IDS=' backend/.env; then \
	  sed -i.bak "s|^SUPPORTX_QA_TENANT_IDS=.*|SUPPORTX_QA_TENANT_IDS=$$ids|" backend/.env && rm -f backend/.env.bak; \
	else echo "SUPPORTX_QA_TENANT_IDS=$$ids" >> backend/.env; fi && \
	echo "qa-tenants: SUPPORTX_QA_TENANT_IDS set in backend/.env"

custom-field-indexes: ## One index pass now, as the index worker does (CONCURRENTLY; D-088)
	$(BACKEND) uv run python -m tooling.custom_field_indexes

db-guard: ## Check every table's tenant isolation (RLS) in the dev database
	$(BACKEND) uv run python -m tooling.rls_guard

dev-subscription: ## Show or change a dev tenant's plan: TENANT=demo|other|<uuid> ARGS="--technicians 1"
	$(BACKEND) uv run python -m tooling.dev_subscription --tenant $(or $(TENANT),demo) $(ARGS)

mail-inbound-test: ## Feed one e-mail into a dev tenant's inbound pipeline (QA6-NTF-01): TENANT=demo ARGS="--create"
	$(BACKEND) uv run python -m tooling.mail_inbound --tenant $(or $(TENANT),demo) $(ARGS)

# --- Event bus (WP-007, docs/architecture/events.md). Workers read backend/.env (make backend-env).

worker-relay: ## Run the outbox relay (outbox table -> NATS JetStream) until Ctrl+C
	$(BACKEND) uv run python -m workers.outbox_relay

worker-consumers: ## Run every module consumer (dev profile: logs every event) until Ctrl+C
	$(BACKEND) uv run python -m workers.consumers

# WeasyPrint loads Pango and glib by name; Homebrew keeps glib outside /opt/homebrew/lib. The
# venv's python is called directly: macOS drops DYLD_* variables through `uv run` (SIP).
PDF_LIBS := /opt/homebrew/lib:/opt/homebrew/opt/glib/lib

worker-consumers-pdf: ## The consumers with PDF report exports (D-100 D8; macOS: brew install pango)
	cd backend && uv sync --group pdf && DYLD_FALLBACK_LIBRARY_PATH=$(PDF_LIBS) .venv/bin/python -m workers.consumers

worker-indexes: ## Run the custom field index worker (builds requested indexes, D-088) until Ctrl+C
	$(BACKEND) uv run python -m workers.custom_field_indexes

worker-sla: ## Run the SLA clocks' Temporal worker (needs SUPPORTX_TEMPORAL_ADDRESS, make dev-up-full) until Ctrl+C
	$(BACKEND) uv run python -m workers.sla_timers

worker-workflows: ## The visual workflows' Temporal waker (WP-048b; needs the full profile's Temporal)
	$(BACKEND) uv run python -m workers.workflow_timers

worker-fanout: ## Run the realtime fan-out (events -> Centrifugo -> live screens) until Ctrl+C
	$(BACKEND) uv run python -m workers.realtime_fanout

events-tail: ## Watch events live: make events-tail [tenant=<id>] [type=identity_access.>] [since=10m|all]
	$(EVENTS_CLI) tail $(if $(tenant),--tenant $(tenant)) $(if $(type),--type '$(type)') \
		$(if $(since),--since $(since))

events-stats: ## Stream sizes, dead-letter count and worker heartbeats
	$(EVENTS_CLI) stats

dlq-list: ## List dead letters: make dlq-list [consumer=<name>]
	$(EVENTS_CLI) dlq-list $(if $(consumer),--consumer $(consumer))

dlq-replay: ## Replay dead letters to their consumer: make dlq-replay seq=<n> | all=1 [consumer=<name>]
	$(EVENTS_CLI) dlq-replay $(if $(seq),--seq $(seq)) $(if $(all),--all) \
		$(if $(consumer),--consumer $(consumer))

backend-test-pdf: ## PDF export tests (D-100 D8): needs `uv sync --group pdf` and Pango (macOS: brew install pango)
	cd backend && uv sync --group pdf && DYLD_FALLBACK_LIBRARY_PATH=$(PDF_LIBS) SUPPORTX_REQUIRE_PDF_TESTS=1 .venv/bin/pytest -m pdf --no-cov -q

generated: generated-backend generated-frontend ## Write every generated file (not committed, D-127): backend labels, OpenAPI, API types

generated-backend: ## The label dictionary the backend reads (D-100 D7, ADR-034); needs Node only
	node frontend/packages/labels/scripts/export-json.js $(LABELS_JSON)

generated-frontend: ## The OpenAPI 3.1 contract and the TypeScript API types (D-022); needs the backend venv and pnpm
	$(BACKEND) uv run python -m tooling.export_openapi $(OPENAPI_FILE)
	$(FRONTEND) pnpm --filter @supportx/api-client generate

labels-json: generated-backend ## Export the label dictionary for the backend, and the RTL ranges for the console
	$(BACKEND) uv run python -m tooling.rtl_ranges ../frontend/packages/labels/src/rtl-ranges.json

events-schemas: ## Export every event schema to docs/architecture/event-schemas.json
	$(BACKEND) uv run python -m tooling.event_schemas write $(EVENT_SCHEMAS)

events-check: ## Fail on an outdated schema export or a breaking event change (base=<file> in CI)
	$(BACKEND) uv run python -m tooling.event_schemas check $(EVENT_SCHEMAS) $(if $(base),--base $(base))

decisions: ## Render every docs/decisions/D-NNN.md into one table at docs/_build/DECISIONS.md (D-123)
	$(BACKEND) uv run python -m tooling.docs_entries decisions

progress-log: ## Render docs/progress-log/ newest first into docs/_build/PROGRESS-log.md (D-123)
	$(BACKEND) uv run python -m tooling.docs_entries progress-log

route-permissions: generated-backend ## Write the code-owned route-permission map and role matrix to docs/security/route-permissions.md (D-168)
	$(BACKEND) uv run python -m tooling.route_permissions

keys-check: ## Before removing a key from SUPPORTX_FILES_KEYS: every data key opens with the ring as configured (ADR-050; the API refuses to start otherwise)
	$(BACKEND) uv run python -m tooling.files_keys check

api-errors: generated-backend ## The API's error codes with their English text, into docs/_build/api/errors.md (WP-041)
	$(BACKEND) uv run python -m tooling.api_errors

openapi: generated-frontend ## Export the OpenAPI 3.1 contract and regenerate the TypeScript API types (D-022)

openapi-check: ## Fail if accepted breaks outlive the public API (D-095)
	$(BACKEND) uv run python -m tooling.openapi_diff --check-accepted

openapi-diff: ## Fail on breaking API changes: make openapi-diff base=<openapi.json of the target branch>
	@test -n "$(base)" || { echo 'usage: make openapi-diff base=path/to/old/openapi.json'; exit 2; }
	$(BACKEND) uv run python -m tooling.export_openapi $(OPENAPI_FILE)
	$(BACKEND) uv run python -m tooling.openapi_diff $(abspath $(base)) $(OPENAPI_FILE)

e2e: ## Playwright journeys + axe (needs dev-up, backend-dev, worker-relay, worker-consumers and the console dev server)
	$(FRONTEND) pnpm --filter @supportx/e2e e2e

e2e-smoke: ## The @smoke journeys only (~5 min; one per critical area), against the same running stack as e2e
	$(FRONTEND) pnpm --filter @supportx/e2e exec playwright test --grep @smoke

e2e-signin: ## The @signin journeys only (sign-in, MFA, confirm identity, SSO), against the same running stack as e2e
	$(FRONTEND) pnpm --filter @supportx/e2e exec playwright test --grep @signin

build: generated-frontend ## Production builds of the console and portal
	$(FRONTEND) pnpm build

bundle-budget: ## The portal's and the console's first-load budgets (REQ-PRT-023, WP-066); run after `make build`
	cd backend && uv run python -m tooling.bundle_budget ../frontend/apps/portal/dist portal
	cd backend && uv run python -m tooling.bundle_budget ../frontend/apps/console/dist console

precommit: ## Run every pre-commit hook against all files (as CI does)
	uv run --project backend pre-commit run --all-files --show-diff-on-failure

audit: audit-backend audit-frontend ## Dependency vulnerability scan: lists all, fails on high/critical

# pip-audit has no severity filter; tooling/vuln_gate.py adds it (exits 1 on high/critical/unknown).
# pip-audit itself exits 1 whenever it finds anything, so only a missing report counts as an error.
audit-backend:
	@tmp=$$(mktemp -d) && cd backend && \
	uv export --frozen --format requirements-txt --all-groups --no-emit-project --quiet \
		-o $$tmp/requirements.txt && \
	{ uvx pip-audit@$(PIP_AUDIT_VERSION) -r $$tmp/requirements.txt --disable-pip \
		--progress-spinner off --format json -o $$tmp/pip-audit.json || test -s $$tmp/pip-audit.json; } && \
	uv run python -m tooling.vuln_gate $$tmp/pip-audit.json

# First run lists every advisory; the second fails only on high/critical.
licence-check: ## The shipped JS dependencies' licences against the allow-list (frontend, and mobile when present)
	@if [ -f mobile/package.json ]; then (cd mobile && pnpm install --frozen-lockfile --prefer-offline >/dev/null); fi
	$(BACKEND) uv run python -m tooling.licence_check ../frontend ../mobile

# The only advisory the workspace may ignore, and until when (a decision each; never by editing
# the workspace file alone). cross-spawn's GHSA-ghv9-86vm-4v8m: dev tools only, until 2026-12-15.
ACCEPTED_GHSA := GHSA-ghv9-86vm-4v8m
ACCEPTED_UNTIL := 20261215

audit-frontend: not-shipped-check
	@ignored=$$(sed -n '/ignoreGhsas:/,/^[^ #]/p' frontend/pnpm-workspace.yaml | grep -Eo 'GHSA-[a-z0-9-]+' | sort -u); \
	if grep -q 'ignoreCves' frontend/pnpm-workspace.yaml || \
		[ -n "$$(echo "$$ignored" | grep -vx '$(ACCEPTED_GHSA)')" ]; then \
		echo "frontend/pnpm-workspace.yaml ignores an advisory with no decision behind it"; exit 1; fi; \
	if [ -n "$$ignored" ] && [ "$$(date -u +%Y%m%d)" -gt $(ACCEPTED_UNTIL) ]; then \
		echo "$(ACCEPTED_GHSA)'s ignore expired on $(ACCEPTED_UNTIL): lift cross-spawn to 7.1.x and remove it"; \
		exit 1; fi
	$(FRONTEND) pnpm audit || true
	$(FRONTEND) pnpm audit --audit-level high

# D-174: picomatch is accepted only while nothing shipped uses it. The production dependency
# graph (what the frontend bundle is built from) must not contain it; the images' SBOM check is
# in .github/workflows/cluster.yml.
not-shipped-check: ## picomatch (D-174) and cross-spawn absent from the production dependency graph
	@# Fails closed (lane C, #536): an error, an empty graph or bad JSON fail, never pass.
	@graph=$$($(FRONTEND) pnpm list -r --prod --depth Infinity --json) || \
		{ echo "D-174: pnpm list failed"; exit 1; }; \
	echo "$$graph" | jq -e 'type == "array" and length > 0' >/dev/null || \
		{ echo "D-174: the production dependency graph is empty or not JSON"; exit 1; }; \
	for pkg in picomatch cross-spawn; do \
		found=$$(echo "$$graph" | jq --arg p "$$pkg" '[.. | objects | to_entries[] | select(.key == $$p)] | length') || \
			{ echo "could not read the production dependency graph"; exit 1; }; \
		if [ "$$found" != "0" ]; then \
			echo "$$pkg is in the production dependency graph; its accepted advisory no longer holds"; \
			exit 1; fi; \
		echo "$$pkg is not in the production dependency graph"; \
	done

# The repo's own rules only (.semgrep.yml), never the online registry, so it runs air-gapped; no
# metrics, no version check. Files tracked by git, less .semgrepignore. In a git worktree the
# container cannot read the main checkout's .git: run it from the main checkout or a copy.
semgrep: ## Static analysis with the repo's Semgrep rules; fails on any finding
	docker run --rm -v "$(CURDIR):/src" -w /src \
		-e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=/src \
		$(SEMGREP_IMAGE) semgrep scan --config .semgrep.yml --metrics=off \
		--disable-version-check --error

backend-lint:
	$(BACKEND) uv run ruff check . && uv run ruff format --check . && uv run lint-imports
	$(MAKE) openapi-check events-check
	$(BACKEND) uv run python -m tooling.keycloak_realm --check
	$(BACKEND) uv run python -m tooling.brand_assets --check

backend-typecheck:
	$(BACKEND) uv run mypy

backend-test: generated-backend
	$(BACKEND) uv run pytest

backend-test-timings: ## Time every backend test file, to refresh the CI shard weights (tests/shard_weights.json)
	$(BACKEND) SUPPORTX_TEST_TIMINGS=tests/shard_weights.json uv run pytest -n 4 --dist loadfile --no-cov

# CI's own file timings are the ones to balance on (a laptop is several times faster than CI's
# runners, and not evenly so). RUN defaults to the latest successful CI run on main.
backend-shard-weights: ## Refresh tests/shard_weights.json from a CI run's file timings (RUN=<run id>)
	@set -e; run="$(RUN)"; \
	if [ -z "$$run" ]; then run=$$(gh run list --workflow ci.yml --branch main --status success --limit 1 --json databaseId --jq '.[0].databaseId'); fi; \
	dir=$$(mktemp -d); gh run download "$$run" --pattern 'backend-timings-*' --dir "$$dir"; \
	jq -s 'add | to_entries | sort_by(.key) | from_entries' "$$dir"/*/timings.json > backend/tests/shard_weights.json; \
	rm -r "$$dir"; echo "tests/shard_weights.json from CI run $$run"

# Read-only: merge-queue runs, PRs merged, merge-group size and PR shard minutes per day, to see
# what CI test selection saves (tooling/ci_metrics.py). CSV=<path> also writes a CSV.
DAYS ?= 1
ci-metrics: ## Daily CI numbers from GitHub, read-only (DAYS=1, CSV=<path>)
	$(BACKEND) uv run python -m tooling.ci_metrics --days $(DAYS) $(if $(CSV),--csv $(abspath $(CSV)))

# Exactly CI's install (WP-012 follow-up d): fails here, not after a push, when the lockfile or
# pnpm's build-script approvals (pnpm-workspace.yaml allowBuilds) are out of date.
frontend-install-check:
	$(FRONTEND) CI=true pnpm install --frozen-lockfile

frontend-lint: generated-frontend
	$(FRONTEND) pnpm lint && pnpm format:check

labels-sort: ## Put every label file's keys in order (run after merging main; the lint checks it)
	$(FRONTEND) node packages/labels/scripts/sort-labels.js

frontend-typecheck: generated-frontend
	$(FRONTEND) pnpm typecheck

frontend-test: generated
	$(FRONTEND) pnpm test

# CI runs the Vitest suites in two parallel parts (the console's alone takes up to ~19 min on a
# slow runner; together with lint and type-check one job hit its 35-min timeout, #1031's group).
# `frontend-test` still runs both, in series, for a local check.
frontend-test-console: generated
	$(FRONTEND) pnpm --filter @supportx/console test

frontend-test-others: generated
	$(FRONTEND) pnpm -r --filter '!@supportx/console' --workspace-concurrency=1 test

mobile-install-check:
	$(MOBILE) CI=true pnpm install --frozen-lockfile

# The shared packages import the generated API types (schema.ts, never committed, D-127):
# without them every API call is `any` and the strict lint fails (no-unsafe-*).
mobile-lint: generated-frontend
	$(MOBILE) pnpm lint && pnpm format:check

mobile-typecheck: generated-frontend
	$(MOBILE) pnpm typecheck

mobile-test: generated-frontend
	$(MOBILE) pnpm test

# --- Local dev stack -----------------------------------------------------------------------------

$(DEV_ENV):
	@echo "deploy/compose/.env is missing; run 'make dev-init' first." && exit 1

keycloak-trust-apply: ## DEV ONLY: the trusted CA certificates (D-250) into the local Keycloak's trust store, then restart it (about a minute with no new sign-ins)
	@cd backend && uv run python -m workers.trusted_certificates bundle < /dev/null \
		| uv run python -c 'import json, pathlib, sys; pem = json.load(sys.stdin)["pem"]; f = pathlib.Path("../$(DEV_DIR)/trust/trusted-cas.pem"); f.write_text(pem) if pem else f.unlink(missing_ok=True); print("trust store:", pem.count("BEGIN CERTIFICATE"), "certificate(s)")'
	$(COMPOSE) restart keycloak

dev-init: ## Create deploy/compose/.env with random dev secrets (never overwrites it)
	@bash $(DEV_DIR)/scripts/dev-init.sh

dev-up: $(DEV_ENV) ## Start the core dev services and wait until healthy
	$(COMPOSE) up -d --wait --wait-timeout 300
	$(COMPOSE) run --rm minio-init

dev-up-full: $(DEV_ENV) ## Start core + full (Temporal, OpenSearch, ClickHouse, ClamAV)
	$(COMPOSE) --profile full up -d --wait --wait-timeout 900
	$(COMPOSE) run --rm minio-init

# Only the scanner from the "full" profile, beside a running core stack (no Temporal, OpenSearch
# or ClickHouse): uploads stop waiting as "scanning". About 1-1.5 GB of RAM; the first start
# downloads the signatures (a few minutes). No --wait: run `make backend-env` once clamd answers.
dev-up-scan: $(DEV_ENV) ## Start only ClamAV (full profile) on top of a running dev stack
	$(COMPOSE) --profile full up -d --no-deps clamav

dev-down: $(DEV_ENV) ## Stop all dev services; data volumes are KEPT
	$(COMPOSE) --profile full --profile setup down --remove-orphans

ai-dev-model: ## Local AI on this Mac, natively with Metal: Qwen3-4B + bge-m3 (WP-037; never Docker)
	@bash deploy/scripts/ai-model.sh dev

ai-demo-model: ## Switch to Qwen3-14B for a demo (~9 GB; pause the lanes first; refuses when memory is short)
	@bash deploy/scripts/ai-model.sh demo

ai-model-stop: ## Stop the local model servers; the API goes back to the recorded fake
	@bash deploy/scripts/ai-model.sh stop

ai-model-status: ## Which local model runs, free memory, and what backend/.env points at
	@bash deploy/scripts/ai-model.sh status

ai-eval: ## The AI eval set against the running model servers (retrieval en/ar/ur, answers); never in CI
	$(BACKEND) uv run python -m tooling.ai_eval

dev-ps: $(DEV_ENV) ## Show dev services and their health
	$(COMPOSE) --profile full ps --all

dev-logs: $(DEV_ENV) ## Follow logs (one service: make dev-logs s=postgres)
	$(COMPOSE) --profile full logs -f --tail=100 $(s)

dev-check: $(DEV_ENV) ## Verify every running dev service really works (PASS/FAIL table)
	@bash $(DEV_DIR)/scripts/dev-check.sh

dev-reset: $(DEV_ENV) ## DELETE all dev data volumes (asks you to type "yes" first)
	@bash $(DEV_DIR)/scripts/dev-reset.sh

# --- Kubernetes (WP-014, docs/deployment.md). k3s pinned in deploy/k3d/cluster.yaml (D9). ---------
CHART := deploy/helm/supportx
NAMESPACE := supportx
K3D_CLUSTER := supportx
IMAGE_TAG := dev
GIT_SHA := $(shell git rev-parse --short HEAD 2>/dev/null || echo unknown)

keycloak-realm: ## Regenerate the production (base) Keycloak realm from the dev realm
	$(BACKEND) uv run python -m tooling.keycloak_realm

keycloak-theme: $(DEV_ENV) ## Give the dev realm the SupportX login theme if it has none (never overwrites a chosen one)
	@env_value() { grep "^$$1=" $(CURDIR)/$(DEV_ENV) | cut -d= -f2-; }; \
	cd backend && SUPPORTX_KEYCLOAK_URL="http://localhost:$$(env_value KEYCLOAK_PORT || echo 28080)" \
	SUPPORTX_KEYCLOAK_ADMIN_USER="$$(env_value KEYCLOAK_ADMIN_USER)" \
	SUPPORTX_KEYCLOAK_ADMIN_PASSWORD="$$(env_value KEYCLOAK_ADMIN_PASSWORD)" \
	SUPPORTX_KEYCLOAK_WAIT_SECONDS=60 uv run python -m tooling.keycloak_theme

keycloak-identity: $(DEV_ENV) ## Set up the service account SupportX manages SSO and sessions with (idempotent)
	@env_value() { grep "^$$1=" $(CURDIR)/$(DEV_ENV) | cut -d= -f2-; }; \
	[ -e $(SIGN_IN_KEY_DIR)/private-key.pem ] || bash deploy/scripts/sign-in-key.sh $(SIGN_IN_KEY_DIR) >/dev/null; \
	jwks="$$(cat $(SIGN_IN_KEY_DIR)/jwks.json)"; \
	cd backend && SUPPORTX_KEYCLOAK_URL="http://localhost:$$(env_value KEYCLOAK_PORT || echo 28080)" \
	SUPPORTX_KEYCLOAK_ADMIN_USER="$$(env_value KEYCLOAK_ADMIN_USER)" \
	SUPPORTX_KEYCLOAK_ADMIN_PASSWORD="$$(env_value KEYCLOAK_ADMIN_PASSWORD)" \
	SUPPORTX_KEYCLOAK_IDENTITY_CLIENT_SECRET="$$(env_value KEYCLOAK_IDENTITY_CLIENT_SECRET)" \
	SUPPORTX_KEYCLOAK_REALM_CLIENT_SECRET="$$(env_value KEYCLOAK_REALM_CLIENT_SECRET)" \
	SUPPORTX_KEYCLOAK_ADDRESSES_JWKS="$$jwks" \
	SUPPORTX_KEYCLOAK_CONSOLE_CLIENT_UUID="$$(grep '^SUPPORTX_OIDC_CONSOLE_CLIENT_UUID=' $(CURDIR)/backend/.env 2>/dev/null | cut -d= -f2-)" \
	SUPPORTX_KEYCLOAK_PORTAL_CLIENT_UUID="$$(grep '^SUPPORTX_OIDC_PORTAL_CLIENT_UUID=' $(CURDIR)/backend/.env 2>/dev/null | cut -d= -f2-)" \
	SUPPORTX_PLATFORM_AUDIT_DATABASE_URL="postgresql://supportx_platform_audit_writer:$$(env_value SUPPORTX_PLATFORM_AUDIT_WRITER_PASSWORD)@127.0.0.1:$$(env_value POSTGRES_PORT)/supportx" \
	SUPPORTX_MAIL_SMTP_HOST=127.0.0.1 SUPPORTX_MAIL_SMTP_SECURITY=none \
	SUPPORTX_MAIL_FROM_ADDRESS=support@supportx.localhost \
	SUPPORTX_KEYCLOAK_SMTP_HOST=mailpit SUPPORTX_KEYCLOAK_SMTP_PORT=1025 \
	SUPPORTX_KEYCLOAK_WAIT_SECONDS=60 uv run python -m tooling.keycloak_identity

# After a seed: each tenant's own host (demo/other/showcase.localhost) gets its console and portal
# callbacks through the real D-190 job, as production does (QA 2026-12-09, P3-07: a sign-out
# on showcase.localhost ended on Keycloak's "Invalid parameter: redirect_uri", because only
# quick sign-in's own client had ever been used there). Skipped, with the command, until
# `make keycloak-identity` has made the job's key.
sign-in-addresses-if-ready: $(DEV_ENV)
	@if [ -e $(SIGN_IN_KEY_DIR)/private-key.pem ]; then \
		$(MAKE) --no-print-directory sign-in-addresses mode=deploy; \
	else \
		echo "sign-in addresses: skipped (run make keycloak-identity, then make sign-in-addresses mode=deploy)"; \
	fi

sign-in-addresses: $(DEV_ENV) ## Register tenant sign-in addresses once, as the cluster's job does (mode=deploy|cron, D-190)
	@env_value() { grep "^$$1=" $(CURDIR)/$(DEV_ENV) | cut -d= -f2-; }; \
	[ -e $(SIGN_IN_KEY_DIR)/private-key.pem ] || { echo "run make keycloak-identity first"; exit 1; }; \
	cd backend && SUPPORTX_SIGN_IN_ADDRESSES_KEY_FILE=$(SIGN_IN_KEY_DIR)/private-key.pem \
	SUPPORTX_DATABASE_URL="postgresql://supportx_addresses:$$(env_value SUPPORTX_ADDRESSES_PASSWORD)@127.0.0.1:$$(env_value POSTGRES_PORT)/supportx" \
	uv run python -m workers.sign_in_addresses $${mode:-cron}

brand-assets: ## Regenerate logos, favicons and the Keycloak theme from docs/brand (branding.md)
	$(BACKEND) uv run python -m tooling.brand_assets

notices: ## Regenerate deploy/release/THIRD-PARTY-NOTICES (DB-IP, fonts, runtime NOTICEs; WP-014c S3)
	uv run --project backend python deploy/release/third_party_notices.py > deploy/release/THIRD-PARTY-NOTICES

installer-test: ## The offline installer and the release scripts (WP-014c): ruff, mypy --strict, tests (cosign needed)
	uv run --project backend ruff check --config backend/pyproject.toml deploy/installer deploy/release
	uv run --project backend ruff format --config backend/pyproject.toml --check deploy/installer deploy/release
	uv run --project backend mypy --strict --config-file backend/pyproject.toml \
		deploy/installer/supportx_install.py deploy/installer/tests/test_verify.py \
		deploy/installer/install_steps.py deploy/installer/install_cluster.py \
		deploy/installer/install_licence.py deploy/installer/tests/test_install.py \
		deploy/installer/install_trust.py deploy/installer/tests/test_trust.py \
		deploy/installer/support_bundle.py deploy/installer/tests/test_support_bundle.py \
		deploy/installer/tests/test_build_bundle.py deploy/installer/tests/test_release_scripts.py \
		deploy/release/build_bundle.py deploy/release/install_licence_core.py \
		deploy/release/release_inputs.py deploy/release/image_values.py \
		deploy/release/third_party_images.py deploy/installer/tests/test_third_party_images.py \
		deploy/installer/tests/test_signatures.py deploy/release/third_party_layout.py \
		deploy/installer/tests/test_third_party_layout.py
	uv run --project backend pytest -c deploy/installer/pytest.ini deploy/installer/tests -q

chart-deps: ## Download the chart's pinned dependencies (NATS, Valkey) from Chart.lock; kept ones reused, retried
	@bash deploy/scripts/chart-deps.sh

chart-lint: chart-deps ## Lint and render the chart for every profile (kubeconform too, if installed)
	@bash deploy/scripts/chart-lint.sh

# AI-005 (D-197): run on a connected build machine; the installer (WP-014c) carries the result.
AI_BUNDLE_OUT ?= build/bundle
ai-bundle: ## The offline bundle's ai/ folder: the chart's pinned model weights, verified (GPU=1 adds the GPU model)
	$(BACKEND) uv run python -m tooling.ai_bundle --out $(abspath $(AI_BUNDLE_OUT)) $(if $(GPU),--gpu,)

images: generated ## Build the INTERNAL/DEV backend, worker (PDF) and web images for this machine's architecture
	docker build -f deploy/images/backend.Dockerfile -t supportx-backend:$(IMAGE_TAG) \
		--build-arg VERSION=0.1.0-dev --build-arg REVISION=$(GIT_SHA) .
	docker build -f deploy/images/backend.Dockerfile --target worker -t supportx-worker:$(IMAGE_TAG) \
		--build-arg VERSION=0.1.0-dev --build-arg REVISION=$(GIT_SHA) .
	docker build -f deploy/images/web.Dockerfile -t supportx-web:$(IMAGE_TAG) \
		--build-arg VERSION=0.1.0-dev --build-arg REVISION=$(GIT_SHA) .

cluster-up: ## Create the local k3d cluster (k3s v1.36.5) and its prerequisites (CloudNativePG)
	@bash deploy/k3d/up.sh

cluster-secrets: ## Create the chart's Secrets with random values (never overwrites existing ones)
	@bash deploy/scripts/secrets.sh $(NAMESPACE)

# Our smoke pod checks Valkey auth itself; the upstream chart's auth test pod is excluded: our
# NetworkPolicy refuses its connection, which it reads as "auth enforced" (WP-020).
HELM_TEST = helm test supportx -n $(NAMESPACE) --logs --filter '!name=supportx-valkey-test-auth-existing'

deploy-dev: images chart-deps cluster-secrets ## Build, import and install/upgrade the dev profile on k3d
	# --mode direct, then checked on every node (k3d can fail a node and still exit 0).
	bash deploy/k3d/import-images.sh $(K3D_CLUSTER) supportx-backend:$(IMAGE_TAG) supportx-worker:$(IMAGE_TAG) supportx-web:$(IMAGE_TAG)
	helm upgrade --install supportx $(CHART) -n $(NAMESPACE) -f $(CHART)/values-dev.yaml \
		--set-string podAnnotations.rollout="$(GIT_SHA)-$$(date +%s)" --wait --timeout 15m
	$(HELM_TEST)

cluster-up-ha: ## Create the four-node k3d cluster for the HA smoke (WP-014b)
	@K3D_CONFIG=cluster-ha.yaml CNPG_OPERATOR_REPLICAS=2 BACKUP_PLUGIN=1 HA_CLUSTER=1 bash deploy/k3d/up.sh

deploy-ha: images chart-deps cluster-secrets ## Build, import and install the HA profile (small requests) on k3d
	# --mode direct: with several nodes, the default shared-volume import races (a node deletes the
	# tarball while others still read it, and k3d still reports success); checked on every node.
	bash deploy/k3d/import-images.sh $(K3D_CLUSTER) supportx-backend:$(IMAGE_TAG) supportx-worker:$(IMAGE_TAG) supportx-web:$(IMAGE_TAG)
	# The database backups go to a store outside the k3d nodes, as production's go outside the
	# cluster (D-166): its address, bucket, Secret and egress rule come in as one more values file.
	backup_values="$$(K3D_CLUSTER=$(K3D_CLUSTER) SUPPORTX_NAMESPACE=$(NAMESPACE) bash deploy/k3d/ci-backup-store.sh up)" && \
	helm upgrade --install supportx $(CHART) -n $(NAMESPACE) -f $(CHART)/values-dev.yaml \
		-f $(CHART)/values-ha.yaml -f $(CHART)/values-ha-ci.yaml -f "$$backup_values" \
		--set-string podAnnotations.rollout="$(GIT_SHA)-$$(date +%s)" --wait --timeout 20m
	$(HELM_TEST)

cluster-ha-preflight: ## HA preflight on the installed release, strict: Traefik, DNS, NATS/PostgreSQL/SeaweedFS spread, replication, fast eviction (WP-014b, D-166)
	@SUPPORTX_NAMESPACE=$(NAMESPACE) HA_PREFLIGHT_STRICT=1 bash deploy/k3s/ha-preflight.sh

cluster-ha-smoke: ## HA smoke: the Valkey master dies, a signed-in session survives, no split brain (ADR-038)
	@bash deploy/k3d/ha-smoke.sh

cluster-ha-egress: ## Egress allow-list on the HA cluster: the namespace reachable, the outside blocked (WP-014b)
	@bash deploy/k3d/egress-check.sh

cluster-ha-valkey-node-loss: ## Valkey node-loss test: stop the node with the Valkey master after a failover; Sentinel promotes, the session keeps writing (WP-014b)
	@bash deploy/k3d/valkey-node-loss.sh

cluster-ha-valkey-node-loss-dns: ## Worst case, forced: stop the node with the Valkey master AND a CoreDNS copy; Sentinel promotes, the session keeps writing (WP-014b)
	@VALKEY_NODE_LOSS_CASE=master-with-dns bash deploy/k3d/valkey-node-loss.sh

cluster-ha-node-loss: ## Node-loss test: stop the agent with PostgreSQL's primary; the session keeps writing (WP-014b)
	@bash deploy/k3d/node-loss.sh

cluster-ha-combined-node-loss: ## Combined node loss, forced: stop the node with PostgreSQL's primary AND the Valkey master; prints the measured time until the session writes again
	@bash deploy/k3d/combined-node-loss.sh

cluster-ha-objects-node-loss: ## Object-storage node-loss test: stop the node with the SeaweedFS leader and a volume server; files still read and write, copies come back (D-166)
	@bash deploy/k3d/objects-node-loss.sh

cluster-ha-dns-restart: ## Cluster DNS after a k3s server restart: still two CoreDNS copies on two nodes, anti-affinity kept (WP-014b)
	@bash deploy/k3d/dns-after-restart.sh

cluster-ha-restore: ## Restore drill: back up, restore into a new cluster to a chosen moment, check the rows (WP-014b)
	@bash deploy/k3d/restore-drill.sh

cluster-test: ## helm test: every internal route answers and Valkey enforces auth
	$(HELM_TEST)

cluster-tls-check: ## HTTPS entry point (Traefik websecure): TLS 1.1 refused, TLS 1.2 accepted, a weak cipher refused (REQ-SEC-039)
	@bash deploy/k3d/tls-check.sh

encryption-check: ## Encryption at rest of the installed release: volumes, object storage, backups (REQ-SEC-039; reports only, ARGS="--strict" fails on NOT encrypted)
	@SUPPORTX_NAMESPACE=$(NAMESPACE) bash deploy/scripts/encryption-check.sh $(ARGS)

cluster-e2e: ## Playwright journeys against the k3d cluster (ARGS="tests/login.spec.ts" for one file)
	@bash deploy/k3d/e2e.sh $(ARGS)

cluster-down: ## DELETE the k3d cluster, its backup store and all their data (asks you to type "yes" first)
	@printf 'This deletes the k3d cluster "$(K3D_CLUSTER)" and every volume in it.\nType "yes" to continue: '; \
		read answer; [ "$$answer" = "yes" ] || { echo "Cancelled."; exit 1; }
	# The HA cluster's backup store first: k3d can't remove a network a container still uses.
	K3D_CLUSTER=$(K3D_CLUSTER) bash deploy/k3d/ci-backup-store.sh down
	k3d cluster delete $(K3D_CLUSTER)
