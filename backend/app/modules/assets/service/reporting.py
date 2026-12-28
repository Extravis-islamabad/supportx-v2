"""Assets as a reporting source (WP-035 port, ADR-033; lane C's P6 review).

The module hands analytics its own list query (`staff_rows`, scope filter included) and the
list's filter fields, so a report never counts an asset the viewer could not list. The values
it groups by that are this module's records (states, product types, products) are named by
resolvers registered here, in the reader's language, for report files and e-mails (rule d).
Registered when the module is imported: the consumers worker runs report exports without
startup hooks.

Custom fields (REQ-AST-004 AC3): the tenant's live custom asset fields are fields of the source,
as on the list. A choice groups by its admin label, yes/no by Yes and No, a person by their name
(an asset's person field gives holdings, not performance: people.NOT_ABOUT_PEOPLE). A field that
is sensitive or whose values are not all plain (sealed at rest, ADR-050) is never a field and is
named in `withheld`, so a definition using one is refused as not permitted, as for CIs.
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import FromClause, Table, column, select, table
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import metadata
from app.modules.assets.domain.catalogue import AssetTypeCategory, AssetTypeKind
from app.modules.assets.infra.models import (
    Asset,
    AssetProduct,
    AssetProductType,
    AssetState,
    AssetValuation,
)
from app.modules.assets.service.assets import ASSET_FIELDS, VIEW, VIEW_FINANCIALS, staff_rows
from app.modules.assets.service.assets import ENTITY as FIELDS_ENTITY  # the custom-field entity
from app.modules.assets.service.projection import TYPE_TREE_TABLE
from app.modules.identity_access import Subject
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.labels import label
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ReportingSource,
    register_names,
    register_source,
    unregister_names,
    unregister_source,
)

ENTITY = "asset"
FEATURE = "assets"  # the module's licence feature (assets/__init__.py)
_D = DimensionKind
DIMENSIONS: Mapping[str, Dimension] = {
    "state_id": Dimension(_D.REFERENCE, reference="asset_state"),
    "product_type_id": Dimension(_D.REFERENCE, reference="asset_product_type"),
    "product_id": Dimension(_D.REFERENCE, reference="asset_product"),
    "vendor_id": Dimension(_D.REFERENCE, reference="vendor"),
    "site_id": Dimension(_D.REFERENCE, reference="site"),
    # BID-055: the department holding it (in rpt_assets_asset since 0264: no grant needed).
    "department_id": Dimension(_D.REFERENCE, reference="department"),
    "acquired_on": Dimension(_D.DATETIME),  # age, by bucket
    "warranty_expires_on": Dimension(_D.DATETIME),  # warranty ending
    "created_at": Dimension(_D.DATETIME),
    # WP-049b s2 (REQ-AST-038 AC2): free text as typed, each value named as itself.
    "cost_centre": Dimension(_D.ADMIN_CODE),
    "gl_code": Dimension(_D.ADMIN_CODE),
    # WP-065 B7 (D-231): the organization's cost centre, and through it the financial owner.
    "cost_centre_id": Dimension(_D.REFERENCE, reference="cost_centre"),
    "financial_owner_id": Dimension(_D.REFERENCE, reference="user"),
    # BID-054: the product type's category (IT / non-IT, D-141) and kind, as labelled codes.
    "type_category": Dimension(_D.CODE, label_prefix="asset_type_category"),
    "type_kind": Dimension(_D.CODE, label_prefix="asset_type_kind"),
}
# The financial owner is the cost centre's (organization's): reports read it through its
# report view (ADR-056; the reporting role's grant), never the table. Reports only: the list,
# running as the app, has no reason to read the view.
_COST_CENTRE_VIEW = table("rpt_organization_cost_centre", column("id"), column("owner_id"))
REPORT_ONLY_FIELDS = {
    "financial_owner_id": FilterField(
        select(_COST_CENTRE_VIEW.c.owner_id)
        .where(_COST_CENTRE_VIEW.c.id == Asset.cost_centre_id)
        .scalar_subquery(),
        FieldType.UUID,
    ),
    # BID-054: the type's, read through its tree view (9054 adds the columns): the reporting
    # role may not read asset_product_types, and the table swap reaches the list's predicate
    # only, not a field's own subquery. The app reads the view too (0234's grant).
    "type_category": FilterField(
        select(TYPE_TREE_TABLE.c.category)
        .where(TYPE_TREE_TABLE.c.id == Asset.product_type_id)
        .scalar_subquery(),
        FieldType.ENUM,
        values=frozenset(c.value for c in AssetTypeCategory),
    ),
    "type_kind": FilterField(
        select(TYPE_TREE_TABLE.c.kind)
        .where(TYPE_TREE_TABLE.c.id == Asset.product_type_id)
        .scalar_subquery(),
        FieldType.ENUM,
        values=frozenset(k.value for k in AssetTypeKind),
    ),
}
# Money (REQ-AST-036, 037), for those who may see it (`assets.view_financials`) only: each
# asset's book value today and its total cost of ownership, from its valuation (refreshed on
# every change and daily). Lane C's measures sum them: `book_value`, `total_cost`.
_VALUATION = AssetValuation.asset_id == Asset.id
MONEY_FIELDS = {
    "book_value": FilterField(
        select(AssetValuation.book_value).where(_VALUATION).scalar_subquery(),
        FieldType.DECIMAL,
    ),
    "total_cost": FilterField(
        select(AssetValuation.total_cost).where(_VALUATION).scalar_subquery(),
        FieldType.DECIMAL,
    ),
    # WP-049b S4b (REQ-AST-053, D-157): the list export's price and tax, money too.
    "purchase_price": FilterField(Asset.purchase_price, FieldType.DECIMAL),
    "purchase_tax": FilterField(Asset.purchase_tax, FieldType.DECIMAL),
}
MONEY_DIMENSIONS: Mapping[str, Dimension] = {
    "book_value": Dimension(_D.NUMBER),
    "total_cost": Dimension(_D.NUMBER),
    "purchase_price": Dimension(_D.NUMBER),
    "purchase_tax": Dimension(_D.NUMBER),
}
FREE_TEXT = ("cost_centre", "gl_code")
# Reports run as supportx_report, which may not read `asset_product_types`: an ADR-053 type
# rule's subtree reads the tree view (0234) instead. Only here; the list keeps the table.
REPORT_TABLES: Mapping[Table, FromClause] = {
    AssetProductType.__table__: TYPE_TREE_TABLE,  # type: ignore[dict-item]  # a mapped class's __table__ is its Table
}


def fields_for(subject: Subject) -> tuple[ResourceFields, Mapping[str, Dimension]]:
    """The list's fields and dimensions, with the money ones for those who may see money."""
    if not subject.holds(VIEW_FINANCIALS):
        plain = ResourceFields(
            name=ASSET_FIELDS.name,
            fields={**ASSET_FIELDS.fields, **REPORT_ONLY_FIELDS},
            id_column=ASSET_FIELDS.id_column,
            default_sort=ASSET_FIELDS.default_sort,
        )
        return plain, DIMENSIONS
    fields = ResourceFields(
        name=ASSET_FIELDS.name,
        fields={**ASSET_FIELDS.fields, **REPORT_ONLY_FIELDS, **MONEY_FIELDS},
        id_column=ASSET_FIELDS.id_column,
        default_sort=ASSET_FIELDS.default_sort,
    )
    return fields, {**DIMENSIONS, **MONEY_DIMENSIONS}


