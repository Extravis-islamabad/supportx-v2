"""A multiple choice in a records export names each of its codes (REQ-AST-004 AC3; rule d).

A multiple-choice custom field holds a list of codes and is not groupable, so it has no
dimension. Its cell used to be the Python list of codes ("['mail', 'vpn']") for every entity.
Now each code is named by the entity's custom choice resolver (`<entity>.custom`) and the names
are joined with `join_names`, as a grouping's values are. Nothing else changes: single values,
other columns and other dimensions are named as before. No database: a fake resolver.
"""

from collections.abc import Iterator, Mapping, Sequence
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import column, select

from app.modules.analytics.service.exports import _Job
from app.modules.analytics.service.naming import Namer, join_names
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.labels import plain_label
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ReportingSource,
    register_names,
    unregister_names,
)

ENTITY = "test_multi_entity"
LABELS = {"mail": "Mail", "vpn": "VPN", "old": "Fax (retired)"}


async def _choices(
    session: Any,  # noqa: ANN401 - unused: no database here
    values: Sequence[str],
    language: str,
    field: str,
) -> Mapping[str, str]:
    del session, language
    assert field == "custom.systems"  # the column's own field, as for a single choice
    assert all(isinstance(v, str) for v in values)  # codes, never a list's text
    return {v: LABELS[v] for v in values if v in LABELS}


@pytest.fixture(autouse=True)
def resolver() -> Iterator[None]:
    register_names(f"{ENTITY}.custom", _choices)
    try:
        yield
    finally:
        unregister_names(f"{ENTITY}.custom")


def _namer() -> Namer:
    return Namer(cast("Any", None), ENTITY, "en")


def _job(namer: Namer) -> _Job:
    table: Any = column("x")  # a stand-in column: never run, only named
    fields = ResourceFields(
        name="things",
        fields={
            "custom.systems": FilterField(table, FieldType.ENUM, array=True, simple=True),
            "custom.floor": FilterField(table, FieldType.ENUM, simple=True),
            "custom.note": FilterField(table, FieldType.STRING, simple=True),
            "tags": FilterField(table, FieldType.ENUM, array=True),  # not a custom field
        },
        id_column=table,
    )
    source = ReportingSource(
        entity=ENTITY,
        rows=select(table),
        fields=fields,
        dimensions={"custom.floor": Dimension(DimensionKind.ADMIN_CODE)},
        list_path="things",
    )
    blank = cast("Any", SimpleNamespace())
    return _Job(blank, blank, blank, blank, source, namer, [], 10, {})


async def test_each_code_of_a_multiple_choice_is_named_and_joined() -> None:
    namer = _namer()
    dimension = Dimension(DimensionKind.ADMIN_CODE)
    await namer.prepare("custom.systems", dimension, [["mail", "vpn"], ["old"], None, []])
    assert namer.name("custom.systems", dimension, ["mail", "vpn"], None) == join_names(
        ["Mail", "VPN"]
    )
    assert namer.name("custom.systems", dimension, ["old"], None) == "Fax (retired)"
    not_set = plain_label("reports.not_set", "en")
    assert namer.name("custom.systems", dimension, [], None) == not_set
    unknown = plain_label("reports.unknown_value", "en")
    # A code nobody knows is "Unknown value" in its place, never the code.
    assert namer.name("custom.systems", dimension, ["mail", "gone"], None) == join_names(
        ["Mail", unknown]
    )


async def test_a_records_export_cell_of_a_multiple_choice_reads_as_names() -> None:
    namer = _namer()
    job = _job(namer)
    naming = job._naming("custom.systems")  # noqa: SLF001 - the rule under test
    assert naming == Dimension(DimensionKind.ADMIN_CODE)
    await namer.prepare("custom.systems", naming, [["vpn", "mail"]])
    cell = job._cell("custom.systems", ["vpn", "mail"])  # noqa: SLF001 - the rule under test
    assert cell == join_names(["VPN", "Mail"])
    assert "[" not in str(cell)
    assert "vpn" not in str(cell)


async def test_nothing_else_changes() -> None:
    namer = _namer()
    job = _job(namer)
    # A single choice keeps its own dimension; free text and a non-custom list have none.
    assert job._naming("custom.floor") == Dimension(DimensionKind.ADMIN_CODE)  # noqa: SLF001
    assert job._naming("custom.note") is None  # noqa: SLF001
    assert job._naming("tags") is None  # noqa: SLF001
    assert job._cell("custom.note", "As typed") == "As typed"  # noqa: SLF001
    assert job._cell("tags", None) is None  # noqa: SLF001
    # One value, not a list: named as before.
    dimension = Dimension(DimensionKind.ADMIN_CODE)
    await namer.prepare("custom.systems", dimension, ["mail"])
    assert namer.name("custom.systems", dimension, "mail", None) == "Mail"
    yes = Dimension(DimensionKind.BOOLEAN)
    assert namer.name("custom.urgent", yes, True, None) == plain_label("filter.yes", "en")  # noqa: FBT003
