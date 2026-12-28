"""Consumable stock levels as a reporting source (VMQA-87; REQ-AST-033, 035; BID-028, BID-029).

One row per consumable and site (the stock list's own rows), with the product, the site, the
quantity there, its minimum and whether it is below it. "Stock below minimum" and "Stock by
product and site" are built on it (analytics/domain/builtin.py).

- **Rows** are the stock list's: `visible_stock` (the assets scope, `assets.view`: a site-scoped
  viewer sees only the stock kept at their sites), live consumables only. Reports read them as
  supportx_report, which may read only the columns 0295 grants; the tables' RLS keeps each
  report to its own tenant.
- **The minimum** is the product's own rule for that site, else its rule for all sites (the two
  most specific kinds of rule, REQ-AST-035). A rule set on a product type is not read here (the
  reporting role may not read the type tree under products); the stock row's own low flag, set
  when stock falls to or below whatever rule applies, covers it once stock has moved.
- **Below minimum** is the quantity at or below that minimum, or the row's low flag.
- Nothing here is money (no unit cost) or about a person.
"""

from collections.abc import Mapping
from typing import Any, cast

from sqlalchemy import Select, and_, case, or_, select

from app.modules.assets.infra.models import AssetConsumable, AssetConsumableStock, AssetStockRule
from app.modules.assets.service.assets import VIEW
from app.modules.assets.service.consumables import visible_stock
from app.modules.identity_access import Subject
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ReportingSource,
    register_source,
    unregister_source,
)

ENTITY = "consumable_stock"
FEATURE = "assets"  # the module's licence feature, as the asset source's
_D = DimensionKind

# The product's own rule for the stock's site, else for all sites (site-specific first).
_MINIMUM = (
    select(AssetStockRule.min_quantity)
    .where(
        AssetStockRule.deleted_at.is_(None),
        AssetStockRule.product_id == AssetConsumable.product_id,
        or_(
            AssetStockRule.site_id == AssetConsumableStock.site_id,
            AssetStockRule.site_id.is_(None),
        ),
    )
    .order_by(AssetStockRule.site_id.is_(None), AssetStockRule.id)
    .limit(1)
    .correlate(AssetConsumable, AssetConsumableStock)
    .scalar_subquery()
)
_BELOW = case(
    (
        or_(
            AssetConsumableStock.low_alerted_at.is_not(None),
            and_(_MINIMUM.is_not(None), AssetConsumableStock.quantity <= _MINIMUM),
        ),
        True,
    ),
    else_=False,
)

FIELDS = ResourceFields(
    name="consumable_stock",
    fields={
        "product_id": FilterField(AssetConsumable.product_id, FieldType.UUID),
        "site_id": FilterField(AssetConsumableStock.site_id, FieldType.UUID),
        "quantity": FilterField(AssetConsumableStock.quantity, FieldType.DECIMAL),
        "minimum": FilterField(_MINIMUM, FieldType.DECIMAL),
        "below_minimum": FilterField(_BELOW, FieldType.BOOLEAN),
    },
    id_column=AssetConsumableStock.id,
    default_sort=(),
)
DIMENSIONS: Mapping[str, Dimension] = {
    "product_id": Dimension(_D.REFERENCE, reference="asset_product"),
    "site_id": Dimension(_D.REFERENCE, reference="site"),
    "below_minimum": Dimension(_D.BOOLEAN),
}


def stock_rows(subject: Subject) -> Select[Any]:
    """The stock rows the subject may see, of live consumables (the stock list's own).

    Only the columns 0295 grants the reporting role: it reads by column (never a whole row), and
    PostgreSQL checks every column a subquery selects, even ones the outer query never uses
    (test_reporting_role_grants counts over `rows` as the reporting role, #1123's ready run).
    """
    query = (
        select(
            AssetConsumableStock.id,
            AssetConsumableStock.consumable_id,
            AssetConsumableStock.site_id,
            AssetConsumableStock.quantity,
            AssetConsumableStock.low_alerted_at,
            AssetConsumable.product_id,
        )
        .select_from(AssetConsumableStock)
        .join(AssetConsumable, AssetConsumable.id == AssetConsumableStock.consumable_id)
        .where(
            AssetConsumable.deleted_at.is_(None),
            AssetConsumableStock.deleted_at.is_(None),
            visible_stock(subject),
        )
    )
    # The port types `rows` as one entity's Select; this one reads named columns (any row shape
    # works: the compiler narrows it with with_only_columns).
    return cast("Select[Any]", query)


class StockSource:
    """The reporting provider of consumable stock levels."""

    @property
    def entity(self) -> str:
        """Entity code."""
        return ENTITY

    @property
    def feature(self) -> str:
        """The assets licence feature."""
        return FEATURE

    @property
    def permission(self) -> str:
        """The stock list's permission (assets.view)."""
        return VIEW

    async def source(self, session: Any, subject: Any) -> ReportingSource:  # noqa: ANN401 - the port's types, as the asset source's
        """Stock rows as `subject` may list them, with their fields and groupings."""
        del session
        if not isinstance(subject, Subject):
            raise TypeError(subject)
        return ReportingSource(
            entity=ENTITY,
            rows=stock_rows(subject),
            fields=FIELDS,
            dimensions=DIMENSIONS,
            # The consumables' live list (assets/service/realtime.py), so the report refreshes.
            list_path="consumables",
            # The consumables list filters by a search and a site only, never by a report's
            # filter: a row opens the report's own stock records (lane C's drill fix, 12-28).
            drills_by_cell=True,
        )


def register() -> None:
    """Make stock levels reportable (at import); products and sites are named already."""
    register_source(StockSource())


def unregister() -> None:
    """Undo `register` (tests)."""
    unregister_source(ENTITY)
