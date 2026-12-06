"""The projection port (ADR-056): registry, and that internal scope columns are never offered."""

from collections.abc import Iterator, Mapping
from typing import Any

import pytest
from sqlalchemy import ColumnElement, FromClause, column, table, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.api.filters import FieldType
from app.shared.reporting import (
    DuplicateProjectionError,
    ProjectionField,
    ReportingSource,
    UnknownProjectionError,
    offered,
    projection_for,
    register_projection,
    registered_projections,
    unregister_projection,
)

SITE = table("rpt_organization_site", column("id"), column("name"), column("region_id"))


class _Sites:
    name = "test.site"
    key = "id"

    @property
    def view(self) -> FromClause:
        return SITE

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        return {
            "name": ProjectionField("name", FieldType.STRING, "field.name"),
            "region": ProjectionField("region_id", FieldType.UUID, "field.region", internal=True),
        }

    async def visible_fields(self, session: AsyncSession, subject: Any) -> frozenset[str]:  # noqa: ANN401, ARG002 - test subject; the fake ignores both
        return frozenset({"name", "region"})

    async def visible_rows(self, session: AsyncSession, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401, ARG002 - test subject; the fake ignores both
        return true()


@pytest.fixture
def sites() -> Iterator[_Sites]:
    projection = _Sites()
    register_projection(projection)
    yield projection
    unregister_projection(projection.name)


def test_a_registered_projection_is_found_and_then_gone(sites: _Sites) -> None:
    assert projection_for("test.site") is sites
    assert "test.site" in registered_projections()
    unregister_projection("test.site")
    with pytest.raises(UnknownProjectionError):
        projection_for("test.site")


def test_an_internal_scope_column_is_never_offered_even_when_visible(sites: _Sites) -> None:
    assert set(offered(sites, frozenset({"name", "region"}))) == {"name"}


def test_a_field_the_viewer_may_not_see_is_not_offered(sites: _Sites) -> None:
    assert offered(sites, frozenset()) == {}


def test_a_source_relates_to_nothing_by_default() -> None:
    assert ReportingSource.__dataclass_fields__["relations"].default == ()


def test_another_projection_under_a_taken_name_is_refused(sites: _Sites) -> None:
    register_projection(sites)  # the same object again: harmless
    with pytest.raises(DuplicateProjectionError):
        register_projection(_Sites())
    assert projection_for("test.site") is sites
