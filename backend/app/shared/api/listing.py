"""List endpoints: sorting, signed cursors, keyset pagination and the page envelope (WP-008).

    GET /api/v1/users?status=active&sort=-last_login_at,display_name&limit=25
    GET /api/v1/users?filter={"field":"user_type","op":"eq","value":"technician"}&cursor=<next>

Sorting: up to three allowlisted fields (`-` = descending); the record ID is always appended as
the final tie-breaker, so the order is total and pages never overlap or skip rows.

Pagination is keyset ("seek"), not OFFSET: the cursor holds the last row's sort values and ID, and
the next page is "rows after that position". Rows inserted meanwhile appear in the right place
instead of shifting every later page (architecture.md §10). NULLs sort as the largest value, as
PostgreSQL does by default.

Cursors are opaque to clients and signed (HMAC-SHA256). The signature covers the endpoint, the
tenant, the user, the sort and a fingerprint of the filter: a cursor that was tampered with, or is
reused by another tenant or user, on another endpoint, or with a different filter or sort, is
rejected with 400 `invalid_cursor`.
"""

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, tzinfo
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any, Generic, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, ColumnElement, Select, and_, false, func, literal, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import TenantSession
from app.core.errors import BadRequest, FieldError, ParamValue, ValidationFailed
from app.core.tenancy import TenantContext, resolve_tenant
from app.shared.api.filters import (
    DEFAULT_LIMITS,
    FieldType,
    FilterField,
    ResourceFields,
    compile_filter,
    compile_simple,
    parse_filter_json,
)

# Header saying a too-large page size was reduced (REQ-INT-024 AC3, docs/api/README.md).
PAGE_SIZE_CAPPED = "X-Page-Size-Capped"
MAX_SORT_FIELDS = 3
TOTAL_CAP = 10_000
RESERVED_PARAMETERS = frozenset({"filter", "sort", "limit", "cursor", "include_total"})
_CURSOR_VERSION = 1


# --- envelope ------------------------------------------------------------------------------------


ItemT = TypeVar("ItemT")


class Page(BaseModel, Generic[ItemT]):
    """Standard list response."""

    items: list[ItemT]
    next_cursor: str | None = Field(description="Pass as `cursor` for the next page.")
    has_more: bool
    estimated_total: int | None = Field(
        default=None,
        description=(
            "Only with include_total=true: matching rows, counted up to 10,000 "
            "(10,000 means 'at least')."
        ),
    )


# --- sorting -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SortKey:
    """One ORDER BY term."""

    name: str
    column: Any  # ORM column attribute; Any: SQLAlchemy generics
    type: FieldType
    descending: bool


def parse_sort(text: str | None, resource: ResourceFields) -> list[SortKey]:
    """`-created_at,display_name` → sort keys, always ending with the ID (ascending)."""
    terms = [t.strip() for t in (text or ",".join(resource.default_sort)).split(",") if t.strip()]
    if not terms or len(terms) > MAX_SORT_FIELDS:
        raise _invalid(
            at="sort",
            field_code="invalid_sort",
            problem="invalid_sort",
            params={"max_fields": MAX_SORT_FIELDS},
        )
    keys: list[SortKey] = []
    for term in terms:
        descending = term.startswith("-")
        name = term.removeprefix("-")
        spec = resource.get(name)
        if spec is None or not spec.sortable:
            raise _invalid(
                at="sort",
                field_code="unknown_sort_field",
                problem="invalid_sort",
                params={"field": name[:64]},
            )
        if any(key.name == name for key in keys):
            raise _invalid(
                at="sort",
                field_code="duplicate_sort_field",
                problem="invalid_sort",
                params={"field": name},
            )
        keys.append(SortKey(name, spec.column, spec.type, descending))
    keys.append(SortKey("id", resource.id_column, FieldType.UUID, descending=False))
    return keys


def order_by(keys: Sequence[SortKey]) -> list[Any]:
    """ORDER BY terms (NULLs largest: last ascending, first descending)."""
    return [
        key.column.desc().nulls_first() if key.descending else key.column.asc().nulls_last()
        for key in keys
    ]


