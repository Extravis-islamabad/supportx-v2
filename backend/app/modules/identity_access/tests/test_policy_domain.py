"""Policy domain without I/O: catalogue, system-role matrix, scopes, rules, delegation (WP-016)."""

import uuid
from dataclasses import replace
from types import MappingProxyType

import pytest

from app.core.authorization import PermissionSpec, Scope
from app.modules.identity_access.domain.mfa import default_mode
from app.modules.identity_access.domain.permissions import (
    IDENTITY_PERMISSIONS,
    KNOWLEDGE_MANAGER,
    RESERVED_PERMISSIONS,
    SYSTEM_ROLES,
    Catalogue,
    CatalogueError,
    covers,
)
from app.modules.identity_access.domain.policy import (
    STAGE_ACCESS,
    AccessRule,
    Grant,
    RecordFacts,
    Subject,
    can_delegate,
    compile_subject,
    decide,
    matches,
    may_preview,
    meets,
)

ORG = (
    PermissionSpec("sites.view"),
    PermissionSpec("sites.manage"),
    PermissionSpec("groups.view"),
    PermissionSpec("groups.manage"),
    PermissionSpec("settings.manage"),
    PermissionSpec("licence.manage"),
)
# requests.* came from identity's reserved list until work_items offered them (WP-030): the
# service request type's five keys, as work_items declares them, stand in here.
_ALL: tuple[Scope, ...] = ("all", "site", "group", "own")
REQUESTS = (
    PermissionSpec("requests.view", "service_request", _ALL),
    PermissionSpec("requests.create", "service_request"),
    PermissionSpec("requests.edit", "service_request", _ALL),
    PermissionSpec("requests.assign", "service_request", ("all", "site", "group")),
    PermissionSpec("requests.close", "service_request", _ALL),
)
# The assets keys as the assets module declares them (WP-049a).
ASSETS = (
    PermissionSpec("assets.view", "assets", _ALL),
    PermissionSpec("assets.manage", "assets", ("all", "site", "group")),
    # WP-049b s2: money (costs, depreciation, book value): asset managers and admins only.
    PermissionSpec("assets.view_financials", "assets", defaults=(("asset_manager", "all"),)),
)
# cmdb.view and cmdb.manage moved to the cmdb module (WP-053 S1), keys unchanged; view gains
# `own` (D-172).
CMDB = (
    PermissionSpec("cmdb.view", "cmdb", _ALL),
    PermissionSpec("cmdb.manage", "cmdb"),
)
# releases.* moved to work_items too (WP-058a); identity's technician grant still names view.
RELEASES = (PermissionSpec("releases.view", "release", _ALL),)
# changes.* likewise (WP-045a): identity's technician grants still name view and create.
CHANGES = (
    PermissionSpec("changes.view", "change", _ALL),
    PermissionSpec("changes.create", "change"),
    PermissionSpec("changes.approve", "change", ("all", "site", "group")),
    # #327 (lane A's work_items, same scopes): boards and the emergency override (D-144).
    PermissionSpec("changes.manage_boards", "change", ("all",)),
    PermissionSpec("changes.manage_windows", "change", ("all",)),
    PermissionSpec("changes.override_freeze", "change", ("all", "site", "group")),
    PermissionSpec("changes.emergency_override", "change", ("all", "site", "group")),
)
FEATURES = frozenset(
    {"incident", "service_request", "problem", "change", "release", "assets", "cmdb", "knowledge"}
)
CATALOGUE = Catalogue.build(
    [
        *IDENTITY_PERMISSIONS,
        *RESERVED_PERMISSIONS,
        *REQUESTS,
        *RELEASES,
        *CHANGES,
        *ASSETS,
        *CMDB,
        *ORG,
    ],
    FEATURES,
)
TENANT, ME, OTHER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
SITE, GROUP = uuid.uuid4(), uuid.uuid4()


