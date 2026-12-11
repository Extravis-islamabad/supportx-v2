"""The compiled subject and the decision rules: pure Python (architecture.md §11.2; WP-016).

A *subject* is everything needed to decide for one user in one tenant, compiled once from their
role assignments, memberships and the tenant's licence, then cached:

    grants        permission -> one or more (scope, condition) grants
    site_ids      sites the user belongs to          (for `site` scope)
    group_ids     support groups the user belongs to  (for `group` scope)
    not_entitled  permissions the roles grant but the licence does not include

A decision is allowed if ANY grant of the permission matches the record: its scope reaches the
record and its attribute condition (filter DSL, optional) holds for it.
"""

import json
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Generic, TypeVar

from app.core.authorization import Scope
from app.modules.identity_access.domain import field_access as field_rules
from app.modules.identity_access.domain import resource_access as resource_rules
from app.modules.identity_access.domain.permissions import (
    ACCESS_RIGHTS,
    SCOPE_RANK,
    SECURITY_ADMIN,
    Catalogue,
    broadest,
    covers,
)

# JSON filter DSL tree (shared/api/filters.py), as stored in role_permissions.condition.
Condition = Mapping[str, Any]


@dataclass(frozen=True)
class Grant:
    """Permission held at a scope, optionally only for records matching `condition`."""

    scope: Scope
    condition: Condition | None = None


@dataclass(frozen=True)
class Decision:
    """The outcome of a check, with a machine reason (logged and returned as a problem param)."""

    allowed: bool
    reason: str

    def __bool__(self) -> bool:
        """Truthy when allowed, so `if decision:` reads naturally."""
        return self.allowed


ALLOW = Decision(allowed=True, reason="allowed")
STAGE_ACCESS = "stage_access"


@dataclass(frozen=True)
class AccessRule:
    """An extra rule a record's state puts on a permission (stage access, ADR-041, REQ-REL-019).

    Allowed if the subject is in one of the groups, holds one of the permissions, or is one of
    the people (record-role holders, resolved by the owning module). All three empty means no
    restriction: a rule can narrow who may act, never deny everyone. It narrows an allowed
    decision only, after the scope check, and never visibility (`scope_filter` ignores it).
    """

    group_ids: frozenset[uuid.UUID] = frozenset()
    permissions: frozenset[str] = frozenset()
    user_ids: frozenset[uuid.UUID] = frozenset()

    def empty(self) -> bool:
        """No restriction."""
        return not (self.group_ids or self.permissions or self.user_ids)


def meets(subject: "Subject", rule: AccessRule | None) -> Decision:
    """Whether the subject satisfies an access rule (None or empty: always)."""
    if explain_rule(subject, rule).met_by is not None:
        return ALLOW
    return Decision(allowed=False, reason=STAGE_ACCESS)


class MetBy(StrEnum):
    """How a subject meets an access rule (labels: access_rule_met.<code>; ADM-024)."""

    NO_RULE = "no_rule"
    GROUP = "group"
    PERSON = "person"
    PERMISSION = "permission"


@dataclass(frozen=True)
class RuleExplained:
    """Who an access rule lets act, and how the subject meets it (`met_by` None: it does not)."""

    allowed_groups: frozenset[uuid.UUID]
    allowed_permissions: frozenset[str]
    allowed_people: frozenset[uuid.UUID]
    met_by: MetBy | None


def explain_rule(subject: "Subject", rule: AccessRule | None) -> RuleExplained:
    """`meets`, explained: the one definition, which `meets` itself reads (ADM-024 (A))."""
    if rule is None or rule.empty():
        return RuleExplained(frozenset(), frozenset(), frozenset(), MetBy.NO_RULE)
    met_by: MetBy | None = None
    if subject.group_ids & rule.group_ids:
        met_by = MetBy.GROUP
    elif subject.user_id in rule.user_ids:
        met_by = MetBy.PERSON
    elif any(subject.holds(p) for p in rule.permissions):
        met_by = MetBy.PERMISSION
    return RuleExplained(rule.group_ids, rule.permissions, rule.user_ids, met_by)


