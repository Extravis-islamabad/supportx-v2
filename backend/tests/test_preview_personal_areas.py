"""A preview never shows the person's private things (PRT-032, lane B's condition 5).

Each personal area still names real routes (a renamed route would silently leave the list), and
the matcher takes prefixes and one-segment wildcards, nothing more.
"""

import pytest

from app.modules.identity_access.service.previews import PERSONAL_AREAS, personal
from tooling import route_permissions


def _templates() -> set[str]:
    app = route_permissions.build_app()
    return {path for _, path, _, _ in route_permissions.api_routes(app)}


def test_every_personal_area_names_real_routes() -> None:
    templates = _templates()
    stale = [
        area
        for area in PERSONAL_AREAS
        if not any(personal(t) and _under(t, area) for t in templates)
    ]
    assert stale == [], f"personal areas naming no route: {stale}"


def _under(template: str, area: str) -> bool:
    parts = template.removeprefix("/api/v1").strip("/").split("/")
    wanted = area.strip("/").split("/")
    return len(parts) >= len(wanted) and all(
        w in ("*", p) for w, p in zip(wanted, parts, strict=False)
    )


@pytest.mark.parametrize(
    ("template", "hidden"),
    [
        ("/account/profile", True),
        ("/notifications", True),
        ("/notifications/{notification_id}", True),
        ("/incidents/saved-views", True),
        ("/service-requests/saved-views/{view_id}", True),
        ("/drafts/{draft_id}", True),
        ("/api/v1/my-reminders", True),  # the tooling's templates carry the prefix
        ("/catalog/items", False),
        ("/portal/summary", False),
        ("/accounts", False),  # a prefix is a whole segment
        ("/saved-views", False),  # the wildcard needs its segment
    ],
)
def test_the_matcher(template: str, hidden: bool) -> None:
    assert personal(template) is hidden
