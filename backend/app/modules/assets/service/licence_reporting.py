"""Software licences as a reporting source (BID-058, PR 2 of lane B's plan; built by lane A).

One row per live licence, as the licences list shows them (`software.view`), with its title's
names, its type and kind, where and whose it is, its dates and its seats. Plan:
~/Extravis/plans/laneb/bid-058-report-sources-plan.md (the PR 2 sections, binding).

- **Seats bought** is the licence's quantity (empty: unlimited). **Seats allocated** counts its
  live allocations (not released, not deleted) whose installation is live, or which name a user
  rather than an installation; never "used": installed-versus-allowed is the Compliance screen's
  (per title, with downgrade rights), so a report never disagrees with it. **Seats free** is
  bought minus allocated, never below 0; over-allocation reads as allocated above bought. An
  expired licence stays (filter on its end date); its free seats aren't usable (the field help).
- **Money** (assets.view_financials only): the purchase cost, counted only in the tenant's base
  currency (no exchange rates are stored, D-253): a licence priced in another currency, or not
  priced, is left out of the sum and the run says how many. Without the right the fields aren't
  there, so no measure or report can name them.
- **Never** selected or granted: the keys (`keys_sealed`, `key_count`, `licence_key_hint`) and
  the receipt key. 9012 grants the reporting role only the columns read here.
- Vendors are named through procurement's resolver; the contract and order are left out of the
  groupings (their names need the reader's own procurement rights, which a resolver lacks).
"""

from collections.abc import Mapping, Sequence
from typing import Any, cast

from sqlalchemy import Select, and_, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.assets.infra.models import (
    SoftwareAllocation,
    SoftwareCategory,
    SoftwareInstallation,
    SoftwareLicence,
    SoftwareLicenceType,
    SoftwareManufacturer,
    SoftwareTitle,
    SoftwareType,
)
from app.modules.assets.service.assets import VIEW_FINANCIALS
from app.modules.assets.service.software import VIEW
from app.modules.identity_access import Subject
from app.modules.organization import base_currency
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

ENTITY = "software_licence"
FEATURE = "assets"  # the module's licence feature, as the asset source's
_D = DimensionKind
KINDS = frozenset({"standard", "upgrade"})
RENEWALS = frozenset({"monthly", "quarterly", "half_yearly", "annual", "custom"})

# Live allocations of this licence: an installation's that is still there, or a user's.
_ALLOCATED = (
    select(func.count(SoftwareAllocation.id))
    .select_from(SoftwareAllocation)
    .outerjoin(
        SoftwareInstallation,
        and_(
            SoftwareInstallation.tenant_id == SoftwareAllocation.tenant_id,
            SoftwareInstallation.id == SoftwareAllocation.installation_id,
        ),
    )
    .where(
        SoftwareAllocation.tenant_id == SoftwareLicence.tenant_id,
        SoftwareAllocation.licence_id == SoftwareLicence.id,
        SoftwareAllocation.released_at.is_(None),
        SoftwareAllocation.deleted_at.is_(None),
        or_(
            SoftwareAllocation.installation_id.is_(None),
            and_(
                SoftwareInstallation.uninstalled_at.is_(None),
                SoftwareInstallation.deleted_at.is_(None),
            ),
        ),
    )
    .correlate(SoftwareLicence)
    .scalar_subquery()
)
_FREE = case(
    (SoftwareLicence.quantity.is_(None), None),
    else_=func.greatest(SoftwareLicence.quantity - _ALLOCATED, 0),
)