@dataclass(frozen=True)
class Subject:
    """One user's effective permissions in one tenant."""

    tenant_id: uuid.UUID
    user_id: uuid.UUID
    role_keys: frozenset[str]
    is_tenant_admin: bool
    grants: Mapping[str, tuple[Grant, ...]]
    site_ids: frozenset[uuid.UUID] = frozenset()
    group_ids: frozenset[uuid.UUID] = frozenset()
    # Every role the person holds here, system and custom, by ID (DSH-027: a dashboard shared
    # with a role). The same roles as `role_keys` (custom roles have no key); never a vendor
    # support account's, which match no role share.
    role_ids: frozenset[uuid.UUID] = frozenset()
    not_entitled: frozenset[str] = frozenset()
    # Restricted fields, {record type: {field: mode}} (ADR-047). Cached with the subject, unlike
    # `extra`, so a rule change reaches the person's next request through the generation bump.
    field_access: field_rules.Compiled = field_rules.EMPTY
    # Fine-grained access (ADR-053): per resource (asset, ci) the rules that narrow what the
    # person's scope shows; a resource not named is not narrowed. Cached with the subject.
    resource_access: resource_rules.Compiled = resource_rules.EMPTY
    # A person (not a service identity: a workflow's or a connector's own identity). Field rules
    # refuse a person's change of a read-only field; a service identity's writes are system
    # writes (ADR-047 §8). Reads are restricted for both. A subject cached before this: a person.
    person: bool = True
    # A vendor support account (WP-057 S4c-2): the grant it acts under, which every write's audit
    # names (lane B (7)). None for everyone else.
    support_grant_id: uuid.UUID | None = None
    # People's e-mail addresses and phones withheld wherever a contact comes out (D-173): set by
    # the compile (a support grant without unmask_personal), never decided by who the actor is.
    mask_contacts: bool = False
    mask_names: bool = False  # D-180: the grant's "Mask names too" tick (0188)
    # Permissions the person holds only through access this sign-in leaves out (WP-057 S5c-1b,
    # D-188): a refusal of one says why ("from your sign-in group"). Cached with the subject.
    held_elsewhere: frozenset[str] = frozenset()
    # False only for the subject of a person who may do nothing now (deactivated, deleted, a
    # vendor account outside its grant): `_nobody` keeps their user_id, so a check that matches
    # a person by id alone (a named approver) must also ask this. A cached subject: active.
    active: bool = True
    extra: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def holds(self, permission: str) -> bool:
        """Whether the permission is held at any scope (route-level check)."""
        return permission in self.grants

    def check(self, permission: str) -> Decision:
        """Route-level decision with its reason."""
        if self.holds(permission):
            return ALLOW
        if permission in self.not_entitled:
            return Decision(allowed=False, reason="not_entitled")
        return Decision(allowed=False, reason="no_permission")

    def broadest_scope(self, permission: str) -> Scope | None:
        """The widest scope held for `permission` (None if not held)."""
        grants = self.grants.get(permission, ())
        return broadest(g.scope for g in grants) if grants else None

    # --- cache form ------------------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form for the Valkey cache."""
        return {
            "tenant_id": str(self.tenant_id),
            "user_id": str(self.user_id),
            "role_keys": sorted(self.role_keys),
            "is_tenant_admin": self.is_tenant_admin,
            "grants": {
                key: [{"scope": g.scope, "condition": g.condition} for g in grants]
                for key, grants in self.grants.items()
            },
            "site_ids": sorted(str(i) for i in self.site_ids),
            "group_ids": sorted(str(i) for i in self.group_ids),
            "role_ids": sorted(str(i) for i in self.role_ids),
            "not_entitled": sorted(self.not_entitled),
            "field_access": field_rules.to_json(self.field_access),
            "resource_access": resource_rules.to_json(self.resource_access),
            "person": self.person,
            "support_grant_id": None
            if self.support_grant_id is None
            else str(self.support_grant_id),
            "mask_contacts": self.mask_contacts,
            "mask_names": self.mask_names,
            "held_elsewhere": sorted(self.held_elsewhere),
            "active": self.active,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Subject":
        """Inverse of to_dict."""
        return cls(
            tenant_id=uuid.UUID(data["tenant_id"]),
            user_id=uuid.UUID(data["user_id"]),
            role_keys=frozenset(data["role_keys"]),
            is_tenant_admin=bool(data["is_tenant_admin"]),
            grants=MappingProxyType(
                {
                    key: tuple(Grant(g["scope"], g["condition"]) for g in grants)
                    for key, grants in data["grants"].items()
                }
            ),
            site_ids=frozenset(uuid.UUID(i) for i in data["site_ids"]),
            group_ids=frozenset(uuid.UUID(i) for i in data["group_ids"]),
            # A subject cached before DSH-027 has none: it is recompiled on its next miss.
            role_ids=frozenset(uuid.UUID(i) for i in data.get("role_ids", ())),
            not_entitled=frozenset(data["not_entitled"]),
            field_access=field_rules.from_json(data.get("field_access")),
            resource_access=resource_rules.from_json(data.get("resource_access")),
            person=bool(data.get("person", True)),
            support_grant_id=(
                None
                if data.get("support_grant_id") is None
                else uuid.UUID(data["support_grant_id"])
            ),
            mask_contacts=bool(data.get("mask_contacts", False)),
            mask_names=bool(data.get("mask_names", False)),
            held_elsewhere=frozenset(data.get("held_elsewhere", ())),
            active=bool(data.get("active", True)),
        )

    @property
    def is_vendor_support(self) -> bool:
        """A vendor support account's subject (D-173): never staff, never the tenant's voice."""
        return self.support_grant_id is not None


def compile_subject(  # noqa: PLR0913 - keyword-only inputs of the compilation
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    role_keys: Iterable[str],
    grants: Iterable[tuple[str, Grant]],
    catalogue: Catalogue,
    entitled_features: frozenset[str],
    site_ids: frozenset[uuid.UUID] = frozenset(),
    group_ids: frozenset[uuid.UUID] = frozenset(),
    role_ids: frozenset[uuid.UUID] = frozenset(),
    is_tenant_admin: bool = False,
    fields: field_rules.Compiled = field_rules.EMPTY,
    resources: resource_rules.Compiled = resource_rules.EMPTY,
    person: bool = True,
) -> Subject:
    """Merge the grants of all roles into one subject.

    Unknown permissions (a module removed) and scopes the permission does not allow are dropped;
    permissions whose licence feature is missing go to `not_entitled`. An unconditioned grant at
    a scope makes narrower or conditioned grants of the same permission redundant.
    """
    return explain_subject(
        tenant_id=tenant_id,
        user_id=user_id,
        role_keys=role_keys,
        grants=((key, grant, None) for key, grant in grants),
        catalogue=catalogue,
        entitled_features=entitled_features,
        site_ids=site_ids,
        group_ids=group_ids,
        role_ids=role_ids,
        is_tenant_admin=is_tenant_admin,
        fields=fields,
        resources=resources,
        person=person,
    ).subject


# --- why a person holds what they hold (ADM-024 (A)) ---------------------------------------------


class DropReason(StrEnum):
    """Why a role's grant is not part of the person's access (labels: access_dropped.<code>)."""

    UNKNOWN_PERMISSION = "unknown_permission"  # the permission no longer exists (module removed)
    SCOPE_NOT_ALLOWED = "scope_not_allowed"  # the permission is never granted at that scope
    NOT_LICENSED = "not_licensed"  # the tenant's licence lacks the permission's feature
    COVERED = "covered"  # another unconditioned grant of the same permission already covers it


T = TypeVar("T")


@dataclass(frozen=True)
class Explained(Generic[T]):
    """The compiled subject and, for each grant kept or dropped, where it came from.

    `T` tags where a raw grant came from (the service's origins); the subject is exactly the one
    `compile_subject` builds from the same grants, as the two share this merge.
    """

    subject: Subject
    kept: tuple[tuple[str, Grant, tuple[T, ...]], ...]
    dropped: tuple[tuple[str, Grant, tuple[T, ...], DropReason, Grant | None], ...]


def explain_subject(  # noqa: PLR0913 - keyword-only inputs of the compilation
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    role_keys: Iterable[str],
    grants: Iterable[tuple[str, Grant, T]],
    catalogue: Catalogue,
    entitled_features: frozenset[str],
    site_ids: frozenset[uuid.UUID] = frozenset(),
    group_ids: frozenset[uuid.UUID] = frozenset(),
    role_ids: frozenset[uuid.UUID] = frozenset(),
    is_tenant_admin: bool = False,
    fields: field_rules.Compiled = field_rules.EMPTY,
    resources: resource_rules.Compiled = resource_rules.EMPTY,
    person: bool = True,
) -> Explained[T]:
    """`compile_subject`, keeping each grant's origins and why any grant was dropped.

    The one merge: `compile_subject` is this without origins, so an explanation can never show a
    grant the person does not hold, nor miss one they do.
    """
    merged: dict[str, dict[tuple[str, str], Grant]] = {}
    # Keyed by the grant's canonical form: a condition is a mapping, never hashable.
    origins: dict[tuple[str, tuple[str, str]], list[T]] = {}
    refused: dict[tuple[str, tuple[str, str], DropReason], tuple[Grant, list[T]]] = {}
    not_entitled: set[str] = set()
    for key, grant, origin in grants:
        spec = catalogue.get(key)
        reason: DropReason | None = None
        if spec is None:
            reason = DropReason.UNKNOWN_PERMISSION
        elif grant.scope not in spec.scopes:
            reason = DropReason.SCOPE_NOT_ALLOWED
        elif spec.feature is not None and spec.feature not in entitled_features:
            not_entitled.add(key)
            reason = DropReason.NOT_LICENSED
        if reason is not None:
            _, listed = refused.setdefault((key, _order(grant), reason), (grant, []))
            _add(listed, origin)
            continue
        merged.setdefault(key, {})[_order(grant)] = grant
        _add(origins.setdefault((key, _order(grant)), []), origin)
    simplified = {key: _simplify(list(grants_of.values())) for key, grants_of in merged.items()}
    kept: list[tuple[str, Grant, tuple[T, ...]]] = []
    dropped: list[tuple[str, Grant, tuple[T, ...], DropReason, Grant | None]] = [
        (key, grant, tuple(listed), reason, None)
        for (key, _, reason), (grant, listed) in refused.items()
    ]
    for key, grants_of in sorted(merged.items()):
        for order, grant in sorted(grants_of.items()):
            came_from = tuple(origins[key, order])
            if grant in simplified[key]:
                kept.append((key, grant, came_from))
            else:
                cover = _cover(grant, simplified[key])
                dropped.append((key, grant, came_from, DropReason.COVERED, cover))
    subject = Subject(
        tenant_id=tenant_id,
        user_id=user_id,
        role_keys=frozenset(role_keys),
        is_tenant_admin=is_tenant_admin,
        grants=MappingProxyType(dict(sorted(simplified.items()))),
        site_ids=site_ids,
        group_ids=group_ids,
        role_ids=role_ids,
        not_entitled=frozenset(not_entitled - set(simplified)),
        field_access=fields,
        # Tenant admins are never narrowed (ADR-053 §2: setup and break-glass).
        resource_access=resource_rules.EMPTY if is_tenant_admin else resources,
        person=person,
    )
    dropped.sort(key=lambda d: (d[0], _order(d[1]), d[3]))
    return Explained(subject=subject, kept=tuple(kept), dropped=tuple(dropped))


def _add(listed: list[T], origin: T) -> None:
    if origin not in listed:
        listed.append(origin)


def _order(grant: Grant) -> tuple[str, str]:
    return (grant.scope, _canonical(grant.condition))


def _cover(grant: Grant, kept: tuple[Grant, ...]) -> Grant | None:
    """The broadest unconditioned kept grant that makes `grant` redundant."""
    covering = [
        k for k in kept if k.condition is None and k != grant and covers(k.scope, grant.scope)
    ]
    return max(covering, key=lambda k: SCOPE_RANK[k.scope], default=None)


def _canonical(condition: Condition | None) -> str:
    return json.dumps(condition, sort_keys=True)


def _simplify(grants: list[Grant]) -> tuple[Grant, ...]:
    """Drop grants another unconditioned grant of the same permission already covers."""
    unconditional = [g for g in grants if g.condition is None]
    kept = [
        g for g in grants if not any(u is not g and covers(u.scope, g.scope) for u in unconditional)
    ]
    return tuple(sorted(kept, key=lambda g: (g.scope, _canonical(g.condition))))


# --- in-memory evaluation of a single record (same semantics as the SQL compiler) ---------------


@dataclass(frozen=True)
class RecordFacts:
    """What a check needs to know about one record."""

    owner_ids: frozenset[uuid.UUID] = frozenset()
    site_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))