def sort_signature(keys: Sequence[SortKey]) -> str:
    """Canonical text of a sort, bound into cursors."""
    return ",".join(("-" if k.descending else "") + k.name for k in keys)


# --- keyset --------------------------------------------------------------------------------------


def _bound(value: Any) -> Any:  # noqa: ANN401 - typed by key
    """A yes/no value as a bound parameter, so `<` and `>` work on it.

    SQLAlchemy takes a bare True/False as the SQL constant and refuses to order by it (a yes/no
    custom field's sort).
    """
    return literal(value, Boolean()) if isinstance(value, bool) else value


def _after(key: SortKey, value: Any) -> ColumnElement[bool]:  # noqa: ANN401 - typed by key
    """Rows strictly after `value` in this key's direction (NULL = largest)."""
    column = key.column
    value = _bound(value)
    if value is None:
        # Ascending, NULLs come last: nothing is strictly after them (ties go to the next key).
        # Descending, NULLs come first: every non-NULL value is after them.
        return column.is_not(None) if key.descending else false()
    if key.descending:
        return column < value  # type: ignore[no-any-return]  # Any column attribute
    return or_(column > value, column.is_(None))


def _equal(key: SortKey, value: Any) -> ColumnElement[bool]:  # noqa: ANN401 - typed by key
    return key.column.is_(None) if value is None else key.column == _bound(value)  # type: ignore[no-any-return]  # Any column


def keyset_after(keys: Sequence[SortKey], values: Sequence[Any]) -> ColumnElement[bool]:
    """(k1 after v1) OR (k1 = v1 AND k2 after v2) OR ... — works for mixed directions."""
    clauses = []
    for i, key in enumerate(keys):
        equal_prefix = [_equal(keys[j], values[j]) for j in range(i)]
        clauses.append(and_(*equal_prefix, _after(key, values[i])))
    return or_(*clauses)


# --- cursors -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CursorScope:
    """What a cursor is bound to."""

    endpoint: str
    tenant_id: uuid.UUID
    user_id: uuid.UUID | None
    sort: str
    filter_fingerprint: str


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _encode_value(key: SortKey, value: Any) -> Any:  # noqa: ANN401 - typed by key
    if value is None:
        return None
    if key.type in {FieldType.DATETIME, FieldType.DATE}:
        return value.isoformat()
    if key.type in {FieldType.UUID, FieldType.DECIMAL}:
        return str(value)  # a Decimal as its exact text, never a float
    return value


def _decimal(value: Any) -> Decimal:  # noqa: ANN401 - JSON
    if not isinstance(value, str):
        raise TypeError
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError from exc
    if not number.is_finite():
        raise ValueError
    return number


def _of(kind: type) -> Callable[[Any], Any]:
    """The value as it is, if it has exactly this JSON type (bool is not an int here)."""

    def check(value: Any) -> Any:  # noqa: ANN401 - JSON
        if type(value) is not kind:
            raise TypeError
        return value

    return check


# A cursor's values typed back exactly as encoded, so the keyset compares like with like
# (custom fields, WP-026: decimals, dates, yes/no; a person is text compared as text).
_DECODERS: Mapping[FieldType, Callable[[Any], Any]] = {
    FieldType.DATETIME: lambda v: datetime.fromisoformat(_of(str)(v)),
    FieldType.DATE: lambda v: date.fromisoformat(_of(str)(v)),
    FieldType.UUID: lambda v: uuid.UUID(_of(str)(v)),
    FieldType.INTEGER: _of(int),
    FieldType.DECIMAL: _decimal,
    FieldType.BOOLEAN: _of(bool),
    FieldType.STRING: _of(str),
    FieldType.ENUM: _of(str),
}


def _decode_value(key: SortKey, value: Any) -> Any:  # noqa: ANN401 - typed by key
    if value is None:
        return None
    return _DECODERS[key.type](value)


def _cursor_values(payload: str, expected: int) -> list[Any]:
    """The sort values inside a (signature-checked) cursor payload; ValueError if malformed."""
    body = json.loads(_unb64(payload))
    values = body["k"]
    if body.get("v") != _CURSOR_VERSION or not isinstance(values, list) or len(values) != expected:
        raise ValueError
    return values