def custom_dimension(field: FilterField) -> Dimension | None:
    """How a custom field groups: choice, yes/no and person; multi-choice and the rest do not."""
    if field.type == FieldType.ENUM and not field.array:
        return Dimension(_D.ADMIN_CODE)
    if field.type == FieldType.BOOLEAN:
        return Dimension(_D.BOOLEAN)
    if field.type == FieldType.UUID:  # a person: the only custom field holding an ID
        return Dimension(_D.REFERENCE, reference="user")
    return None


async def not_plain(session: AsyncSession) -> frozenset[str]:
    """Custom asset fields marked sensitive or not all plain at rest: never in a report."""
    return frozenset(
        f"custom.{mark.key}"
        for mark in await metadata.field_marks(session, FIELDS_ENTITY, retired=True)
        if mark.sensitive or mark.seal_state != metadata.PLAIN
    )


class AssetSource:
    """The reporting provider of assets."""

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
        """The list permission."""
        return VIEW

    async def source(self, session: AsyncSession, subject: Any) -> ReportingSource:  # noqa: ANN401 - Subject; the port is typed for shared code
        """Assets as `subject` may list them, with the list's filter fields (custom ones too)."""
        if not isinstance(subject, Subject):
            raise TypeError(subject)
        own, own_dimensions = fields_for(subject)
        withheld = await not_plain(session)
        custom = {
            name: field
            for name, field in (
                await metadata.filter_fields(session, FIELDS_ENTITY, "assets")
            ).items()
            if name not in withheld
        }
        dimensions = dict(own_dimensions)
        for name, field in custom.items():
            if (dimension := custom_dimension(field)) is not None:
                dimensions[name] = dimension
        return ReportingSource(
            entity=ENTITY,
            rows=staff_rows(subject, on=REPORT_TABLES),
            fields=ResourceFields(
                name=own.name,
                fields={**own.fields, **custom},
                id_column=own.id_column,
                default_sort=own.default_sort,
            ),
            dimensions=dimensions,
            list_path="assets",
            withheld=withheld,
        )