def in_scope(subject: Subject, scope: Scope, record: RecordFacts) -> bool:
    """Whether `scope` (held by `subject`) reaches `record`."""
    if scope == "all":
        return True
    if scope == "site":
        return record.site_id is not None and record.site_id in subject.site_ids
    if scope == "group":
        return record.group_id is not None and record.group_id in subject.group_ids
    return subject.user_id in record.owner_ids


def decide(subject: Subject, permission: str, record: RecordFacts) -> Decision:
    """Allowed if any grant's scope reaches the record and its condition holds."""
    route_level = subject.check(permission)
    if not route_level:
        return route_level
    grants = subject.grants[permission]
    reached = [g for g in grants if in_scope(subject, g.scope, record)]
    if not reached:
        return Decision(allowed=False, reason="out_of_scope")
    if any(g.condition is None or matches(g.condition, record.attributes) for g in reached):
        return ALLOW
    return Decision(allowed=False, reason="condition_not_met")


def matches(condition: Condition, attributes: Mapping[str, Any]) -> bool:
    """Evaluate a filter DSL tree against a record's attributes.

    Mirrors app/shared/api/filters.py: `contains`/`starts_with` are case-insensitive, `ne` and
    `not_in` also match NULL. Relative-date operators need the database: a condition using them
    never matches in memory (deny), so check such records with the SQL scope filter instead.
    """
    if "and" in condition:
        return all(matches(node, attributes) for node in condition["and"])
    if "or" in condition:
        return any(matches(node, attributes) for node in condition["or"])
    return _matches_condition(
        str(condition.get("op")),
        attributes.get(str(condition.get("field"))),
        condition.get("value"),
    )