class CursorCodec:
    """Signs and verifies cursors with one process-wide key."""

    def __init__(self, key: bytes) -> None:
        self._key = key

    @classmethod
    def from_settings(cls, settings: Settings) -> "CursorCodec":
        """Key from SUPPORTX_CURSOR_SECRET, else derived from the session secret, else random.

        Only SUPPORTX_SESSION_SECRET (the legacy secret), never the session key ring (D-162):
        rotating sign-in keys leaves every cursor valid.
        """
        if settings.cursor_secret is not None:
            return cls(settings.cursor_secret.get_secret_value().encode())
        if settings.session_secret is not None:
            secret = settings.session_secret.get_secret_value().encode()
            return cls(hmac.new(secret, b"supportx-cursor-v1", hashlib.sha256).digest())
        return cls(secrets.token_bytes(32))

    def _sign(self, scope: CursorScope, payload: str) -> str:
        message = "\n".join(
            [
                payload,
                scope.endpoint,
                str(scope.tenant_id),
                str(scope.user_id or ""),
                scope.sort,
                scope.filter_fingerprint,
            ]
        )
        return _b64(hmac.new(self._key, message.encode(), hashlib.sha256).digest())

    def encode(self, scope: CursorScope, keys: Sequence[SortKey], row_values: Sequence[Any]) -> str:
        """Cursor for "after this row"."""
        body = {
            "v": _CURSOR_VERSION,
            "k": [_encode_value(k, v) for k, v in zip(keys, row_values, strict=True)],
        }
        payload = _b64(json.dumps(body, separators=(",", ":")).encode())
        return f"{payload}.{self._sign(scope, payload)}"

    def decode(self, cursor: str, scope: CursorScope, keys: Sequence[SortKey]) -> list[Any]:
        """Sort values from a cursor issued for exactly this scope; 400 invalid_cursor otherwise."""
        if len(cursor) > 2048 or cursor.count(".") != 1:  # noqa: PLR2004 - generous size bound
            raise BadRequest(code="invalid_cursor")
        payload, signature = cursor.split(".")
        if not hmac.compare_digest(signature, self._sign(scope, payload)):
            raise BadRequest(code="invalid_cursor")
        try:
            values = _cursor_values(payload, len(keys))
            return [_decode_value(k, v) for k, v in zip(keys, values, strict=True)]
        except (ValueError, KeyError, TypeError, binascii.Error) as exc:
            raise BadRequest(code="invalid_cursor") from exc


def get_cursor_codec(request: Request) -> CursorCodec:
    """The app's codec (built once at startup, see app.main)."""
    codec: CursorCodec | None = getattr(request.app.state, "cursor_codec", None)
    if codec is None:
        codec = CursorCodec.from_settings(request.app.state.settings)
        request.app.state.cursor_codec = codec
    return codec


# --- the list query ------------------------------------------------------------------------------


def _invalid(
    *, at: str, field_code: str, problem: str, params: dict[str, ParamValue] | None = None
) -> ValidationFailed:
    """422 `problem` with one field error `field_code` at query parameter `at`."""
    return ValidationFailed(
        code=problem,
        errors=[
            FieldError(
                field=at,
                code=field_code,
                message_key=f"errors.field.{field_code}",
                params=params or {},
            )
        ],
    )


TIME_ZONE_HEADER = "X-Time-Zone"


def request_zone(request: Request) -> tzinfo:
    """The requester's time zone (IANA name in X-Time-Zone, sent by our apps); UTC otherwise.

    Only used for calendar boundaries in filters, never for access decisions, so an unknown or
    missing value simply falls back to UTC.
    """
    name = request.headers.get(TIME_ZONE_HEADER, "").strip()
    if not name or len(name) > 64:  # noqa: PLR2004 - IANA names are short
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return UTC


def _route_path(request: Request) -> str:
    """`GET /api/v1/users` (the route template, not the concrete URL)."""
    route = request.scope.get("route")
    path = getattr(route, "path", None) or request.url.path
    return f"{request.method} {path}"


@dataclass(frozen=True)
class ListQuery:
    """Everything a list endpoint needs, validated: WHERE, ORDER BY, page size and position."""

    resource: ResourceFields
    where: ColumnElement[bool]
    sort: list[SortKey]
    limit: int
    after: list[Any] | None
    include_total: bool
    scope: CursorScope
    codec: CursorCodec


