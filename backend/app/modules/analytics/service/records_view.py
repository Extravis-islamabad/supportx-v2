"""The records behind a report, on screen, a page at a time (REQ-RPT-032 AC1, REQ-RPT-026).

The same compile, checks, columns and cell naming as a records export (exports.py's
record_field_names, cell_naming, named_cell), so the screen and the files never differ: the
chosen columns, else the groupings then the entity's list; D-199 never lists a protected
(anonymous) response; a field the viewer's roles withhold is refused by the compiler before any
query (ADR-047); codes and references are named in the viewer's language. Pages are read by a
keyset on the report's sort (else its groupings), then the record ID, so they are stable; the
total is exact up to the list cap (TOTAL_CAP) and says when it is more.
"""

import asyncio
import hashlib
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.errors import RateLimited, ValidationFailed
from app.core.tenancy import TenantContext
from app.modules.analytics.domain.definition import ReportDefinition
from app.modules.analytics.domain.tables import Value
from app.modules.analytics.service.cells import CellKey, cell_condition
from app.modules.analytics.service.compiler import CompiledReport, compile_report, records_of
from app.modules.analytics.service.exports import cell_naming, named_cell, record_field_names
from app.modules.analytics.service.naming import Namer, field_label
from app.modules.analytics.service.related import related_names
from app.modules.analytics.service.runner import SLOT_WAIT_SECONDS, TenantSlots
from app.shared.api.filters import FieldType
from app.shared.api.listing import (
    TOTAL_CAP,
    CursorCodec,
    CursorScope,
    SortKey,
    keyset_after,
    sort_signature,
)
from app.shared.reporting import ReportingSource

PAGE_DEFAULT = 50
PAGE_MAX = 100


@dataclass(frozen=True)
class RecordsPage:
    """One page of records: the columns, the rows (ID and named cells) and where it stands."""

    fields: list[str]
    headers: list[str]
    rows: list[tuple[str, list[Value]]]
    total: int
    total_capped: bool
    keys: list[SortKey]
    last: list[Any] | None  # the last row's sort values, for the next cursor; None: no more


def sort_keys(
    definition: ReportDefinition, compiled: CompiledReport, source: ReportingSource
) -> list[SortKey]:
    """The page order: the chosen sort, else the groupings, then the ID (stable pages)."""
    fields = source.fields.fields
    keys: list[SortKey] = []
    if definition.sort:
        for key in definition.sort:
            found = fields[key.field]
            keys.append(SortKey(key.field, found.column, found.type, key.desc))
    else:
        for group in compiled.groups:
            found = fields[group.field]
            keys.append(SortKey(group.field, found.column, found.type, descending=False))
    keys.append(SortKey("id", source.fields.id_column, FieldType.UUID, descending=False))
    return keys


def _on_screen(source: ReportingSource, namer: Namer, name: str, value: object) -> Value:
    """A cell for the screen: as an export names it, but a time keeps its zone (ISO 8601)."""
    if isinstance(value, datetime):
        return value.astimezone(namer.zone).isoformat()
    return named_cell(source, namer, name, value)


async def records_page(  # noqa: PLR0913 - the report's parts and the page, explicit
    rs: AsyncSession,
    *,
    compiled: CompiledReport,
    definition: ReportDefinition,
    source: ReportingSource,
    namer: Namer,
    custom_names: dict[str, str],
    after: Sequence[Any] | None,
    limit: int,
    cell: ColumnElement[bool] | None = None,
) -> RecordsPage:
    """Read one page in the reporting transaction `rs`; `after`: the previous page's last keys.

    The rows are the compiled report's own (records_of): narrowed as the compiler narrowed them,
    so the count, the cap and the pages never reach a record the report itself may not (DSH-040).
    """
    fields = source.fields.fields
    names = record_field_names(definition, compiled, source)
    keys = sort_keys(definition, compiled, source)
    where = compiled.where if cell is None else and_(compiled.where, cell)
    if source.small_groups is not None:
        # D-199: one row is one person's answer; protected answers are never listed.
        where = and_(where, source.small_groups.counted.is_(None))
    capped = (
        records_of(compiled)
        .where(where)
        .with_only_columns(source.fields.id_column, maintain_column_froms=True)
        .limit(TOTAL_CAP + 1)
        .subquery()
    )
    count = int(await rs.scalar(select(func.count()).select_from(capped)) or 0)
    paged = where if after is None else and_(where, keyset_after(keys, list(after)))
    found = (
        await rs.execute(
            records_of(compiled)
            .where(paged)
            .with_only_columns(
                source.fields.id_column,
                *[fields[n].column for n in names],
                *[k.column for k in keys],
                maintain_column_froms=True,
            )
            .order_by(*[k.column.desc() if k.descending else k.column.asc() for k in keys])
            .limit(limit + 1)
        )
    ).all()
    more = len(found) > limit
    found = found[:limit]
    for index, name in enumerate(names):
        dimension = cell_naming(source, name)
        if dimension is not None:
            await namer.prepare(name, dimension, [r[1 + index] for r in found])
    width = 1 + len(names)
    return RecordsPage(
        fields=names,
        headers=[field_label(n, namer.language, custom_names) for n in names],
        rows=[
            (str(r[0]), [_on_screen(source, namer, n, r[1 + i]) for i, n in enumerate(names)])
            for r in found
        ],
        total=min(count, TOTAL_CAP),
        total_capped=count > TOTAL_CAP,
        keys=keys,
        last=list(found[-1][width:]) if more else None,
    )