def _matches_condition(op: str, value: Any, target: Any) -> bool:  # noqa: ANN401, PLR0911 - JSON values; one branch per operator
    if op == "is_null":
        return value is None
    if op == "is_not_null":
        return value is not None
    if op == "ne":
        return value is None or _norm(value) != _norm(target)
    if op == "not_in":
        return value is None or _norm(value) not in {_norm(t) for t in target or ()}
    if value is None:
        return False
    if op in {"eq", "in"}:
        wanted = [target] if op == "eq" else list(target or ())
        return _norm(value) in {_norm(t) for t in wanted}
    if op in {"contains", "starts_with"}:
        text, needle = str(value).casefold(), str(target).casefold()
        return needle in text if op == "contains" else text.startswith(needle)
    if op in {"gt", "gte", "lt", "lte", "between"}:
        return _compare(op, _norm(value), target)
    return False


def _norm(value: Any) -> Any:  # noqa: ANN401 - JSON scalar or record attribute
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def _compare(op: str, value: Any, target: Any) -> bool:  # noqa: ANN401 - comparable scalars
    try:
        if op == "between":
            low, high = (_norm(t) for t in target)
            return bool(low <= value <= high)
        target = _norm(target)
        return bool(
            {
                "gt": value > target,
                "gte": value >= target,
                "lt": value < target,
                "lte": value <= target,
            }[op]
        )
    except (TypeError, ValueError):
        return False