RowT = TypeVar("RowT")


@dataclass(frozen=True)
class PageResult(Generic[RowT]):
    """Rows of one page plus the envelope fields."""

    rows: list[RowT]
    next_cursor: str | None
    has_more: bool
    estimated_total: int | None


FieldsFor = Callable[[AsyncSession], Awaitable[Mapping[str, FilterField]]]
# Fields this request may not filter or sort on (ADR-047 AC2: a field hidden or masked for the
# caller cannot be probed through a filter): dropped from the allowlist, so they are refused as
# any unknown field is.
ExcludeFor = Callable[[Request, TenantContext], Awaitable[frozenset[str]]]
# A filter rewritten before it is compiled (WP-057 S3b-2): the parsed JSON tree, the simple
# `?name=value` parameters and the fields `exclude_for` withheld in; the tree, the parameters and
# any fields the rewrite adds (compiled as usual) out. A field sealed at rest matches by its blind
# index there, which needs the session and a key; the compiler stays pure. A withheld field is
# never rewritten (lane A): it stays refused, so nobody probes a value they may not read.
RewriteFor = Callable[
    [AsyncSession, Any, dict[str, list[str]], frozenset[str]],
    Awaitable[tuple[Any, dict[str, list[str]], Mapping[str, FilterField]]],
]


# A form may refuse a filter it must not carry (a sealed value in a URL: lane C).
RefuseFor = Callable[[AsyncSession, Any, Mapping[str, Sequence[str]]], Awaitable[None]]


async def _allowed(  # noqa: PLR0913 - a list's allowlist and its two hooks, explicit
    resource: ResourceFields,
    session: AsyncSession,
    request: Request,
    tenant: TenantContext,
    *,
    fields_for: "FieldsFor | None",
    exclude_for: "ExcludeFor | None",
) -> tuple[ResourceFields, frozenset[str]]:
    """The request's allowlist: the resource's fields, the tenant's own, minus the withheld."""
    allowed = resource
    if fields_for is not None:
        allowed = replace(resource, fields={**resource.fields, **await fields_for(session)})
    withheld: frozenset[str] = frozenset()
    if exclude_for is not None and (withheld := await exclude_for(request, tenant)):
        allowed = replace(
            allowed, fields={n: f for n, f in allowed.fields.items() if n not in withheld}
        )
    return allowed, withheld


# The body form's own cap (lane B): the filter keeps the DSL's limits on top. What bounds the
# cost of parsing a large body is the app-wide request limit (core/body_limit.py), which reads no
# more than its cap; this check is the list's own, smaller limit on an already-read body.
BODY_MAX_BYTES = 64 * 1024


class ListQueryBody(BaseModel):
    """A list's options as a JSON body (`POST .../list`): the same as its query parameters.

    For filters that may carry a protected value (a sealed field's), so nothing is in a URL.
    """

    model_config = {"extra": "forbid"}

    filter: dict[str, Any] | None = Field(
        default=None, description="Filter DSL (schema: FilterExpression)."
    )
    sort: str | None = Field(default=None, max_length=200)
    limit: int | None = None
    cursor: str | None = Field(default=None, max_length=4096)
    include_total: bool = False
    simple: dict[str, list[str]] = Field(
        default_factory=dict, description="Simple filters, as the GET's other query parameters."
    )
    params: dict[str, list[str]] = Field(
        default_factory=dict, description="The endpoint's own parameters (e.g. view, tag)."
    )


