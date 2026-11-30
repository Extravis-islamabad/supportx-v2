# ADR-054: A platform audit chain for what no tenant owns

- **Status:** Accepted (2026-11-30, the coordinator for Haider); built in migration 0213 with #579 part 2
- **Deciders:** Haider (Product Owner), through the coordinator; lane C reviews the grants and definers (blocking)
- **Related:** D-190 (condition c: every run of the sign-in address job audited); ADR-027 (the tenant audit chain); CLAUDE.md rule 5a

## Context

D-190 asks that every run of the sign-in address job be audited. Those runs belong to the
installation, not to a tenant. The audit chain (ADR-027) is **per tenant** only: hash-linked
entries (`entry_hash`, `prev_hash`, `chain_hash` over the tenant ID and seq) with signed anchors,
verified by the integrity job. The system log (REQ-AUD-016) is append-only by grants and per tenant,
but not hash-linked, so not tamper-evident. Writing a no-change run into every tenant's chain
(about 720 a day times N tenants) would flood the tenants' logs with something that isn't theirs.

## Decision

1. **One platform chain**, `platform_audit_entries`, with the tenant chain's integrity rules
   unchanged (`app/modules/audit/domain/integrity.py`): the chain's identity is a fixed, reserved
   **platform chain ID** (`00000000-0000-7000-8000-000000000a54`) in place of the tenant ID, in the
   entry content, the chain hash and the anchor message.
2. **The rule 5a exception, stated:** this is a **platform table, not a business table**. It holds
   no tenant's data, so it has no `tenant_id` and no tenant RLS policy. RLS is **enabled, not
   forced, with no policy**, and **no role holds any grant** on it or its anchors: only the owner's
   SECURITY DEFINER functions reach them. Tested: `supportx_app` and every tenant-facing role is
   refused SELECT, INSERT, UPDATE and DELETE; `supportx_addresses` can only append, through the
   definer.
3. **The definer computes everything.** `platform_audit_append(code, details)` is the only way in.
   Callers pass the code and the details only; the definer computes the entry's ID, time, `seq`,
   `entry_hash` (the canonical form of integrity.py, byte for byte), `prev_hash` and `chain_hash`.
   - `SET search_path = pg_catalog, public`; EXECUTE revoked from PUBLIC and granted to the writer
     roles only (`supportx_addresses`, used by the address job and, for drift, the realm Job).
   - The code is checked against a **closed list** (`identity.sign_in_addresses_run`,
     `identity.sign_in_client_drift`), and each code's detail **keys are allow-listed**. Values are
     strings of a safe alphabet (at most 253 characters), counts, booleans, or short lists of such
     strings; details are at most 2 KiB. This enforces "codes, counts, hosts and IDs".
   - Each refusal is tested.
4. **Appends are serialised** with **the same lock the tenant chain uses**: `audit_seal()`'s
   `pg_advisory_xact_lock(724118, hashtext(<chain ID>))`, plus the primary key `(chain_id, seq)`
   as a backstop. Tested with concurrent appends: no gap, no fork.
5. **The chain ID is never a tenant's:** `tenants` carries `CHECK (id <> <platform chain id>)`. The
   signed **anchor message includes the chain ID** (integrity.anchor_message), so a platform
   anchor replayed against a tenant chain fails. Tested.
6. **Same tamper evidence as tenants:** the integrity job anchors this chain with the same signing
   key and cadence, and verifies it from the oldest kept row against its anchors. A break raises
   the integrity alert (its log line and metric) under the chain's name `platform`, and a tenant
   chain's verification is unaffected (tested).
7. **Retention and purge:** 400 days (`PLATFORM_RETENTION_DAYS`). A migrator-owned purge definer
   removes rows past it, **anchor before purge**: never past the newest anchor, so the oldest kept
   row still has an anchor to verify against. Tested: a purge, then verification passes.
8. **Reading is CLI only, no HTTP route.** The integrity job and `python -m tooling.platform_audit
   verify|export` read it, through the app role's reading definers. No API module refers to it and
   no route names it (tested). A screen for platform operators is a PROGRESS follow-up.

## Consequences

- One migration, inside 0213 with #579 part 2, so the PR is one migration.
- About 720 small entries a day from the address job: well within the chain's cost.
- **Contents:** codes, counts, key names, client IDs and run reasons. Hosts, when present, are
  tenants' custom-domain names: company data, not a person's. They stay until the retention passes,
  even after a tenant leaves, and a person's GDPR erasure doesn't touch this chain.
- Tenant chains are untouched. Each tenant whose addresses changed also gets its own entry
  (`identity.client_addresses_changed`) in its own chain, written by the worker.
- Later platform jobs (backups, licence checks) can use the same chain by adding their codes and
  allow-lists to the definer, without another ADR.

## Alternatives rejected

- **Every run into every tenant's chain:** noise in tenants' logs, and a cost that grows with N.
- **The system log or a run table:** not tamper-evident (D-190 says audited).
- **A "platform tenant" row:** blurs tenant isolation (rule 5a) and every tenant-scoped query.