# PRT-032 (D-143): people an admin never previews, whatever the admin holds: those who run the
# tenant's access themselves (the rights that change who may do what, `ACCESS_RIGHTS`).
NEVER_PREVIEWED = ACCESS_RIGHTS
_UNSEEN = frozenset({field_rules.FieldMode.MASKED.value, field_rules.FieldMode.HIDDEN.value})


def _reaches(admin: Subject, person: Subject, permission: str, held: Grant) -> bool:
    """Whether the admin sees every record the person's grant shows them (PRT-032, lane B).

    Scope breadth alone is not enough: the person's `site` and `group` reach *their* units, and
    `own` reaches *their own* records. So: the admin holds it at `all` without a condition; or at
    the same site/group scope with the same condition over a superset of the person's units.
    """
    for mine in admin.grants.get(permission, ()):
        if mine.scope == "all" and (
            mine.condition is None or _canonical(mine.condition) == _canonical(held.condition)
        ):
            return True  # every record, or every record the same condition lets the person see
        if mine.scope != held.scope or _canonical(mine.condition) != _canonical(held.condition):
            continue
        if held.scope == "site" and person.site_ids <= admin.site_ids:
            return True
        if held.scope == "group" and person.group_ids <= admin.group_ids:
            return True
    return False


def _fields_seen(admin: Subject, person: Subject) -> bool:
    """No field the person sees is masked or hidden for the admin (ADR-047)."""
    for record_type, fields in admin.field_access.items():
        theirs = person.field_access.get(record_type, {})
        for name, mode in fields.items():
            if mode in _UNSEEN and theirs.get(name) not in _UNSEEN:
                return False
    return True