def subject_for(*roles: str, features: frozenset[str] = FEATURES, **extra: object) -> Subject:
    grants = [(p, Grant(s)) for role in roles for p, s in CATALOGUE.system_grants(role)]
    return compile_subject(
        tenant_id=TENANT,
        user_id=ME,
        role_keys=roles,
        grants=grants,
        catalogue=CATALOGUE,
        entitled_features=features,
        is_tenant_admin="tenant_admin" in roles,
        **extra,  # type: ignore[arg-type]  # site_ids / group_ids in tests
    )


# --- the system-role matrix ----------------------------------------------------------------------

MATRIX = {
    #                      admin  tech   requester
    "users.view": (True, True, False),
    "users.manage": (True, False, False),
    "roles.view": (True, False, False),
    "roles.manage": (True, False, False),
    "profile.edit": (True, True, True),
    "settings.manage": (True, False, False),
    "licence.manage": (True, False, False),
    "requests.view": (True, True, True),
    "requests.create": (True, True, True),
    "requests.assign": (True, True, False),
    "changes.approve": (True, False, False),
    # D-153: a technician only views assets until records link them (problems.*: work_items).
    "assets.manage": (True, False, False),
    "assets.view": (True, True, False),
    "assets.view_financials": (True, False, False),  # WP-049b s2: the asset manager's too
    # knowledge.* moved to the knowledge module with its own defaults (D-108 (7), WP-033)
}


@pytest.mark.parametrize("permission", sorted(MATRIX))
def test_system_role_matrix(permission: str) -> None:
    expected = MATRIX[permission]
    actual = tuple(
        subject_for(role).holds(permission) for role in ("tenant_admin", "technician", "requester")
    )
    assert actual == expected


def test_only_asset_managers_and_admins_see_asset_money() -> None:
    """WP-049b s2: costs, depreciation and book value need assets.view_financials."""
    assert subject_for("asset_manager").holds("assets.view_financials")
    for role in ("technician", "requester", "team_lead", "purchase_manager", "buyer", "site_admin"):
        assert not subject_for(role).holds("assets.view_financials"), role
    assert not subject_for("asset_manager", features=frozenset()).holds("assets.view_financials")


def test_scopes_of_system_roles() -> None:
    assert subject_for("tenant_admin").broadest_scope("requests.view") == "all"
    assert subject_for("technician").broadest_scope("assets.view") == "all"
    assert subject_for("technician").broadest_scope("assets.manage") is None  # D-153
    assert subject_for("requester").broadest_scope("requests.view") == "own"
    assert subject_for("requester").broadest_scope("users.view") is None


def test_tenant_admin_gets_new_catalogue_permissions_automatically() -> None:
    bigger = Catalogue.build(
        [*CATALOGUE.permissions.values(), PermissionSpec("tickets.export")], FEATURES
    )
    assert ("tickets.export", "all") in bigger.system_grants("tenant_admin")


def test_permissions_of_features_outside_the_plan_are_never_held() -> None:
    essentials = frozenset({"incident", "service_request", "knowledge"})  # as licensing has it
    admin = subject_for("tenant_admin", features=essentials)
    assert not admin.holds("changes.approve")
    assert admin.check("changes.approve").reason == "not_entitled"
    assert admin.holds("requests.view")
    assert admin.holds("users.manage")  # core permissions need no feature
    assert subject_for("tenant_admin").check("nope.nothing").reason == "no_permission"


# --- catalogue validation -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "spec",
    [
        PermissionSpec("Users.View"),
        PermissionSpec("users"),
        PermissionSpec("users.view"),  # duplicate
        PermissionSpec("x.y", scopes=()),
        PermissionSpec("x.y", feature="teleport"),
    ],
)
def test_bad_permission_declarations_stop_startup(spec: PermissionSpec) -> None:
    with pytest.raises(CatalogueError):
        Catalogue.build([*CATALOGUE.permissions.values(), spec], FEATURES)


# --- scopes, conditions, decisions ----------------------------------------------------------------


def test_scope_coverage() -> None:
    assert covers("all", "own")
    # Own records can be outside the user's sites and groups: no covering between them.
    assert not covers("site", "own")
    assert not covers("group", "own")
    assert not covers("site", "group")
    assert not covers("own", "site")
    assert not covers("group", "all")


