"""Licence compliance rules (WP-065 L5; REQ-SAM-015). Pure, no I/O."""

from app.modules.assets.domain.compliance import Status, add_uses, site_allowed, standing


def test_five_installed_three_allowed_is_under_licensed_by_two() -> None:
    """REQ-SAM-015 AC1."""
    found = standing(5, 3)
    assert (found.status, found.gap) == (Status.UNDER, 2)


def test_compliant_over_licensed_and_unlimited() -> None:
    assert (standing(3, 3).status, standing(3, 3).gap) == (Status.COMPLIANT, 0)
    assert (standing(2, 5).status, standing(2, 5).gap) == (Status.OVER, 3)
    assert (standing(9_999, None).status, standing(9_999, None).gap) == (Status.COMPLIANT, 0)
    assert (standing(0, 0).status, standing(0, 0).gap) == (Status.COMPLIANT, 0)


def test_unlimited_anywhere_makes_the_sum_unlimited() -> None:
    assert add_uses(3, 4) == 7
    assert add_uses(3, None) is None
    assert add_uses(None, 4) is None


def test_a_site_counts_its_own_licences_and_the_organisations() -> None:
    """REQ-SAM-015 AC3: org-wide licences count for every site; a site's only for itself."""
    assert site_allowed(2, 5) == 7
    assert site_allowed(0, 5) == 5  # a site with no licence of its own still has the org's
    assert site_allowed(2, None) is None
