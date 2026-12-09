"""A person's fields the viewer may not see are named, never shown as empty (QA P1-20)."""

from app.modules.identity_access.api.routes import withheld_fields


class Viewer:
    def __init__(self, *held: str) -> None:
        self._held = set(held)

    def holds(self, permission: str) -> bool:
        return permission in self._held


def test_a_viewer_without_users_manage_is_told_the_last_sign_in_is_withheld() -> None:
    data = {"last_login_at": None, "display_name": "Nadia"}
    assert "last_login_at" in withheld_fields(Viewer(), data)  # type: ignore[arg-type]  # a stand-in subject
    assert "display_name" not in withheld_fields(Viewer(), data)  # type: ignore[arg-type]


def test_an_admin_sees_it_so_nothing_is_withheld() -> None:
    data = {"last_login_at": None}
    assert withheld_fields(Viewer("users.manage"), data) == []  # type: ignore[arg-type]