def custom(
    *grants: tuple[str, Grant],
    sites: frozenset[uuid.UUID] = frozenset(),
    groups: frozenset[uuid.UUID] = frozenset(),
) -> Subject:
    return compile_subject(
        tenant_id=TENANT,
        user_id=ME,
        role_keys=["custom"],
        grants=grants,
        catalogue=CATALOGUE,
        entitled_features=FEATURES,
        site_ids=sites,
        group_ids=groups,
    )


@pytest.mark.parametrize(
    ("scope", "record", "allowed"),
    [
        ("own", RecordFacts(owner_ids=frozenset({ME})), True),
        ("own", RecordFacts(owner_ids=frozenset({OTHER})), False),
        ("site", RecordFacts(site_id=SITE), True),
        ("site", RecordFacts(site_id=uuid.uuid4()), False),
        ("group", RecordFacts(group_id=GROUP), True),
        ("group", RecordFacts(group_id=None), False),
        ("all", RecordFacts(), True),
    ],
)
def test_each_scope_reaches_exactly_its_records(
    scope: Scope, record: RecordFacts, allowed: bool
) -> None:
    subject = custom(
        ("requests.view", Grant(scope)), sites=frozenset({SITE}), groups=frozenset({GROUP})
    )
    decision = decide(subject, "requests.view", record)
    assert decision.allowed is allowed
    assert decision.reason == ("allowed" if allowed else "out_of_scope")


def test_attribute_condition() -> None:
    hr_only = {"field": "category", "op": "eq", "value": "hr"}
    subject = custom(("requests.view", Grant("all", hr_only)))
    assert decide(subject, "requests.view", RecordFacts(attributes={"category": "hr"}))
    refused = decide(subject, "requests.view", RecordFacts(attributes={"category": "it"}))
    assert refused.reason == "condition_not_met"


def test_unconditioned_grant_makes_narrower_ones_redundant() -> None:
    subject = custom(
        ("requests.view", Grant("own")),
        ("requests.view", Grant("all")),
        ("requests.view", Grant("site", {"field": "category", "op": "eq", "value": "hr"})),
    )
    assert subject.grants["requests.view"] == (Grant("all"),)


def test_invalid_scopes_and_unknown_permissions_are_dropped() -> None:
    subject = custom(("profile.edit", Grant("all")), ("ghost.view", Grant("all")))
    assert subject.grants == MappingProxyType({})


@pytest.mark.parametrize(
    ("condition", "attributes", "expected"),
    [
        ({"field": "title", "op": "contains", "value": "VPN"}, {"title": "my vpn is down"}, True),
        ({"field": "title", "op": "starts_with", "value": "my"}, {"title": "My laptop"}, True),
        ({"field": "category", "op": "ne", "value": "hr"}, {"category": None}, True),
        ({"field": "category", "op": "not_in", "value": ["hr"]}, {"category": None}, True),
        ({"field": "category", "op": "in", "value": ["hr", "it"]}, {"category": "it"}, True),
        ({"field": "priority", "op": "gte", "value": 3}, {"priority": 2}, False),
        ({"field": "priority", "op": "between", "value": [1, 3]}, {"priority": 2}, True),
        ({"field": "closed_at", "op": "is_null"}, {"closed_at": None}, True),
        ({"field": "created_at", "op": "today"}, {"created_at": "2026-10-23"}, False),  # needs SQL
        (
            {
                "or": [
                    {"field": "a", "op": "eq", "value": 1},
                    {"field": "b", "op": "eq", "value": 2},
                ]
            },
            {"b": 2},
            True,
        ),
        (
            {
                "and": [
                    {"field": "a", "op": "eq", "value": 1},
                    {"field": "b", "op": "eq", "value": 2},
                ]
            },
            {"b": 2},
            False,
        ),
    ],
)
def test_in_memory_rule_semantics(
    condition: dict[str, object], attributes: dict[str, object], expected: bool
) -> None:
    assert matches(condition, attributes) is expected