_QUERY_CANCELED = "57014"  # PostgreSQL: canceling statement due to statement timeout
ENDPOINT = "analytics.report_records"


@dataclass(frozen=True)
class RecordsRequest:
    """Who reads which page: the tenant, the viewer, the cursor and the page size."""

    context: TenantContext
    user_id: uuid.UUID | None
    cursor: str | None
    limit: int
    language: str
    # S4b: one key per grouping, the records behind that one cell (checked by cells.py).
    cell: tuple[CellKey, ...] | None = None


def _scope(
    request: RecordsRequest, definition: ReportDefinition, keys: list[SortKey]
) -> CursorScope:
    """A cursor is bound to this viewer, this definition and this order.

    The definition's hash is only ever an input to the cursor's HMAC, never readable in it (a
    filter may hold a sealed value; listing.py says why).
    """
    return CursorScope(
        endpoint=ENDPOINT,
        tenant_id=request.context.tenant_id,
        user_id=request.user_id,
        sort=sort_signature(keys),
        # The cell too (S4b): a cursor of one cell's records never pages another's.
        filter_fingerprint=hashlib.sha256(
            json.dumps([definition.model_dump(mode="json"), request.cell]).encode()
        ).hexdigest(),
    )


async def read_records(  # noqa: PLR0913 - the read's inputs, explicit
    session: AsyncSession,
    reporting: Database,
    definition: ReportDefinition,
    *,
    source: ReportingSource,
    request: RecordsRequest,
    codec: CursorCodec,
    zone: ZoneInfo,
    timeout_seconds: float,
    week_start: str,
    slots: TenantSlots,
) -> tuple[RecordsPage, str | None]:
    """One page of records and the next page's cursor, run as a report is (slot, time limit)."""
    now = datetime.now(zone)
    compiled = compile_report(definition, source, now=now, zone=zone.key, week_start=week_start)
    if compiled.zone is not None and compiled.zone != zone.key:  # anonymous results: the tenant's
        zone = ZoneInfo(compiled.zone)
    cell = (
        cell_condition(
            definition, source, request.cell, now=now, zone=zone.key, week_start=week_start
        )
        if request.cell is not None
        else None
    )
    keys = sort_keys(definition, compiled, source)
    scope = _scope(request, definition, keys)
    after = codec.decode(request.cursor, scope, keys) if request.cursor else None
    namer = Namer(session, source.entity, request.language, zone)
    custom_names = {
        **await namer.custom_field_names(),
        **related_names(source, request.language),  # "Requester: Name" (ADR-056)
    }
    slot = slots.of(request.context.tenant_id)
    try:
        await asyncio.wait_for(slot.acquire(), timeout=SLOT_WAIT_SECONDS)
    except TimeoutError:
        raise RateLimited(code="report_queue_full", headers={"Retry-After": "5"}) from None
    try:
        async with reporting.reporting_session(
            request.context, timeout_seconds=timeout_seconds
        ) as rs:
            page = await records_page(
                rs,
                compiled=compiled,
                definition=definition,
                source=source,
                namer=namer,
                custom_names=custom_names,
                after=after,
                limit=request.limit,
                cell=cell,
            )
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) == _QUERY_CANCELED:
            raise ValidationFailed(
                code="report_timeout", params={"seconds": int(timeout_seconds)}
            ) from None
        raise
    finally:
        slot.release()
    following = codec.encode(scope, keys, page.last) if page.last is not None else None
    return page, following