async def _build(  # noqa: PLR0913 - one list query's parts, explicit
    request: Request,
    response: Response,
    tenant: TenantContext,
    session: AsyncSession,
    codec: CursorCodec,
    *,
    resource: ResourceFields,
    fields_for: FieldsFor | None,
    exclude_for: ExcludeFor | None,
    rewrite_for: RewriteFor | None,
    tree: Any,  # noqa: ANN401 - the filter DSL's parsed JSON tree
    sort: str | None,
    limit: int | None,
    cursor: str | None,
    include_total: bool,
    simple: dict[str, list[str]],
    own: dict[str, list[str]],
) -> ListQuery:
    """One list query, from either form (the GET's query string or the POST's body)."""
    settings: Settings = request.app.state.settings
    allowed, withheld = await _allowed(
        resource, session, request, tenant, fields_for=fields_for, exclude_for=exclude_for
    )
    size = settings.page_size_default if limit is None else limit
    if size > settings.page_size_max:
        # Too large is reduced to the maximum and said so, never refused (REQ-INT-024 AC3).
        size = settings.page_size_max
        response.headers[PAGE_SIZE_CAPPED] = str(settings.page_size_max)
    if size < 1:
        raise _invalid(
            at="limit",
            field_code="out_of_range",
            problem="invalid_page_size",
            params={"max": settings.page_size_max},
        )
    # Calendar filters ("today", "this week") use the requester's time zone (WP-012).
    now = datetime.now(request_zone(request))
    # The cursor's fingerprint is the filter as asked, not as rewritten: a rewrite may name
    # records (a blind-index match) that change between pages.
    asked_tree, asked_simple = tree, dict(simple)
    if rewrite_for is not None:
        tree, simple, added = await rewrite_for(session, tree, simple, withheld)
        if added:
            allowed = replace(allowed, fields={**allowed.fields, **added})
    where = and_(
        compile_simple(simple, allowed),
        compile_filter(tree, allowed, now=now) if tree is not None else true(),
    )
    keys = parse_sort(sort, allowed)
    # Only ever an input to the cursor's HMAC (CursorCodec._sign), never in its readable payload:
    # a plain hash of a low-entropy sealed value could be brute-forced (lane C).
    fingerprint = hashlib.sha256(
        json.dumps(
            [asked_tree, sorted(asked_simple.items()), sorted(own.items())]
            if own
            else [asked_tree, sorted(asked_simple.items())],
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()
    scope = CursorScope(
        endpoint=_route_path(request),
        tenant_id=tenant.tenant_id,
        user_id=tenant.user_id,
        sort=sort_signature(keys),
        filter_fingerprint=fingerprint,
    )
    after = codec.decode(cursor, scope, keys) if cursor else None
    return ListQuery(allowed, where, keys, size, after, include_total, scope, codec)


def list_query(  # noqa: PLR0913 - a list's allowlist and its hooks, explicit
    resource: ResourceFields,
    *,
    extra_parameters: frozenset[str] = frozenset(),
    fields_for: FieldsFor | None = None,
    exclude_for: ExcludeFor | None = None,
    rewrite_for: RewriteFor | None = None,
    refuse_for: RefuseFor | None = None,
) -> Any:  # noqa: ANN401 - returns a FastAPI dependency
    """FastAPI dependency: `query: Annotated[ListQuery, Depends(list_query(RESOURCE))]`.

    `extra_parameters` are query parameters the endpoint reads itself (e.g. `view`): they are
    not simple filters, but they are part of the cursor's fingerprint, so a cursor of one view
    cannot be replayed on another. `fields_for` adds the tenant's own fields to the allowlist
    for this request (WP-026: custom fields as `custom.<key>`), read in the request's session.
    `exclude_for` names fields the caller may not filter or sort on (ADR-047): taken out.
    `rewrite_for` may rewrite the parsed filter before it compiles (WP-057 S3b-2).
    `refuse_for` may refuse a filter this form must not carry (a sealed value in a URL).
    """

    async def dependency(  # noqa: PLR0913, PLR0917 - FastAPI reads parameters from the signature
        request: Request,
        response: Response,
        tenant: Annotated[TenantContext, Depends(resolve_tenant)],
        session: TenantSession,
        codec: Annotated[CursorCodec, Depends(get_cursor_codec)],
        filter_: Annotated[
            str | None,
            Query(
                alias="filter",
                description="Filter DSL as JSON (schema: FilterExpression).",
                max_length=DEFAULT_LIMITS.max_chars,
            ),
        ] = None,
        sort: Annotated[str | None, Query(description="e.g. -created_at,display_name")] = None,
        limit: Annotated[
            int | None,
            Query(description="Page size (default 50, max 200; more is reduced to the max)."),
        ] = None,
        cursor: Annotated[
            str | None, Query(description="next_cursor of the previous page.")
        ] = None,
        include_total: Annotated[bool, Query(description="Also count matches (capped).")] = False,  # noqa: FBT002 - query flag
    ) -> ListQuery:
        simple: dict[str, list[str]] = {}
        own: dict[str, list[str]] = {}
        for name, value in request.query_params.multi_items():
            if name in extra_parameters:
                own.setdefault(name, []).append(value)
            elif name not in RESERVED_PARAMETERS:
                simple.setdefault(name, []).append(value)
        tree = parse_filter_json(filter_) if filter_ is not None else None
        if refuse_for is not None:
            await refuse_for(session, tree, simple)
        return await _build(
            request,
            response,
            tenant,
            session,
            codec,
            resource=resource,
            fields_for=fields_for,
            exclude_for=exclude_for,
            rewrite_for=rewrite_for,
            tree=tree,
            sort=sort,
            limit=limit,
            cursor=cursor,
            include_total=include_total,
            simple=simple,
            own=own,
        )

    return dependency


def list_query_body(
    resource: ResourceFields,
    *,
    extra_parameters: frozenset[str] = frozenset(),
    fields_for: FieldsFor | None = None,
    exclude_for: ExcludeFor | None = None,
    rewrite_for: RewriteFor | None = None,
) -> Any:  # noqa: ANN401 - returns a FastAPI dependency
    """The same list query from a JSON body (`ListQueryBody`), for `POST .../list`.

    A read, not a create: no Idempotency-Key. The body is capped (`BODY_MAX_BYTES`) and its
    filter goes through the DSL's own limits, as the GET's does.
    """

    async def dependency(  # noqa: PLR0913, PLR0917 - FastAPI reads parameters from the signature
        request: Request,
        response: Response,
        tenant: Annotated[TenantContext, Depends(resolve_tenant)],
        session: TenantSession,
        codec: Annotated[CursorCodec, Depends(get_cursor_codec)],
        body: ListQueryBody,
    ) -> ListQuery:
        raw = await request.body()
        if len(raw) > BODY_MAX_BYTES:
            raise _invalid(
                at="body", field_code="value_too_long", problem="list_body_too_large", params={}
            )
        tree = parse_filter_json(json.dumps(body.filter)) if body.filter is not None else None
        own = {k: v for k, v in body.params.items() if k in extra_parameters}
        return await _build(
            request,
            response,
            tenant,
            session,
            codec,
            resource=resource,
            fields_for=fields_for,
            exclude_for=exclude_for,
            rewrite_for=rewrite_for,
            tree=tree,
            sort=body.sort,
            limit=body.limit,
            cursor=body.cursor,
            include_total=body.include_total,
            simple={k: v for k, v in body.simple.items() if k not in RESERVED_PARAMETERS},
            own=own,
        )

    return dependency


async def paginate(
    session: AsyncSession, statement: Select[Any], query: ListQuery
) -> PageResult[Any]:
    """Run `statement` (a SELECT of the resource's entity) as one page of `query`."""
    filtered = statement.where(query.where)
    page_statement = filtered
    if query.after is not None:
        page_statement = page_statement.where(keyset_after(query.sort, query.after))
    page_statement = page_statement.order_by(*order_by(query.sort)).limit(query.limit + 1)
    # The sort values are selected with each row: a custom field's sort is an expression on the
    # row's JSONB (no attribute to read back), and the cursor carries what the database ordered
    # by, never text from the request.
    sort_values = [key.column.label(f"_sort_{i}") for i, key in enumerate(query.sort)]
    found = list((await session.execute(page_statement.add_columns(*sort_values))).all())
    has_more = len(found) > query.limit
    found = found[: query.limit]
    rows = [row[0] for row in found]
    next_cursor = None
    if has_more and found:
        values = list(found[-1][1:])
        next_cursor = query.codec.encode(query.scope, query.sort, values)
    total = None
    if query.include_total:
        capped = filtered.with_only_columns(query.resource.id_column).limit(TOTAL_CAP).subquery()
        total = int(await session.scalar(select(func.count()).select_from(capped)) or 0)
    return PageResult(rows, next_cursor, has_more, total)