# --- delegation: no privilege escalation ----------------------------------------------------------


def test_delegation_never_exceeds_what_you_hold() -> None:
    hr = {"field": "category", "op": "eq", "value": "hr"}
    manager = custom(
        ("requests.view", Grant("site")),
        ("requests.edit", Grant("all", hr)),
        ("roles.manage", Grant("all")),
    )
    assert can_delegate(manager, "requests.view", "site", None)
    assert not can_delegate(manager, "requests.view", "own", None)  # different records
    assert not can_delegate(manager, "requests.view", "all", None)
    assert not can_delegate(manager, "requests.view", "group", None)
    assert can_delegate(manager, "requests.edit", "group", hr)
    assert not can_delegate(manager, "requests.edit", "all", None)  # dropping the condition
    assert not can_delegate(manager, "users.manage", "all", None)
    assert can_delegate(subject_for("tenant_admin"), "users.manage", "all", None)


def test_subject_cache_round_trip() -> None:
    subject = custom(
        ("requests.view", Grant("site", {"field": "category", "op": "eq", "value": "hr"})),
        sites=frozenset({SITE}),
        groups=frozenset({GROUP}),
    )
    assert Subject.from_dict(subject.to_dict()) == subject


def test_role_ids_survive_the_cache_and_an_older_entry_reads_none() -> None:
    """DSH-027: a dashboard shared with a role matches by role ID (custom roles have no key)."""
    roles = frozenset({uuid.uuid4(), uuid.uuid4()})
    subject = replace(custom(("requests.view", Grant("all"))), role_ids=roles)
    assert Subject.from_dict(subject.to_dict()).role_ids == roles
    older = {k: v for k, v in subject.to_dict().items() if k != "role_ids"}
    assert Subject.from_dict(older).role_ids == frozenset()


def test_a_module_can_give_the_knowledge_manager_role_its_grants() -> None:
    """D-108, WP-033 session 2: identity owns the role's key, knowledge declares its grants."""
    knowledge = PermissionSpec(
        "knowledge.publish", scopes=("all",), defaults=((KNOWLEDGE_MANAGER, "all"),)
    )
    catalogue = Catalogue.build([*CATALOGUE.permissions.values(), knowledge], FEATURES)
    assert catalogue.get("knowledge.publish") is not None
    assert KNOWLEDGE_MANAGER in SYSTEM_ROLES
    assert default_mode(KNOWLEDGE_MANAGER) == "required"  # publishes to every requester


# --- access rules (stage access, WP-058a s3; ADR-041; REQ-REL-019) -------------------------------


def test_an_empty_access_rule_restricts_nobody() -> None:
    subject = subject_for("technician")
    assert meets(subject, None)
    assert meets(subject, AccessRule())  # all three empty: no restriction, never deny-all


def test_an_access_rule_allows_by_group_permission_or_person() -> None:
    subject = subject_for("technician", group_ids=frozenset({GROUP}))
    assert meets(subject, AccessRule(group_ids=frozenset({GROUP})))
    assert meets(subject, AccessRule(permissions=frozenset({"users.view"})))
    assert meets(subject, AccessRule(user_ids=frozenset({ME})))
    refused = meets(subject, AccessRule(group_ids=frozenset({uuid.uuid4()})))
    assert (refused.allowed, refused.reason) == (False, STAGE_ACCESS)
    # A permission the plan does not include is not held, so it never opens a stage.
    assert not meets(
        subject_for("technician", features=frozenset()),
        AccessRule(permissions=frozenset({"requests.view"})),
    )


def test_decide_is_unchanged_by_access_rules() -> None:
    """The rule narrows in authorize / authorize_stored, after the scope (lane B's review)."""
    subject = subject_for("technician", group_ids=frozenset({GROUP}))
    record = RecordFacts(group_id=GROUP)
    assert decide(subject, "users.view", record)


# --- PRT-032: who may preview whom (lane B's condition 2) -----------------------------------------


def _person(*grants: tuple[str, Grant], **kw: object) -> Subject:
    return replace(custom(*grants, **kw), user_id=OTHER)  # type: ignore[arg-type]  # sites/groups