_PLAIN: dict[str, FilterField] = {
    "display_id": FilterField(SoftwareLicence.display_id, FieldType.STRING),
    "title_id": FilterField(SoftwareLicence.title_id, FieldType.UUID),
    "manufacturer_id": FilterField(SoftwareTitle.manufacturer_id, FieldType.UUID),
    "category_id": FilterField(SoftwareTitle.category_id, FieldType.UUID),
    "type_id": FilterField(SoftwareTitle.type_id, FieldType.UUID),
    "licence_type_id": FilterField(SoftwareLicence.licence_type_id, FieldType.UUID),
    "kind": FilterField(SoftwareLicence.kind, FieldType.ENUM, values=KINDS),
    "name": FilterField(SoftwareLicence.name, FieldType.STRING),
    "option": FilterField(SoftwareLicence.option, FieldType.STRING),
    "quantity": FilterField(SoftwareLicence.quantity, FieldType.INTEGER),
    "seats_allocated": FilterField(_ALLOCATED, FieldType.INTEGER),
    "seats_free": FilterField(_FREE, FieldType.INTEGER),
    "org_wide": FilterField(SoftwareLicence.org_wide, FieldType.BOOLEAN),
    "site_id": FilterField(SoftwareLicence.site_id, FieldType.UUID),
    "department_id": FilterField(SoftwareLicence.department_id, FieldType.UUID),
    "owner_id": FilterField(SoftwareLicence.owner_id, FieldType.UUID),
    "cost_centre_id": FilterField(SoftwareLicence.cost_centre_id, FieldType.UUID),
    "vendor_id": FilterField(SoftwareLicence.vendor_id, FieldType.UUID),
    "acquired_on": FilterField(SoftwareLicence.acquired_on, FieldType.DATE),
    "expires_on": FilterField(SoftwareLicence.expires_on, FieldType.DATE),
    "renewal": FilterField(SoftwareLicence.renewal, FieldType.ENUM, values=RENEWALS),
    "renewal_months": FilterField(SoftwareLicence.renewal_months, FieldType.INTEGER),
}
DIMENSIONS: Mapping[str, Dimension] = {
    "title_id": Dimension(_D.REFERENCE, reference="software_title"),
    "manufacturer_id": Dimension(_D.REFERENCE, reference="software_manufacturer"),
    "category_id": Dimension(_D.REFERENCE, reference="software_category"),
    "type_id": Dimension(_D.REFERENCE, reference="software_type"),
    "licence_type_id": Dimension(_D.REFERENCE, reference="software_licence_type"),
    "kind": Dimension(_D.CODE, label_prefix="software_licence_kind"),
    "org_wide": Dimension(_D.BOOLEAN),
    "site_id": Dimension(_D.REFERENCE, reference="site"),
    "department_id": Dimension(_D.REFERENCE, reference="department"),
    "owner_id": Dimension(_D.REFERENCE, reference="user"),
    "cost_centre_id": Dimension(_D.REFERENCE, reference="cost_centre"),
    "vendor_id": Dimension(_D.REFERENCE, reference="vendor"),
    "acquired_on": Dimension(_D.DATETIME),
    "expires_on": Dimension(_D.DATETIME),
    "renewal": Dimension(_D.CODE, label_prefix="software_licence_renewal"),
}


def _money(base: str) -> dict[str, FilterField]:
    """The cost in the tenant's base currency only (D-253: no rates stored), else empty."""
    in_base = case(
        (SoftwareLicence.currency == literal(base), SoftwareLicence.purchase_cost), else_=None
    )
    return {"purchase_cost": FilterField(in_base, FieldType.DECIMAL)}


def licence_rows(subject: Subject) -> Select[Any]:
    """The live licences the subject may list, with their live title's columns.

    Only the columns 9012 grants the reporting role (it reads by column; PostgreSQL checks
    every column a subquery selects). Never the keys or the receipt key.
    """
    del subject  # the licences list has no scope narrower than software.view
    query = (
        select(
            SoftwareLicence.id,
            SoftwareLicence.tenant_id,
            SoftwareLicence.display_id,
            SoftwareLicence.title_id,
            SoftwareLicence.licence_type_id,
            SoftwareLicence.kind,
            SoftwareLicence.name,
            SoftwareLicence.option,
            SoftwareLicence.quantity,
            SoftwareLicence.org_wide,
            SoftwareLicence.site_id,
            SoftwareLicence.department_id,
            SoftwareLicence.owner_id,
            SoftwareLicence.cost_centre_id,
            SoftwareLicence.vendor_id,
            SoftwareLicence.acquired_on,
            SoftwareLicence.expires_on,
            SoftwareLicence.renewal,
            SoftwareLicence.renewal_months,
            SoftwareLicence.purchase_cost,
            SoftwareLicence.currency,
            SoftwareTitle.manufacturer_id,
            SoftwareTitle.category_id,
            SoftwareTitle.type_id,
        )
        .select_from(SoftwareLicence)
        .join(
            SoftwareTitle,
            and_(
                SoftwareTitle.tenant_id == SoftwareLicence.tenant_id,
                SoftwareTitle.id == SoftwareLicence.title_id,
            ),
        )
        .where(SoftwareLicence.deleted_at.is_(None), SoftwareTitle.deleted_at.is_(None))
    )
    return cast("Select[Any]", query)