def _ids(values: Sequence[str]) -> list[uuid.UUID]:
    found: list[uuid.UUID] = []
    for value in values:
        try:
            found.append(uuid.UUID(value))
        except ValueError:
            continue
    return found


def _in(names: Mapping[str, str] | None, language: str) -> str | None:
    """A per-language name in the reader's language, else English (always present)."""
    if not names:
        return None
    return names.get(language) or names.get("en")


async def state_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Asset state names in the reader's language."""
    del field
    rows = await session.execute(
        select(AssetState.id, AssetState.names).where(AssetState.id.in_(_ids(values)))
    )
    return {str(r.id): name for r in rows if (name := _in(r.names, language))}


async def product_type_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Product type names in the reader's language."""
    del field
    rows = await session.execute(
        select(AssetProductType.id, AssetProductType.names).where(
            AssetProductType.id.in_(_ids(values))
        )
    )
    return {str(r.id): name for r in rows if (name := _in(r.names, language))}


async def product_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Product names (one name each, as the catalogue keeps them)."""
    del language, field
    rows = await session.execute(
        select(AssetProduct.id, AssetProduct.name).where(AssetProduct.id.in_(_ids(values)))
    )
    return {str(r.id): r.name for r in rows}


async def as_typed(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Cost centres and GL codes are free text: each is named as it was typed."""
    del session, language, field
    return {value: value for value in values}


async def custom_choice_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Choice labels of one custom asset field ("custom.<key>"); retired ones say so."""
    definition = (await metadata.definitions(session, FIELDS_ENTITY)).get(
        field.removeprefix("custom.")
    )
    if definition is None:
        return {}
    wanted = set(values)
    out: dict[str, str] = {}
    for choice in definition.choices:
        if choice.code not in wanted:
            continue
        name = choice.labels.get(language) or choice.labels.get("en")
        if name:
            out[choice.code] = (
                label("custom_fields.retired_value", language, name=name)
                if choice.retired
                else name
            )
    return out


async def custom_field_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Every custom asset field's name ("custom.<key>"), retired ones too (old reports)."""
    del values, field
    out: dict[str, str] = {}
    for mark in await metadata.field_marks(session, FIELDS_ENTITY, retired=True):
        name = mark.labels.get(language) or mark.labels.get("en")
        if name:
            out[f"custom.{mark.key}"] = name
    return out


_RESOLVERS = {
    "asset_state": state_names,
    "asset_product_type": product_type_names,
    "asset_product": product_names,
    **{f"{ENTITY}.{field}": as_typed for field in FREE_TEXT},
    f"{ENTITY}.custom": custom_choice_names,
    f"{ENTITY}.custom_field": custom_field_names,
}


def register() -> None:
    """Make assets reportable and their values nameable (at import)."""
    register_source(AssetSource())
    for kind, resolver in _RESOLVERS.items():
        register_names(kind, resolver)


def unregister() -> None:
    """Undo `register` (tests)."""
    unregister_source(ENTITY)
    for kind in _RESOLVERS:
        unregister_names(kind)
