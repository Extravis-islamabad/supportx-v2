"""The platform audit chain (ADR-054): what no tenant owns. Pure constants, no I/O.

One chain, `platform_audit_entries`, with the tenant chain's integrity rules unchanged
(domain/integrity.py): its fixed, reserved ID stands where a tenant chain has its tenant ID, in the
entry content, the chain hash and the anchor message. `tenants` may never use it (a CHECK, 0213).
"""

import uuid

# Same value as migration 0213's PLATFORM_CHAIN_ID.
PLATFORM_CHAIN_ID = uuid.UUID("00000000-0000-7000-8000-000000000a54")
PLATFORM_CHAIN_NAME = "platform"
# The closed list of codes (the append definer refuses any other).
SIGN_IN_ADDRESSES_RUN = "identity.sign_in_addresses_run"
SIGN_IN_CLIENT_DRIFT = "identity.sign_in_client_drift"
PLATFORM_PURGED = "platform_audit.purged"  # appended by the purge definer itself, never a caller
PLATFORM_CODES = frozenset({SIGN_IN_ADDRESSES_RUN, SIGN_IN_CLIENT_DRIFT, PLATFORM_PURGED})
# Kept this long, then purged: the configured platform retention. Migration 0213's purge definer
# holds the same number as its own constant, so no caller (the app included) can shorten it.
# Hosts here are tenants' custom domain names: company data, not a person's, so a tenant's
# erasure doesn't touch them (ADR-054).
PLATFORM_RETENTION_DAYS = 400