def fields_for(subject: Subject, base: str) -> ResourceFields:
    """The source's fields: money only for those who may see it (assets.view_financials)."""
    fields = dict(_PLAIN)
    if subject.holds(VIEW_FINANCIALS):
        fields.update(_money(base))
    return ResourceFields(name=ENTITY, fields=fields, id_column=SoftwareLicence.id, default_sort=())


class LicenceSource:
    """The reporting provider of software licences."""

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
        """The licences list's permission (software.view)."""
        return VIEW

    async def source(self, session: Any, subject: Any) -> ReportingSource:  # noqa: ANN401 - the port's types, as the other sources'
        """Licences as `subject` may list them, with their fields and groupings."""
        if not isinstance(subject, Subject):
            raise TypeError(subject)
        base = await base_currency(session)
        money = subject.holds(VIEW_FINANCIALS)
        return ReportingSource(
            entity=ENTITY,
            rows=licence_rows(subject),
            fields=fields_for(subject, base),
            dimensions=DIMENSIONS,
            list_path="software",
            # The licences tab takes no report filter: a row opens the report's own records.
            drills_by_cell=True,
            withheld=frozenset() if money else frozenset({"purchase_cost"}),
        )


def _ids(values: Sequence[str]) -> list[str]:
    return [v for v in values if v]


async def title_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """A title's name with its version label, as the catalogue shows it."""
    del language, field
    rows = await session.execute(
        select(SoftwareTitle.id, SoftwareTitle.name, SoftwareTitle.version_label).where(
            SoftwareTitle.id.in_(_ids(values))
        )
    )
    return {str(r.id): " ".join(p for p in (r.name, r.version_label) if p) for r in rows}


async def manufacturer_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """A maker's display name, else its name."""
    del language, field
    rows = await session.execute(
        select(
            SoftwareManufacturer.id, SoftwareManufacturer.display_name, SoftwareManufacturer.name
        ).where(SoftwareManufacturer.id.in_(_ids(values)))
    )
    return {str(r.id): r.display_name or r.name for r in rows}


async def category_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """A software category's name."""
    del language, field
    rows = await session.execute(
        select(SoftwareCategory.id, SoftwareCategory.name).where(
            SoftwareCategory.id.in_(_ids(values))
        )
    )
    return {str(r.id): r.name for r in rows}


async def type_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """A software type's name: a built-in one by its label, an admin's own by its name."""
    del field
    rows = await session.execute(
        select(SoftwareType.id, SoftwareType.name, SoftwareType.meaning, SoftwareType.system).where(
            SoftwareType.id.in_(_ids(values))
        )
    )
    return {
        str(r.id): label(f"software_meaning.{r.meaning}", language) if r.system else r.name
        for r in rows
    }


async def licence_type_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """A licence type's name: a built-in one by its code's label, an admin's own by its name."""
    del field
    rows = await session.execute(
        select(
            SoftwareLicenceType.id,
            SoftwareLicenceType.code,
            SoftwareLicenceType.name,
            SoftwareLicenceType.system,
        ).where(SoftwareLicenceType.id.in_(_ids(values)))
    )
    return {
        str(r.id): (
            label(f"software_licence_type.{r.code}", language)
            if r.system and r.code is not None
            else (r.name or "")
        )
        for r in rows
    }


_RESOLVERS = {
    "software_title": title_names,
    "software_manufacturer": manufacturer_names,
    "software_category": category_names,
    "software_type": type_names,
    "software_licence_type": licence_type_names,
}


def register() -> None:
    """Make licences reportable (at import), with the names of their catalogue references."""
    register_source(LicenceSource())
    for kind, resolver in _RESOLVERS.items():
        register_names(kind, resolver)


def unregister() -> None:
    """Undo `register` (tests)."""
    unregister_source(ENTITY)
    for kind in _RESOLVERS:
        unregister_names(kind)
