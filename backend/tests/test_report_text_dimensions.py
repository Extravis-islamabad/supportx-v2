"""Only names use the TEXT dimension (ADR-056; lane B's guard on reports S6a).

A TEXT value is shown as it is, never through a label, so a code, an enum or a status using it
would reach the screen raw (rule d). Every TEXT dimension any module registers today is on this
list; a new one fails here until someone checks it is people's or things' own words.
"""

import app.main  # noqa: F401 - every module's projections, registered at import
from app.shared.reporting import DimensionKind, projection_for, registered_projections

TEXT_ALLOWED = {("identity_access.person", "name")}


def test_text_dimensions_are_only_names() -> None:
    assert "identity_access.person" in registered_projections()
    found = {
        (name, field)
        for name in registered_projections()
        for field, spec in projection_for(name).fields.items()
        if spec.dimension is not None and spec.dimension.kind == DimensionKind.TEXT
    }
    assert found <= TEXT_ALLOWED
