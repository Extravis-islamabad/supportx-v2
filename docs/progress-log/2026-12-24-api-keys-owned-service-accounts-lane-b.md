### 2026-12-24 — API keys only for owned service accounts (lane B, security fix)

Lane A's I3 work found the gap. `api_keys.service_owners` and `_check_owner` let a holder of `api_keys.manage` make a key for **any** active service identity. That includes a connector's, a workflow's, or (since WP-065 I1) an import source's own identity. Such a key acts over the API with that identity's roles, for as long as the key lives.

**Changed (identity_access only; no migration).** The line the service-account role routes already draw (`service_identity_managed`) now holds for keys too. Only an owned service account (`service_owner_id` set) holds a key.
- `/api-keys/owners` lists owned service accounts only.
- Making a key for an ownerless identity is refused with `api_key_owner_managed` (422, on `owner_id`).
- A key made for one before this fix is refused at its next use with `api_key_owner_managed` (401). The refusal is audited as `api_key.refused` with reason `owner_managed`, in the Security category of Admin › Audit, naming the key and never its text.

**What relies on such keys:** nothing in this build.
- MonetX polling and the monitoring problem webhook run as the connection's service account in their own session, authenticated by the connection's signing secret.
- The workflow and SIEM webhooks are outbound.
- The mobile app uses a session.
- Import sources run in a worker with a subject compiled for the run.

A key for an ownerless identity could only have come from an admin picking it in the key dialog. An install with such a key sees it refused, and audited, at its next use. An admin then makes a service account and a key for it.

**Tests.** `tests/db/test_service_accounts_and_key_policy.py::test_an_ownerless_identity_never_holds_a_key`: an owned account's key works; once the identity is ownerless, it isn't offered, a new key is refused, and the old key is refused at use and audited with the reason and without the key. Two existing tests change:
- **`test_peo_14_key_managers_choose_owners_from_the_service_accounts`** (renamed). It asserted the old behaviour, that every active service identity is offered. Now an ownerless connector identity is not offered and its key is refused, while an owned service account is offered and accepted.
- **`test_req_int_019_ac3_…`.** Its audit query is scoped to its own tenant. The session shares one database, and the new test's refused key is written down there too.
