"""Explaining a person's access without I/O: one merge with the compile (ADM-024 (A))."""

import uuid

import pytest

from app.modules.identity_access.domain.policy import (
    STAGE_ACCESS,
    AccessRule,
    DropReason,
    Grant,
    MetBy,
    Subject,
    compile_subject,
    explain_rule,
    explain_subject,
    meets,
)
from app.modules.identity_access.tests.test_policy_domain import CATALOGUE
from app.modules.identity_access.tests.test_policy_domain import FEATURES as ALL_FEATURES

# The policy tests' catalogue; cmdb is not licensed here.
FEATURES = ALL_FEATURES - {"cmdb"}
TENANT, ME = uuid.uuid4(), uuid.uuid4()
ROLE_A, ROLE_B, GROUP = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
ONLY_OPEN = {"field": "state", "op": "eq", "value": "open"}

RAW = [
    ("requests.view", Grant("group"), ("role", ROLE_A)),
    ("requests.view", Grant("all"), ("role", ROLE_B)),
    ("requests.view", Grant("own", ONLY_OPEN), ("role", ROLE_A)),
    ("requests.assign", Grant("group", ONLY_OPEN), ("role", ROLE_A)),
    ("requests.assign", Grant("group", ONLY_OPEN), ("role", ROLE_B)),  # same grant, two roles
    ("requests.assign", Grant("own"), ("role", ROLE_B)),  # scope the permission never allows
    ("cmdb.view", Grant("all"), ("role", ROLE_A)),  # not licensed
    ("gone.view", Grant("all"), ("role", ROLE_B)),  # module removed
    ("users.view", Grant("all"), ("department_head", None)),
]


def _explain() -> tuple[Subject, Subject, object]:
    common = {
        "tenant_id": TENANT,
        "user_id": ME,
        "role_keys": {"a", "b"},
        "catalogue": CATALOGUE,
        "entitled_features": FEATURES,
        "group_ids": frozenset({GROUP}),
    }
    explained = explain_subject(grants=RAW, **common)  # type: ignore[arg-type]  # kwargs above
    compiled = compile_subject(grants=[(k, g) for k, g, _ in RAW], **common)  # type: ignore[arg-type]
    return explained.subject, compiled, explained


def test_the_explanation_is_the_compiled_subject() -> None:
    explained_subject, compiled, _ = _explain()
    assert explained_subject == compiled


def test_each_kept_grant_names_every_role_it_comes_from() -> None:
    _, compiled, explained = _explain()
    kept = {(k, g.scope): origins for k, g, origins in explained.kept}  # type: ignore[attr-defined]
    assert kept["requests.view", "all"] == (("role", ROLE_B),)
    assert kept["requests.assign", "group"] == (("role", ROLE_A), ("role", ROLE_B))
    assert kept["users.view", "all"] == (("department_head", None),)
    # Exactly the compiled grants, no more and no fewer.
    assert sorted((k, g.scope) for k, g, _ in explained.kept) == sorted(  # type: ignore[attr-defined]
        (k, g.scope) for k, grants in compiled.grants.items() for g in grants
    )


def test_each_dropped_grant_says_why() -> None:
    _, _, explained = _explain()
    dropped = {(k, g.scope, reason): (o, cover) for k, g, o, reason, cover in explained.dropped}  # type: ignore[attr-defined]
    assert dropped["requests.view", "group", DropReason.COVERED] == (
        (("role", ROLE_A),),
        Grant("all"),
    )
    assert dropped["requests.view", "own", DropReason.COVERED][1] == Grant("all")
    assert ("requests.assign", "own", DropReason.SCOPE_NOT_ALLOWED) in dropped
    assert ("cmdb.view", "all", DropReason.NOT_LICENSED) in dropped
    assert ("gone.view", "all", DropReason.UNKNOWN_PERMISSION) in dropped


def test_a_conditioned_grant_is_never_said_to_cover_another() -> None:
    _, _, explained = _explain()
    assert all(
        cover is None or cover.condition is None
        for _, _, _, _, cover in explained.dropped  # type: ignore[attr-defined]
    )


OTHER_GROUP, PERSON = uuid.uuid4(), uuid.uuid4()


@pytest.mark.parametrize(
    ("rule", "met_by"),
    [
        (None, MetBy.NO_RULE),
        (AccessRule(), MetBy.NO_RULE),
        (AccessRule(group_ids=frozenset({GROUP})), MetBy.GROUP),
        (AccessRule(user_ids=frozenset({ME})), MetBy.PERSON),
        (AccessRule(permissions=frozenset({"requests.view"})), MetBy.PERMISSION),
        (AccessRule(group_ids=frozenset({OTHER_GROUP}), user_ids=frozenset({PERSON})), None),
        (AccessRule(permissions=frozenset({"cmdb.view"})), None),  # not licensed: not held
    ],
)
def test_explain_rule_is_the_rule_meets_applies(
    rule: AccessRule | None, met_by: MetBy | None
) -> None:
    subject, _, _ = _explain()
    explained = explain_rule(subject, rule)
    assert explained.met_by == met_by
    decision = meets(subject, rule)
    assert decision.allowed is (met_by is not None)
    if met_by is None:
        assert decision.reason == STAGE_ACCESS
        assert rule is not None
        assert explained.allowed_groups == rule.group_ids
