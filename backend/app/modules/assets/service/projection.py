"""Assets as a report projection (ADR-056; lane B): `rpt_assets_asset`, migration 0234.

Another module's report reaches an asset's fields (an incident's asset: its product, state,
site) through this, never through the `assets` table:

- **Fields** are the agreed ones (ADR-056 Consequences): tag, name, product, product type,
  state, site, department, loanable, acquired and warranty dates, created, and the holder as a
  person (D-199: the person projection names them). No custom fields or free text in R1.
- **Money** (price, total, book value) is in the view, but offered only to holders of
  `assets.view_financials` (D-157, REQ-AST-037), as on the record and the asset source.
- **Rows** are the asset list's own: `asset_scope` (role scope, the managing group, ADR-053's
  type, state, site and group rules) moved onto the view's columns. The internal columns are
  there for it, and for grant conditions on the list's fields; never offered.
"""

from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy import ColumnElement, FromClause, Table
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assets.infra.models import Asset, AssetProductType
from app.modules.assets.service.assets import VIEW, asset_scope, sees_money
from app.modules.identity_access import Subject
from app.shared.api.filters import FieldType
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ProjectionField,
    register_projection,
    unregister_projection,
)

NAME = "assets.asset"
VIEW_NAME = "rpt_assets_asset"
TYPE_TREE = "rpt_assets_product_type_tree"
_D = DimensionKind
_F = FieldType

FIELDS: Mapping[str, ProjectionField] = {
    "tag": ProjectionField("tag", _F.STRING, "report_field.tag"),
    "name": ProjectionField("name", _F.STRING, "report_field.name"),
    "product_id": ProjectionField(
        "product_id",
        _F.UUID,
        "report_field.product_id",
        Dimension(_D.REFERENCE, reference="asset_product"),
    ),
    "product_type_id": ProjectionField(
        "product_type_id",
        _F.UUID,
        "report_field.product_type_id",
        Dimension(_D.REFERENCE, reference="asset_product_type"),
    ),
    "state_id": ProjectionField(
        "state_id",
        _F.UUID,
        "report_field.state_id",
        Dimension(_D.REFERENCE, reference="asset_state"),
    ),
    "site_id": ProjectionField(
        "site_id", _F.UUID, "work_item.field.site_id", Dimension(_D.REFERENCE, reference="site")
    ),
    "department_id": ProjectionField(
        "department_id",
        _F.UUID,
        "work_item.field.department_id",
        Dimension(_D.REFERENCE, reference="department"),
    ),
    "loanable": ProjectionField(
        "loanable", _F.BOOLEAN, "assets.record.loanable", Dimension(_D.BOOLEAN)
    ),
    "acquired_on": ProjectionField(
        "acquired_on", _F.DATE, "report_field.acquired_on", Dimension(_D.DATETIME)
    ),
    "warranty_expires_on": ProjectionField(
        "warranty_expires_on", _F.DATE, "report_field.warranty_expires_on", Dimension(_D.DATETIME)
    ),
    "created_at": ProjectionField(
        "created_at", _F.DATETIME, "report_field.created_at", Dimension(_D.DATETIME)
    ),
    # The holder: a person (is_person by default), named through the person projection.
    "owner_user_id": ProjectionField(
        "owner_user_id",
        _F.UUID,
        "assets.record.owner_user_id",
        Dimension(_D.REFERENCE, reference="user"),
    ),
    # Money: `assets.view_financials` only (visible_fields).
    "purchase_price": ProjectionField(
        "purchase_price", _F.DECIMAL, "report_field.purchase_price", Dimension(_D.NUMBER)
    ),
    "purchase_total": ProjectionField(
        "purchase_total", _F.DECIMAL, "assets.columns.purchase_total", Dimension(_D.NUMBER)
    ),
    "book_value": ProjectionField(
        "book_value", _F.DECIMAL, "report_field.book_value", Dimension(_D.NUMBER)
    ),
    # Internal: what the list's scope, grant conditions and ADR-053's rules read.
    "managed_by_group_id": ProjectionField(
        "managed_by_group_id", _F.UUID, "assets.record.managed_by_group", internal=True
    ),
    "serial_number": ProjectionField(
        "serial_number", _F.STRING, "report_field.serial_number", internal=True
    ),
    "barcode": ProjectionField("barcode", _F.STRING, "report_field.barcode", internal=True),
    "vendor_id": ProjectionField("vendor_id", _F.UUID, "report_field.vendor_id", internal=True),
    "parent_asset_id": ProjectionField(
        "parent_asset_id", _F.UUID, "assets.record.parent_asset_id", internal=True
    ),
    "updated_at": ProjectionField(
        "updated_at", _F.DATETIME, "report_field.updated_at", internal=True
    ),
    "cost_centre": ProjectionField(
        "cost_centre", _F.STRING, "report_field.cost_centre", internal=True
    ),
    "gl_code": ProjectionField("gl_code", _F.STRING, "report_field.gl_code", internal=True),
    # WP-065 B7 (0264): the organization's cost centre by ID.
    "cost_centre_id": ProjectionField(
        "cost_centre_id", _F.UUID, "report_field.cost_centre_id", internal=True
    ),
    # BID-005 (0293): where the asset is, for grant conditions on the list's fields; never offered.
    "location": ProjectionField("location", _F.STRING, "report_field.location", internal=True),
    "building": ProjectionField("building", _F.STRING, "report_field.building", internal=True),
    "floor": ProjectionField("floor", _F.STRING, "report_field.floor", internal=True),
    "room": ProjectionField("room", _F.STRING, "report_field.room", internal=True),
    # BID-011 (0294): held by a location; for grant conditions, never offered.
    "held_at_site_id": ProjectionField(
        "held_at_site_id", _F.UUID, "report_field.held_at_site_id", internal=True
    ),
}
MONEY = frozenset({"purchase_price", "purchase_total", "book_value"})