HR = {"field": "category", "op": "eq", "value": "hr"}


def test_an_admin_with_all_previews_what_they_already_see() -> None:
    person = _person(("requests.view", Grant("own")), ("requests.create", Grant("own")))
    admin = custom(("requests.view", Grant("all")), ("requests.create", Grant("all")))
    assert may_preview(admin, person)
    assert may_preview(subject_for("tenant_admin"), person)


def test_own_and_group_scopes_reach_the_person_s_records_not_the_admin_s() -> None:
    """Scope breadth is not reach: the admin's `own` or `group` shows their records, not theirs."""
    person = _person(("requests.view", Grant("own")))
    assert not may_preview(custom(("requests.view", Grant("own"))), person)
    grouped = _person(("requests.view", Grant("group")), groups=frozenset({GROUP}))
    other_group = custom(("requests.view", Grant("group")), groups=frozenset({uuid.uuid4()}))
    same_group = custom(("requests.view", Grant("group")), groups=frozenset({GROUP, SITE}))
    assert not may_preview(other_group, grouped)
    assert may_preview(same_group, grouped)
    sited = _person(("requests.view", Grant("site")), sites=frozenset({SITE}))
    assert may_preview(custom(("requests.view", Grant("site")), sites=frozenset({SITE})), sited)
    assert not may_preview(custom(("requests.view", Grant("site"))), sited)


def test_a_condition_must_be_the_same_or_the_admin_unconditioned() -> None:
    person = _person(("requests.view", Grant("site", HR)), sites=frozenset({SITE}))
    assert may_preview(
        custom(("requests.view", Grant("site", HR)), sites=frozenset({SITE})), person
    )
    narrower = custom(("requests.view", Grant("all", HR)))
    assert not may_preview(narrower, _person(("requests.view", Grant("all"))))
    # The same condition at all reaches every record it lets the person see (lane C's note 3).
    assert may_preview(narrower, _person(("requests.view", Grant("all", HR))))
    assert may_preview(narrower, _person(("requests.view", Grant("site", HR))))


def test_a_permission_the_admin_lacks_refuses() -> None:
    person = _person(("requests.view", Grant("all")), ("assets.view", Grant("all")))
    assert not may_preview(custom(("requests.view", Grant("all"))), person)


def test_those_who_run_access_or_are_vendor_support_are_never_previewed() -> None:
    admin = subject_for("tenant_admin")
    for held in ("roles.manage", "users.manage", "identity.manage", "api_keys.manage"):
        assert not may_preview(admin, _person((held, Grant("all")))), held
    assert not may_preview(admin, replace(subject_for("tenant_admin"), user_id=OTHER))
    assert not may_preview(admin, replace(subject_for("security_admin"), user_id=OTHER))
    support = replace(_person(("requests.view", Grant("all"))), support_grant_id=uuid.uuid4())
    assert not may_preview(admin, support)
    assert not may_preview(replace(admin, support_grant_id=uuid.uuid4()), _person())
    assert not may_preview(admin, replace(admin, user_id=admin.user_id))  # never oneself
    assert not may_preview(replace(admin, person=False), _person())  # a service identity
    assert not may_preview(admin, replace(_person(), tenant_id=uuid.uuid4()))


def test_a_field_hidden_from_the_admin_but_seen_by_the_person_refuses() -> None:
    hidden = MappingProxyType({"incident": MappingProxyType({"cost": "hidden"})})
    admin = replace(custom(("requests.view", Grant("all"))), field_access=hidden)
    person = _person(("requests.view", Grant("own")))
    assert not may_preview(admin, person)
    assert may_preview(admin, replace(person, field_access=hidden))  # hidden for both
    masked = MappingProxyType({"incident": MappingProxyType({"cost": "masked"})})
    assert may_preview(admin, replace(person, field_access=masked))  # no value either way
    read_only = MappingProxyType({"incident": MappingProxyType({"cost": "read_only"})})
    assert may_preview(replace(admin, field_access=read_only), person)  # read-only still shows
