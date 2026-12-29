"""Permission catalogue, scopes and system roles: pure Python (architecture.md §11.2; WP-016).

Permissions are `module.action` (`users.view`, `changes.approve`). Modules declare theirs in
their ModuleSpec (`permissions=`); the ITSM permissions of modules not built yet are reserved
here so roles can be designed now and later modules only move their entries into their own
ModuleSpec. Each permission names its licence feature: a tenant without the feature never holds
the permission, whatever its roles say.

Scopes, broadest first: `all` (every record), `site` (records of the user's sites), `group`
(records of the user's support groups), `own` (records the user owns: requester, assignee,
themselves). Only `all` covers the others: a user's own records can lie outside their sites and
groups, so `site`, `group` and `own` reach different, overlapping sets.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from app.core.authorization import ALL_SCOPES, PermissionSpec, Scope

PERMISSION_KEY = re.compile(r"^[a-z][a-z_]*\.[a-z][a-z_]*$")
SCOPE_RANK: Mapping[Scope, int] = MappingProxyType({"all": 3, "site": 2, "group": 2, "own": 1})

TENANT_ADMIN = "tenant_admin"
TECHNICIAN = "technician"
REQUESTER = "requester"
# Reads, searches, exports and verifies the audit log and reads access settings; changes nothing
# (separation of duties, WP-018, D-076). Its audit permissions come from the audit module.
AUDITOR = "auditor"
# Sign-in, MFA, sessions and the people they apply to; no record access (Appendix A, D-089 D7).
SECURITY_ADMIN = "security_admin"

# The rights that change who may do what. A service identity never holds them (WP-048b) and a
# person holding them is never previewed (PRT-032): one list, so the two never drift.
ACCESS_RIGHTS = frozenset(
    {"identity.manage", "roles.manage", "users.manage", "users.preview", "api_keys.manage"}
)
# Writes, reviews and publishes knowledge (D-108, WP-033 session 2). Its knowledge permissions
# come from the knowledge module (PermissionSpec.defaults); identity only gives the role its key.
KNOWLEDGE_MANAGER = "knowledge_manager"
# WP-042 (REQ-ADM-018), agreed with lanes A and B: run the desk; one site's admin; read reports.
SERVICE_DESK_MANAGER = "service_desk_manager"
SITE_ADMIN = "site_admin"
REPORT_VIEWER = "report_viewer"
# D-152/D-153 (Haider, 2026-11-10). A team lead works its groups' records and manages only the
# groups it leads (`groups.manage_own`, organization's `require_group_manager`); it views changes,
# assets and CMDB. The service desk manager keeps every desk record and no settings.
TEAM_LEAD = "team_lead"
# Assets, CMDB, software licences and discovery results, in full; technicians view assets.
ASSET_MANAGER = "asset_manager"
# Change and release lifecycles: lanes A (WP-045) and C (WP-058) declare their permissions'
# defaults for these keys in their modules. CAB membership stays per board.
CHANGE_MANAGER = "change_manager"
RELEASE_MANAGER = "release_manager"
# Purchases and contracts (WP-054 declares its permissions for this key).
PURCHASE_MANAGER = "purchase_manager"
# D-254 point 6: raises purchase orders and sees their prices (purchase_orders.view_costs), never
# asset or contract money; its procurement grants come from procurement's PermissionSpec defaults.
BUYER = "buyer"
# The requests of the person's own department in the portal, read-only, no technician fields.
# A department's head holds the same right by default, computed from `departments.head_id`.
DEPARTMENT_VIEWER = "department_viewer"
# WP-044c D14 (Appendix A), agreed with lane C: runs problem management. Its problems.* grants
# come from work_items' PermissionSpec defaults; identity gives the key and people's lookups.
PROBLEM_MANAGER = "problem_manager"
SYSTEM_ROLES = (
    TENANT_ADMIN,
    TECHNICIAN,
    REQUESTER,
    AUDITOR,
    SECURITY_ADMIN,
    KNOWLEDGE_MANAGER,
    SERVICE_DESK_MANAGER,
    SITE_ADMIN,
    REPORT_VIEWER,
    TEAM_LEAD,
    ASSET_MANAGER,
    CHANGE_MANAGER,
    RELEASE_MANAGER,
    PURCHASE_MANAGER,
    BUYER,
    DEPARTMENT_VIEWER,
    PROBLEM_MANAGER,
)

ALL = ALL_SCOPES
OWN_ONLY: tuple[Scope, ...] = ("own",)
NOT_OWN: tuple[Scope, ...] = ("all", "site", "group")

# identity_access's own permissions (registered through its ModuleSpec).
IDENTITY_PERMISSIONS: tuple[PermissionSpec, ...] = (
    PermissionSpec("users.view", scopes=ALL),
    PermissionSpec("users.manage"),
    # PRT-032 (D-143): preview the portal as a person; tenant admins only by default.
    PermissionSpec("users.preview"),
    PermissionSpec("roles.view"),
    PermissionSpec("roles.manage"),
    PermissionSpec("profile.edit", scopes=OWN_ONLY),
    # Sign-in and security settings: SSO, sessions, people creation (WP-039, D-089 D7).
    PermissionSpec("identity.manage"),
    # The sign-in log (REQ-AUD-015; WP-057 S1a): addresses and devices are personal data, so
    # its own right (lane B). No built-in role but the tenant admin holds it; grantable to custom
    # roles (the coordinator, as D-164's cost-rate rights). Every read of it is audited.
    PermissionSpec("identity.view_sign_ins"),
    # API keys for service identities and every key of the tenant (WP-041, D-128). The key
    # screens are for the browser only: no key ever reaches them, whatever its scopes.
    PermissionSpec("api_keys.manage"),
    # A person's cost per hour (REQ-INC-068, for worklog costs): money, so no built-in role but
    # the tenant admin holds them (no defaults). Names pending Haider's naming (PROGRESS.md).
    PermissionSpec("users.view_cost_rates"),
    PermissionSpec("users.manage_cost_rates"),
    # GDPR (D-171, ADR-052): erasing a person (two admins: one requests, another approves) and
    # exporting their data (the export job comes with S3). No built-in role but the tenant
    # admin holds them (no defaults); a custom role may, with a warning in the role editor.
    PermissionSpec("people.erase"),
    PermissionSpec("people.export"),
)

# Reserved for the ITSM modules of Stage 1+ (each moves its entries into its ModuleSpec).
RESERVED_PERMISSIONS: tuple[PermissionSpec, ...] = (
    # requests.* (service requests), problems.* (WP-044a), releases.* (WP-058a) and changes.*
    # (WP-045a: the same key names, so saved grants need no mapping) moved to work_items'
    # ModuleSpec (lane B reviews; 0077 and 0091 map saved manage grants to the engine's
    # actions), and assets.* to the assets module (WP-049a); the system-role grants below still
    # name them, unchanged. cmdb.view and cmdb.manage moved to the cmdb module (WP-053 S1).
)

# The technician and requester system roles, as (permission, scope), for the permissions of this
# module and the reserved ones. Built modules add theirs with PermissionSpec.defaults. The tenant
# admin holds every catalogue permission at its broadest scope (computed, so modules are included).
SYSTEM_ROLE_GRANTS: Mapping[str, tuple[tuple[str, Scope], ...]] = MappingProxyType(
    {
        TECHNICIAN: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("sites.view", "all"),
            ("groups.view", "all"),
            ("requests.view", "all"),
            ("requests.create", "all"),
            ("requests.edit", "all"),
            ("requests.assign", "all"),
            ("requests.close", "all"),
            ("changes.view", "all"),
            ("changes.create", "all"),
            ("releases.view", "all"),
            ("assets.view", "all"),
            # D-153, D-157: no assets.manage. A technician changes only an asset linked to its
            # own ticket still being worked and held by that ticket's requester or department,
            # and then only its state, location, notes and fitted components: the assets
            # module's narrower write (assets/service/ticket_access.py), not a grant here.
            # Full management is the asset manager's.
            ("cmdb.view", "all"),
        ),
        REQUESTER: (
            ("profile.edit", "own"),
            ("requests.view", "own"),
            ("requests.create", "all"),
            ("requests.close", "own"),
        ),
        AUDITOR: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("roles.view", "all"),
            ("sites.view", "all"),
            ("groups.view", "all"),
        ),
        SECURITY_ADMIN: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("roles.view", "all"),
            ("identity.manage", "all"),
            ("api_keys.manage", "all"),
        ),
        KNOWLEDGE_MANAGER: (("profile.edit", "own"),),
        # WP-042 (REQ-ADM-018), agreed with lanes A and B. Identity's own and the reserved
        # grants only; each module declares the rest in its PermissionSpec defaults.
        # Runs the service desk. No settings.manage (lane B): config.service_desk once the
        # per-area configure rights exist; identity, security and API keys stay identity.manage.
        SERVICE_DESK_MANAGER: (
            ("profile.edit", "own"),
            ("requests.view", "all"),
            ("requests.create", "all"),
            ("requests.edit", "all"),
            ("requests.assign", "all"),
            ("requests.close", "all"),
            ("users.view", "all"),
            ("sites.view", "all"),
            ("groups.view", "all"),
        ),
        # One site's administrator (people view only: users.manage has no site scope yet).
        SITE_ADMIN: (
            ("profile.edit", "own"),
            ("requests.view", "site"),
            ("requests.edit", "site"),
            ("requests.assign", "site"),
            ("requests.close", "site"),
            ("users.view", "site"),
            ("assets.view", "site"),
            ("assets.manage", "site"),
            ("sites.view", "all"),
        ),
        # Reads incidents, requests and their reports, read-only (lane B: reports apply the
        # viewer's own scope, so without view rights they would be empty).
        REPORT_VIEWER: (("profile.edit", "own"), ("requests.view", "all")),
        # Its record rights come from the technician's (see _INHERITS); these are its own.
        TEAM_LEAD: (("profile.edit", "own"),),
        ASSET_MANAGER: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("sites.view", "all"),
            ("groups.view", "all"),
            ("assets.view", "all"),
            ("assets.manage", "all"),
            ("cmdb.view", "all"),
            ("cmdb.manage", "all"),
        ),
        CHANGE_MANAGER: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("sites.view", "all"),
            ("groups.view", "all"),
            ("changes.view", "all"),
            ("changes.create", "all"),
            ("changes.approve", "all"),
            # #327 (Haider, 2026-11-10): the change advisory boards and the emergency override
            # (D-144) are the change manager's and the administrators' only.
            ("changes.manage_boards", "all"),
            ("changes.emergency_override", "all"),
            # WP-045c (the coordinator, 2026-11-11): change windows and the freeze override.
            ("changes.manage_windows", "all"),
            ("changes.override_freeze", "all"),
            ("cmdb.view", "all"),
        ),
        RELEASE_MANAGER: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("groups.view", "all"),
            ("releases.view", "all"),
            ("changes.view", "all"),
        ),
        PURCHASE_MANAGER: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("sites.view", "all"),
            ("assets.view", "all"),
        ),
        # D-254: finds the people and sites an order names; its purchasing rights are procurement's.
        BUYER: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("sites.view", "all"),
        ),
        # work_items gives it `work_items.view_department` (PermissionSpec.defaults).
        DEPARTMENT_VIEWER: (("profile.edit", "own"),),
        # Problem management (WP-044c D14): finds the people and groups problems go to.
        PROBLEM_MANAGER: (
            ("profile.edit", "own"),
            ("users.view", "all"),
            ("sites.view", "all"),
            ("groups.view", "all"),
        ),
    }
)

# A role that starts from another's computed grants (D-153): the team lead works what a
# technician works, but only its groups' records (the tenant's "technicians see all" answer never
# widens it), and views assets and changes without changing them. Then its own grants apply.
_INHERITS: Mapping[str, tuple[str, frozenset[str]]] = MappingProxyType(
    # Raising a change stays anywhere, like a technician (option a; lane A's #342 review).
    {TEAM_LEAD: (TECHNICIAN, frozenset({"assets.manage"}))}
)
# The desk's record families a team lead works only in its groups (D-152): an inherited `all`
# becomes `group`. Creating stays anywhere (a new record lands in a group by its own rules), and
# approving stays with the approvals a person is asked for.
_GROUP_RECORDS = ("incidents.", "requests.", "problems.")
_ANY_GROUP = frozenset({"create", "approve"})


def _group_capped(key: str, scope: Scope) -> Scope:
    action = key.rsplit(".", 1)[-1]
    if scope == "all" and key.startswith(_GROUP_RECORDS) and action not in _ANY_GROUP:
        return "group"
    return scope


class CatalogueError(RuntimeError):
    """A module declares an invalid or duplicate permission (a programming error)."""


@dataclass(frozen=True)
class Catalogue:
    """Every permission of the running app, by key."""

    permissions: Mapping[str, PermissionSpec]

    @classmethod
    def build(cls, specs: Iterable[PermissionSpec], known_features: frozenset[str]) -> "Catalogue":
        """Validate and index; fails at startup for bad keys, scopes, features or duplicates."""
        found: dict[str, PermissionSpec] = {}
        for spec in specs:
            if not PERMISSION_KEY.fullmatch(spec.key):
                msg = f"permission {spec.key!r} must be 'module.action' in lowercase"
                raise CatalogueError(msg)
            if spec.key in found:
                msg = f"permission {spec.key!r} is declared twice"
                raise CatalogueError(msg)
            if not spec.scopes or not set(spec.scopes) <= set(ALL_SCOPES):
                msg = f"permission {spec.key!r} has invalid scopes {spec.scopes!r}"
                raise CatalogueError(msg)
            if spec.feature is not None and spec.feature not in known_features:
                msg = f"permission {spec.key!r} names unknown feature {spec.feature!r}"
                raise CatalogueError(msg)
            found[spec.key] = spec
        declared = [(r, spec.key, s) for spec in found.values() for r, s in spec.defaults]
        listed = [(r, key, s) for r, grants in SYSTEM_ROLE_GRANTS.items() for key, s in grants]
        for role, key, scope in listed + declared:
            if role not in SYSTEM_ROLE_GRANTS:
                msg = f"permission {key!r} gives a default to unknown system role {role!r}"
                raise CatalogueError(msg)
            if key not in found or scope not in found[key].scopes:
                msg = f"system role {role!r} grants {key!r} at {scope!r}, not in the catalogue"
                raise CatalogueError(msg)
        return cls(MappingProxyType(dict(sorted(found.items()))))

    def get(self, key: str) -> PermissionSpec | None:
        """A permission by key."""
        return self.permissions.get(key)

    def system_grants(
        self, role: str, *, technician_scope: Scope = "group"
    ) -> tuple[tuple[str, Scope], ...]:
        """(permission, scope) pairs of a system role; the admin gets everything, broadest.

        `technician_scope` is the tenant's answer to the first-run question (D-052, D-073):
        "all" widens the technician defaults that modules declare at `group` (records' view and
        work) to `all`, where the permission allows it.
        """
        if role == TENANT_ADMIN:
            return tuple((key, spec.scopes[0]) for key, spec in self.permissions.items())
        declared = tuple(
            (key, _widened(spec, role, scope, technician_scope))
            for key, spec in self.permissions.items()
            for granted_to, scope in spec.defaults
            if granted_to == role
        )
        own = SYSTEM_ROLE_GRANTS.get(role, ()) + declared
        if role not in _INHERITS:
            return own
        parent, left_out = _INHERITS[role]
        inherited: list[tuple[str, Scope]] = []
        for key, scope in self.system_grants(parent, technician_scope="group"):
            capped = _group_capped(key, scope)
            # Left out, or a record right with no group scope to narrow to: not inherited.
            if key in left_out or capped not in self.permissions[key].scopes:
                continue
            inherited.append((key, capped))
        # Each (permission, scope) once. Scopes are not merged: group and own reach different
        # records, and only `all` covers the others.
        return tuple(dict.fromkeys((*inherited, *own)))


def _widened(spec: PermissionSpec, role: str, scope: Scope, technician_scope: Scope) -> Scope:
    if role == TECHNICIAN and scope == "group" and technician_scope in spec.scopes:
        return technician_scope
    return scope


def covers(held: Scope, wanted: Scope) -> bool:
    """Whether holding `held` includes everything `wanted` reaches (only `all` covers others)."""
    return held in {wanted, "all"}


def broadest(scopes: Iterable[Scope]) -> Scope:
    """The widest-reaching of several scopes, for display (site wins a site/group tie)."""
    return max(scopes, key=lambda scope: (SCOPE_RANK[scope], scope == "site"))