_SQL_TYPES: Mapping[FieldType, Any] = {
    _F.STRING: sa.String(),
    _F.UUID: sa.Uuid(),
    _F.BOOLEAN: sa.Boolean(),
    _F.DATE: sa.Date(),
    _F.DATETIME: sa.DateTime(timezone=True),
    _F.DECIMAL: sa.Numeric(14, 2),
}

VIEW_TABLE = sa.table(
    VIEW_NAME,
    sa.column("tenant_id", sa.Uuid()),
    sa.column("id", sa.Uuid()),
    *(sa.column(f.column, _SQL_TYPES[f.type]) for f in FIELDS.values()),
)
TYPE_TREE_TABLE = sa.table(
    TYPE_TREE,
    sa.column("tenant_id", sa.Uuid()),
    sa.column("id", sa.Uuid()),
    sa.column("parent_id", sa.Uuid()),
)
# The base tables the list's predicate reads, and the views the projection reads instead.
TARGETS: Mapping[Table, FromClause] = {
    Asset.__table__: VIEW_TABLE,  # type: ignore[dict-item]  # a mapped class's __table__ is its Table
    AssetProductType.__table__: TYPE_TREE_TABLE,  # type: ignore[dict-item]  # as above
}


def _subject(subject: Any) -> Subject:  # noqa: ANN401 - the port is typed for shared code
    if not isinstance(subject, Subject):
        raise TypeError(subject)
    return subject


def visible_field_names(subject: Subject) -> frozenset[str]:
    """Offered fields: none without `assets.view`; money only with `view_financials`."""
    if not subject.holds(VIEW):
        return frozenset()
    offered = {name for name, field in FIELDS.items() if not field.internal}
    return frozenset(offered if sees_money(subject) else offered - MONEY)


def visible_predicate(subject: Subject) -> ColumnElement[bool]:
    """The rows of the view `subject` may see: the asset list's own predicate, moved."""
    return asset_scope(subject, on=TARGETS)


class AssetProjection:
    """`assets.asset`, registered at import (ADR-056 §3)."""

    @property
    def name(self) -> str:
        """`<module>.<entity>`."""
        return NAME

    @property
    def view(self) -> FromClause:
        """The view's columns."""
        return VIEW_TABLE

    @property
    def key(self) -> str:
        """Joined to a source's asset ID."""
        return "id"

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        """Every column by name, internal ones included."""
        return FIELDS

    async def visible_fields(self, session: AsyncSession, subject: Any) -> frozenset[str]:  # noqa: ANN401 - Subject; the port is typed for shared code
        """Assets have no ADR-047 field rules; money needs `view_financials`."""
        del session
        return visible_field_names(_subject(subject))

    async def visible_rows(self, session: AsyncSession, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - Subject; the port is typed for shared code
        """The list's scope and ADR-053 rules over the view; `true()` for full access."""
        del session
        return visible_predicate(_subject(subject))


PROJECTION = AssetProjection()


def register() -> None:
    """Make assets joinable in other modules' reports (at import, like the source)."""
    register_projection(PROJECTION)


def unregister() -> None:
    """Undo `register` (tests)."""
    unregister_projection(NAME)
