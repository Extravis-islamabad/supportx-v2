"""Feature catalogue: every licensable feature, edition and counted limit, in one place (WP-009).

architecture.md §13.1 defines the shape (edition, features, counted limits, term);
product-plan.md §9 the three tiers. This file is the only place that says which edition includes
which feature and what a plan gets when it does not set a limit itself. Display text never lives
here: the UI renders `feature.<key>`, `edition.<key>` and `limit.<key>` through
frontend/packages/labels (en + ar, CI-checked by tests/test_licensing_labels.py).

The default limits and rate-limit multipliers are engineering placeholders: real numbers need
commercial input (product-plan.md §9 leaves prices and bands open). A subscription or licence
that names a limit always overrides the default.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType


class Edition(StrEnum):
    """Commercial tier (product-plan.md §9)."""

    ESSENTIALS = "essentials"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"


class Feature(StrEnum):
    """A licensable capability. A module declares one in its ModuleSpec (`feature=`)."""

    INCIDENT = "incident"
    SERVICE_REQUEST = "service_request"
    KNOWLEDGE = "knowledge"
    SLA = "sla"
    AI_ASSIST = "ai_assist"
    PROBLEM = "problem"
    CHANGE = "change"
    RELEASE = "release"
    CATALOG = "catalog"
    CMDB = "cmdb"
    ASSETS = "assets"
    DISCOVERY = "discovery"
    PROCUREMENT = "procurement"
    WORKFLOWS = "workflows"
    AI_AGENTS = "ai_agents"
    MONETX_INTEGRATION = "monetx_integration"
    # Field access per role (ADR-047, REQ-WI-016): adding or changing a rule. Existing rules
    # always apply and may be viewed and removed without it, so a lapse never shows hidden data.
    FIELD_ACCESS = "field_access"
    # Fine-grained access to assets and CIs (ADR-053, D-172): adding or changing a rule. The
    # plain site/group/own scopes are Professional; existing rules always apply and may be
    # viewed and removed without it, so a lapse never shows what a rule hides.
    FINE_GRAINED_ACCESS = "fine_grained_access"
    PROJECTS = "projects"
    ESM = "esm"
    MSP = "msp"
    ADVANCED_REPORTING = "advanced_reporting"
    SANDBOX = "sandbox"
    CONFIG_AS_CODE = "config_as_code"
    CUSTOM_FUNCTIONS = "custom_functions"
    LOCAL_AI_RUNTIME = "local_ai_runtime"
    COMPLIANCE_PACKS = "compliance_packs"
    # WP-057 S3b (REQ-AUD-017, REQ-SEC-040; both Professional in file 11's edition tags).
    PERSONAL_DATA_LOG = "personal_data_log"
    # REQ-AUD-011 (WP-057 S5a): audit and sign-in entries streamed to a SIEM.
    SIEM_STREAM = "siem_stream"
    FIELD_ENCRYPTION = "field_encryption"
    # On-prem AD/LDAP sign-in through Keycloak federation (WP-040, D-118). In no edition: an
    # add-on of on-prem licences only (product owner 2026-11-03: never on SaaS), so the gate is
    # the entitlement interface, never the deployment mode (CLAUDE.md rule 5f).
    DIRECTORY_FEDERATION = "directory_federation"
    # REQ-AI-007 (WP-059a S1, Enterprise): a tenant connects its own cloud model provider
    # account. Without it a tenant uses only the local model (and, on SaaS, the operator's).
    AI_BYOK = "ai_byok"


class LimitKey(StrEnum):
    """A counted limit (architecture.md §13.1). End users (requesters) are never counted."""

    TECHNICIANS = "technicians"
    ASSETS = "assets"
    # Desks (ESM, D-061): one IT desk in Essentials and Professional. Renamed from "departments"
    # (D-092) so it is never confused with organisational departments (REQ-ADM-039).
    DESKS = "desks"
    MSP_CUSTOMERS = "msp_customers"
    AI_AGENT_RUNS_PER_MONTH = "ai_agent_runs_per_month"
    # Stored files in GB (WP-022, D-082 D6): counted in whole GB for display; uploads compare bytes.
    STORAGE_GB = "storage_gb"


_ESSENTIALS = frozenset(
    {Feature.INCIDENT, Feature.SERVICE_REQUEST, Feature.KNOWLEDGE, Feature.SLA, Feature.AI_ASSIST}
)
# "All ITIL practices available from Professional" (product-plan.md §9.1); the agent library is
# in every paid tier from Professional (§9, pillar 4).
_PROFESSIONAL = _ESSENTIALS | {
    Feature.PROBLEM,
    Feature.CHANGE,
    Feature.RELEASE,
    Feature.CATALOG,
    Feature.CMDB,
    Feature.ASSETS,
    Feature.DISCOVERY,
    Feature.PROCUREMENT,
    Feature.WORKFLOWS,
    Feature.AI_AGENTS,
    Feature.MONETX_INTEGRATION,
    Feature.FIELD_ACCESS,
    Feature.PERSONAL_DATA_LOG,
    Feature.SIEM_STREAM,
    Feature.FIELD_ENCRYPTION,
}
_ENTERPRISE = _PROFESSIONAL | {
    Feature.PROJECTS,
    Feature.ESM,
    Feature.MSP,
    Feature.ADVANCED_REPORTING,
    Feature.SANDBOX,
    Feature.CONFIG_AS_CODE,
    Feature.CUSTOM_FUNCTIONS,
    Feature.LOCAL_AI_RUNTIME,
    Feature.COMPLIANCE_PACKS,
    Feature.FINE_GRAINED_ACCESS,
    Feature.AI_BYOK,
}

# Sold only as an add-on (a licence's `extra_features`), in no edition: what an edition carries
# is offered on every deployment, and these are not (product owner decisions).
ADD_ON_FEATURES: frozenset[Feature] = frozenset(
    {Feature.DIRECTORY_FEDERATION}  # on-prem licences only, never SaaS (2026-11-03, D-118)
)

EDITION_FEATURES: Mapping[Edition, frozenset[Feature]] = MappingProxyType(
    {
        Edition.ESSENTIALS: _ESSENTIALS,
        Edition.PROFESSIONAL: frozenset(_PROFESSIONAL),
        Edition.ENTERPRISE: frozenset(_ENTERPRISE),
    }
)

# None = unlimited. Placeholders until commercial input (see module docstring).
EDITION_DEFAULT_LIMITS: Mapping[Edition, Mapping[LimitKey, int | None]] = MappingProxyType(
    {
        Edition.ESSENTIALS: MappingProxyType(
            {
                LimitKey.TECHNICIANS: 10,
                LimitKey.ASSETS: 1_000,
                LimitKey.DESKS: 1,
                LimitKey.MSP_CUSTOMERS: 0,
                LimitKey.AI_AGENT_RUNS_PER_MONTH: 500,
                LimitKey.STORAGE_GB: 50,
            }
        ),
        Edition.PROFESSIONAL: MappingProxyType(
            {
                LimitKey.TECHNICIANS: 50,
                LimitKey.ASSETS: 10_000,
                LimitKey.DESKS: 1,
                LimitKey.MSP_CUSTOMERS: 0,
                LimitKey.AI_AGENT_RUNS_PER_MONTH: 5_000,
                LimitKey.STORAGE_GB: 250,
            }
        ),
        # "Unlimited department desks (ESM)" is an Enterprise selling point (product-plan.md §9).
        Edition.ENTERPRISE: MappingProxyType(
            {
                LimitKey.TECHNICIANS: 250,
                LimitKey.ASSETS: 50_000,
                LimitKey.DESKS: None,
                LimitKey.MSP_CUSTOMERS: 25,
                LimitKey.AI_AGENT_RUNS_PER_MONTH: 50_000,
                LimitKey.STORAGE_GB: 1_000,
            }
        ),
    }
)

# API rate-limit budgets (SUPPORTX_RATE_LIMITS) are multiplied by this per edition (WP-008 hook).
EDITION_RATE_LIMIT_MULTIPLIER: Mapping[Edition, int] = MappingProxyType(
    {Edition.ESSENTIALS: 1, Edition.PROFESSIONAL: 2, Edition.ENTERPRISE: 4}
)


def unknown_features(keys: set[str] | frozenset[str]) -> set[str]:
    """The keys in `keys` that are not in the catalogue (module declarations, licence files)."""
    known = {feature.value for feature in Feature}
    return {key for key in keys if key not in known}
