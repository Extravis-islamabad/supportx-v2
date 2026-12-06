"""Site-first matching (REQ-SLA-007 AC1, WP-048a S1): pure domain, no I/O."""

import uuid

from app.modules.sla.domain.policy import PolicyRule, match_for_site

RIYADH = uuid.uuid4()
JEDDAH = uuid.uuid4()


def _rule(
    position: int, *, sites: tuple[uuid.UUID, ...] = (), fallback: bool = False
) -> PolicyRule:
    return PolicyRule(
        id=uuid.uuid4(),
        position=position,
        enabled=True,
        fallback=fallback,
        has_conditions=False,
        matches=lambda _record: True,
        site_ids=frozenset(sites),
    )


SITE = _rule(5, sites=(RIYADH,))
TENANT = _rule(1)
FALLBACK = _rule(99, fallback=True)
ALL = [SITE, TENANT, FALLBACK]


def test_a_site_with_its_own_policies_gets_them_first() -> None:
    assert match_for_site(ALL, {}, RIYADH, site_first=True) is SITE


def test_a_site_without_its_own_gets_the_tenant_wide_ones() -> None:
    assert match_for_site(ALL, {}, JEDDAH, site_first=True) is TENANT
    assert match_for_site(ALL, {}, None, site_first=True) is TENANT


def test_a_site_using_the_tenant_wide_ones_never_gets_its_limited_policy() -> None:
    assert match_for_site(ALL, {}, RIYADH, site_first=False) is TENANT


def test_a_site_limited_policy_never_applies_anywhere_else() -> None:
    only_site = [SITE, FALLBACK]
    assert match_for_site(only_site, {}, JEDDAH, site_first=True) is FALLBACK
