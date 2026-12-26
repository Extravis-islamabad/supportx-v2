"""D-244 link-only approval: which items may allow it (Haider 12-25), without I/O."""

from typing import Any

from app.modules.service_catalog.domain.items import (
    ApproverKind,
    LinkOnlyRefusal,
    link_only_refusals,
)

LOW_RISK: dict[str, Any] = {
    "kind": "service",
    "plan_steps": 0,
    "has_workflow": False,
    "price": None,
    "internal_cost": None,
    "option_prices": [],
    "approvers": [ApproverKind.REQUESTED_FOR_MANAGER],
}


def test_an_item_that_issues_grants_and_costs_nothing_may_allow_it() -> None:
    assert link_only_refusals(**LOW_RISK) == ()
    assert link_only_refusals(**{**LOW_RISK, "price": "0.00", "option_prices": ["0"]}) == ()


def test_each_risk_has_its_own_reason() -> None:
    cases: dict[LinkOnlyRefusal, dict[str, Any]] = {
        LinkOnlyRefusal.NOT_SERVICE: {"kind": "incident_template"},
        LinkOnlyRefusal.FULFILMENT_STEPS: {"plan_steps": 1},
        LinkOnlyRefusal.WORKFLOW: {"has_workflow": True},
        LinkOnlyRefusal.HAS_COST: {"internal_cost": "0.01"},
        LinkOnlyRefusal.APPROVERS: {"approvers": [ApproverKind.GROUP]},
    }
    for reason, change in cases.items():
        assert link_only_refusals(**{**LOW_RISK, **change}) == (reason,), reason


def test_a_priced_option_or_an_unreadable_amount_counts_as_a_cost() -> None:
    for prices in (["0", "5"], ["abc"]):
        refused = link_only_refusals(**{**LOW_RISK, "option_prices": prices})
        assert refused == (LinkOnlyRefusal.HAS_COST,), prices
    assert link_only_refusals(**{**LOW_RISK, "price": "-1"}) == (LinkOnlyRefusal.HAS_COST,)


def test_only_approvers_that_are_one_person_the_requester_doesnt_choose() -> None:
    allowed = [
        ApproverKind.PERSON,
        ApproverKind.REQUESTED_FOR_MANAGER,
        ApproverKind.MANAGER_OF_MANAGER,
        ApproverKind.DEPARTMENT_HEAD,
    ]
    assert link_only_refusals(**{**LOW_RISK, "approvers": allowed}) == ()
    for kind in set(ApproverKind) - set(allowed):
        refused = link_only_refusals(**{**LOW_RISK, "approvers": [ApproverKind.PERSON, kind]})
        assert refused == (LinkOnlyRefusal.APPROVERS,), kind