def _resources_seen(admin: Subject, person: Subject) -> bool:
    """The admin carries no asset or CI narrowing the person does not (ADR-053)."""
    mine = resource_rules.to_json(admin.resource_access)
    theirs = resource_rules.to_json(person.resource_access)
    return all(theirs.get(resource) == reach for resource, reach in mine.items())


def may_preview(admin: Subject, person: Subject) -> bool:
    """Whether `admin` may preview the portal as `person` (PRT-032, D-143; lane B's condition 2).

    Never across tenants, never oneself, never a vendor support account on either side, never
    someone who runs access (`NEVER_PREVIEWED`, tenant and security admins). Otherwise the admin
    must already see everything the person would: every grant reached (`_reaches`; a tenant
    admin reaches all), no field the person sees masked or hidden for the admin, and no asset or
    CI narrowing the person lacks. Checked at start and on every request (condition 3).
    """
    if admin.tenant_id != person.tenant_id or admin.user_id == person.user_id:
        return False
    if admin.is_vendor_support or person.is_vendor_support or not (admin.person and person.person):
        return False
    if person.is_tenant_admin or SECURITY_ADMIN in person.role_keys:
        return False
    if any(permission in person.grants for permission in NEVER_PREVIEWED):
        return False
    if not admin.is_tenant_admin:
        for permission, held in person.grants.items():
            if not all(_reaches(admin, person, permission, grant) for grant in held):
                return False
    return _fields_seen(admin, person) and _resources_seen(admin, person)


def can_delegate(
    subject: Subject, permission: str, scope: Scope, condition: Condition | None
) -> bool:
    """Whether `subject` may hand out `permission` at `scope` (with `condition`) to anyone.

    No privilege escalation (WP-016): a user can only grant what they hold themselves, at the
    same or a narrower scope; a conditioned grant can be passed on only with the same condition.
    Tenant admins may grant anything in the catalogue.
    """
    if subject.is_tenant_admin:
        return True
    for held in subject.grants.get(permission, ()):
        if not covers(held.scope, scope):
            continue
        if held.condition is None or _canonical(held.condition) == _canonical(condition):
            return True
    return False
