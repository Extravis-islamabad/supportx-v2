"""Routing, local only and fallback (REQ-AI-011, 012, 016; WP-059a S1). Pure, no I/O."""

import uuid
from dataclasses import replace

import pytest

from app.modules.ai.domain.routing import (
    LOCAL_PROVIDER_ID,
    Fault,
    Health,
    NoRoute,
    Policy,
    ProviderSpec,
    ProviderType,
    RouteProblem,
    RouteSpec,
    Target,
    fault_of_status,
    next_target,
    plan_call,
    route_problems,
)

CLOUD_ID = uuid.UUID("0190c0de-0000-7000-8000-000000000001")
LOCAL = ProviderSpec(
    LOCAL_PROVIDER_ID,
    ProviderType.LOCAL,
    frozenset({"qwen3-4b-q4"}),
    Health.READY,
    terms_confirmed=False,
)
CLOUD = ProviderSpec(
    CLOUD_ID,
    ProviderType.ANTHROPIC,
    frozenset({"claude-x-2026-01"}),
    Health.READY,
    terms_confirmed=True,
)
PROVIDERS = {p.id: p for p in (LOCAL, CLOUD)}
OPEN = Policy(local_only=False, cloud_allowed=True)
LOCAL_T = Target(LOCAL_PROVIDER_ID, "qwen3-4b-q4")
CLOUD_T = Target(CLOUD_ID, "claude-x-2026-01")


def test_without_any_route_the_built_in_local_model_serves() -> None:
    plan = plan_call("reply_draft", [], PROVIDERS, OPEN, local_model="qwen3-4b-q4")
    assert plan.primary == LOCAL_T
    assert plan.fallback is None
    assert not plan.from_route


def test_a_feature_route_overrides_the_default_and_keeps_it_when_the_default_changes() -> None:
    default = RouteSpec(None, LOCAL_T)
    override = RouteSpec("reply_draft", CLOUD_T, LOCAL_T)
    routes = [default, override]
    assert plan_call("reply_draft", routes, PROVIDERS, OPEN, local_model="m").primary == CLOUD_T
    assert plan_call("text_improve", routes, PROVIDERS, OPEN, local_model="m").primary == LOCAL_T
    moved = [RouteSpec(None, CLOUD_T), override]
    assert plan_call("text_improve", moved, PROVIDERS, OPEN, local_model="m").primary == CLOUD_T
    assert plan_call("reply_draft", moved, PROVIDERS, OPEN, local_model="m").primary == CLOUD_T


@pytest.mark.parametrize(
    "policy",
    [Policy(local_only=True, cloud_allowed=True), Policy(local_only=False, cloud_allowed=False)],
)
def test_local_only_refuses_saving_a_cloud_route_and_drops_a_saved_one(policy: Policy) -> None:
    route = RouteSpec("reply_draft", CLOUD_T, LOCAL_T)
    assert route_problems(route, PROVIDERS, policy) == [RouteProblem("primary", "ai_local_only")]
    plan = plan_call("reply_draft", [route], PROVIDERS, policy, local_model="m")
    assert plan.primary == LOCAL_T  # the saved cloud primary never serves
    assert plan.fallback is None
    with pytest.raises(NoRoute) as refused:
        plan_call("reply_draft", [RouteSpec(None, CLOUD_T)], PROVIDERS, policy, local_model="m")
    assert refused.value.code == "ai_local_only"


def test_a_cloud_route_needs_confirmed_terms_and_an_allowed_model() -> None:
    unconfirmed = {**PROVIDERS, CLOUD_ID: replace(CLOUD, terms_confirmed=False)}
    route = RouteSpec(None, Target(CLOUD_ID, "not-on-the-list"))
    assert route_problems(route, unconfirmed, OPEN) == [
        RouteProblem("primary", "ai_provider_terms_unconfirmed"),
        RouteProblem("primary.model", "ai_model_not_allowed"),
    ]
    with pytest.raises(NoRoute) as refused:
        plan_call("x", [RouteSpec(None, CLOUD_T)], unconfirmed, OPEN, local_model="m")
    assert refused.value.code == "ai_route_unusable"


def test_route_problems_name_an_unknown_provider_and_a_fallback_equal_to_the_primary() -> None:
    ghost = Target(uuid.uuid4(), "m")
    assert route_problems(RouteSpec(None, ghost), PROVIDERS, OPEN) == [
        RouteProblem("primary", "ai_provider_unknown")
    ]
    assert route_problems(RouteSpec(None, LOCAL_T, LOCAL_T), PROVIDERS, OPEN) == [
        RouteProblem("fallback", "ai_route_fallback_same")
    ]
    assert route_problems(RouteSpec(None, CLOUD_T, LOCAL_T), PROVIDERS, OPEN) == []


def test_a_retryable_fault_retries_once_then_falls_back_then_gives_up() -> None:
    plan = plan_call("x", [RouteSpec(None, CLOUD_T, LOCAL_T)], PROVIDERS, OPEN, local_model="m")
    assert next_target(plan, []) == CLOUD_T
    assert next_target(plan, [(CLOUD_T, Fault.TIMEOUT)]) == CLOUD_T
    assert next_target(plan, [(CLOUD_T, Fault.TIMEOUT), (CLOUD_T, Fault.UNAVAILABLE)]) == LOCAL_T
    done = [(CLOUD_T, Fault.TIMEOUT), (CLOUD_T, Fault.TIMEOUT), (LOCAL_T, Fault.TIMEOUT)]
    assert next_target(plan, done) is None


@pytest.mark.parametrize("fault", [Fault.AUTH, Fault.REFUSED])
def test_a_fault_the_same_request_would_repeat_goes_straight_to_the_fallback(fault: Fault) -> None:
    plan = plan_call("x", [RouteSpec(None, CLOUD_T, LOCAL_T)], PROVIDERS, OPEN, local_model="m")
    assert next_target(plan, [(CLOUD_T, fault)]) == LOCAL_T
    alone = plan_call("x", [RouteSpec(None, CLOUD_T)], PROVIDERS, OPEN, local_model="m")
    assert next_target(alone, [(CLOUD_T, fault)]) is None


@pytest.mark.parametrize(
    ("status", "fault"),
    [
        (None, Fault.UNAVAILABLE),
        (500, Fault.UNAVAILABLE),
        (503, Fault.UNAVAILABLE),
        (504, Fault.TIMEOUT),
        (408, Fault.TIMEOUT),
        (429, Fault.RATE_LIMITED),
        (401, Fault.AUTH),
        (403, Fault.AUTH),
        (400, Fault.REFUSED),
        (404, Fault.REFUSED),
    ],
)
def test_a_provider_status_becomes_a_fault(status: int | None, fault: Fault) -> None:
    assert fault_of_status(status) is fault
