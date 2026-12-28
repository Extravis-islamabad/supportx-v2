"""Assets HTTP API under /api/v1/assets (WP-049a session 1: the catalogue). No business logic.

Reading the catalogue needs `assets.view` (the asset form uses it); changing it needs
`config.assets` or `settings.manage`. Writes use If-Match; creates take an Idempotency-Key.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission, require_signed_in
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.assets.api.records import AssetHoldingOut, AssetOut, HeldAssetOut
from app.modules.assets.domain.catalogue import (
    AssetAgeBasis,
    AssetDepreciationMethod,
    AssetStateCategory,
    AssetTypeCategory,
    AssetTypeKind,
)
from app.modules.assets.domain.loans import loan_status
from app.modules.assets.infra.models import (
    AssetAcknowledgement,
    AssetLifeCycleTransition,
    AssetLoan,
    AssetProduct,
    AssetProductType,
    AssetSettings,
    AssetState,
)
from app.modules.assets.service import acknowledgements, groups, loans, ownership, refs
from app.modules.assets.service import catalogue as service
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, Page, list_query, paginate
from app.shared.api.ratelimit import rate_limit
from app.shared.clock import system_clock
from app.shared.history import source_of

Responses = dict[int | str, dict[str, object]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
}
WRITE: Responses = {
    404: {"model": ProblemDetail, "description": "No such item."},
    409: {"model": ProblemDetail, "description": "version_conflict, or the item is in use."},
}

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(rate_limit("assets"))],
    responses=RESPONSES,
)

View = Annotated[Subject, Depends(require_permission(service.VIEW, *service.CONFIGURE_ANY))]
Configure = Annotated[Subject, Depends(require_permission(*service.CONFIGURE_ANY))]
ProductsQuery = Annotated[ListQuery, Depends(list_query(service.PRODUCT_FIELDS))]
Names = dict[str, str]
NAMES_DOC = 'Names by language: {"en": ..., "ar": ..., "ur": ...}; English required.'


# --- settings ---------------------------------------------------------------------------------


class AssetSettingsOut(BaseModel):
    """The tenant's asset settings (Appendix A defaults until an admin changes them)."""

    tag_pattern: str
    age_basis: AssetAgeBasis
    cost_includes_tax: bool = Field(description="D-141: an asset's cost includes its tax.")
    copy_limit: int
    site_follows_owner: bool
    portal_own_assets_only: bool
    email_include_assets: bool
    warranty_notice_days: int = Field(
        description="Days before a warranty ends that managers hear of it."
    )
    scan_retention_months: int
    portal_booking: bool = Field(
        default=False, description="Requesters may book loanable assets from the portal."
    )
    version: int

    @classmethod
    def of(cls, row: AssetSettings) -> "AssetSettingsOut":
        """From the row."""
        return cls(
            tag_pattern=row.tag_pattern,
            age_basis=AssetAgeBasis(row.age_basis),
            cost_includes_tax=row.cost_includes_tax,
            copy_limit=row.copy_limit,
            site_follows_owner=row.site_follows_owner,
            portal_own_assets_only=row.portal_own_assets_only,
            email_include_assets=row.email_include_assets,
            warranty_notice_days=row.warranty_notice_days,
            scan_retention_months=row.scan_retention_months,
            portal_booking=row.portal_booking,
            version=row.version,
        )


class AssetSettingsIn(BaseModel):
    """Settings to change (only those sent)."""

    model_config = ConfigDict(extra="forbid")

    tag_pattern: str | None = Field(default=None, max_length=40, description="e.g. AST-{n}")
    age_basis: AssetAgeBasis | None = None
    cost_includes_tax: bool | None = None
    copy_limit: int | None = Field(default=None, ge=1, le=500)
    site_follows_owner: bool | None = None
    portal_own_assets_only: bool | None = None
    email_include_assets: bool | None = None
    warranty_notice_days: int | None = Field(default=None, ge=1, le=365)
    scan_retention_months: int | None = Field(default=None, ge=1, le=60)
    portal_booking: bool | None = None


@router.get("/settings", summary="Asset settings")
async def get_settings(
    session: TenantSession, subject: View, response: Response
) -> AssetSettingsOut:
    """The tenant's asset settings."""
    del subject
    row = await service.get_settings(session)
    set_etag(response, row.version)
    return AssetSettingsOut.of(row)


@router.patch(
    "/settings",
    summary="Change asset settings",
    responses=WRITE,
    dependencies=[audited("asset.settings_changed", object_type="asset_settings")],
)
async def patch_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: AssetSettingsIn,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> AssetSettingsOut:
    """Change the settings sent. If-Match: the version you read."""
    row = await service.update_settings(
        session,
        subject,
        body.model_dump(include=body.model_fields_set, exclude_none=True),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return AssetSettingsOut.of(row)


# --- states -----------------------------------------------------------------------------------


class AssetStateOut(BaseModel):
    """An asset state; `category` is its fixed meaning (REQ-AST-012)."""

    id: uuid.UUID
    code: str
    names: Names
    category: AssetStateCategory
    reason_required: bool
    is_default_for_category: bool
    system: bool = Field(description="Used by loans or disposal: it can be renamed, not deleted.")
    sort: int
    version: int

    @classmethod
    def of(cls, row: AssetState) -> "AssetStateOut":
        """From the row."""
        return cls(
            id=row.id,
            code=row.code,
            names=row.names,
            category=AssetStateCategory(row.category),
            reason_required=row.reason_required,
            is_default_for_category=row.is_default_for_category,
            system=row.system,
            sort=row.sort,
            version=row.version,
        )


class AssetStateIn(BaseModel):
    """A new state."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=40, description="Stable lowercase code, e.g. with_courier.")
    names: Names = Field(description=NAMES_DOC)
    category: AssetStateCategory
    reason_required: bool = False
    is_default_for_category: bool = False


class AssetStatePatch(BaseModel):
    """State fields to change (only those sent)."""

    model_config = ConfigDict(extra="forbid")

    names: Names | None = Field(default=None, description=NAMES_DOC)
    category: AssetStateCategory | None = None
    reason_required: bool | None = None
    is_default_for_category: bool | None = None
    sort: int | None = Field(default=None, ge=0, le=10_000)


@router.get("/states", summary="Asset states")
async def list_states(session: TenantSession, subject: View) -> list[AssetStateOut]:
    """Every state, in order."""
    del subject
    return [AssetStateOut.of(s) for s in await service.list_states(session)]


@router.post(
    "/states",
    summary="Add an asset state",
    status_code=status.HTTP_201_CREATED,
    response_model=AssetStateOut,
    dependencies=[audited("asset.state_saved", object_type="asset_state")],
)
async def create_state(
    body: AssetStateIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new state. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_state(
            session, subject, body.model_dump(), source=source_of(request)
        )
        return Created(body=AssetStateOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/states/{state_id}",
    summary="Change an asset state",
    responses=WRITE,
    dependencies=[audited("asset.state_saved", object_type="asset_state", object_param="state_id")],
)
async def patch_state(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    state_id: uuid.UUID,
    body: AssetStatePatch,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> AssetStateOut:
    """Change the fields sent (If-Match)."""
    row = await service.update_state(
        session,
        subject,
        state_id,
        body.model_dump(include=body.model_fields_set, exclude_none=True),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return AssetStateOut.of(row)


@router.delete(
    "/states/{state_id}",
    summary="Delete an asset state",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited("asset.state_deleted", object_type="asset_state", object_param="state_id")
    ],
)
async def delete_state(
    state_id: uuid.UUID,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """Refused for system states, a category's default, and states a life cycle uses."""
    await service.delete_state(
        session, subject, state_id, expected_version=version, source=source_of(request)
    )


# --- life cycles ------------------------------------------------------------------------------


class AssetMoveIO(BaseModel):
    """One allowed move between two states."""

    model_config = ConfigDict(extra="forbid")

    from_state_id: uuid.UUID
    to_state_id: uuid.UUID
    reason_required: bool = False
    permission: str | None = Field(
        default=None, max_length=80, description="A permission the move needs, if any."
    )

    @classmethod
    def of(cls, row: AssetLifeCycleTransition) -> "AssetMoveIO":
        """From the row."""
        return cls(
            from_state_id=row.from_state_id,
            to_state_id=row.to_state_id,
            reason_required=row.reason_required,
            permission=row.permission,
        )


class AssetLifeCycleOut(BaseModel):
    """A life cycle and its moves (REQ-AST-013)."""

    id: uuid.UUID
    code: str = Field(description="Stable code for integrations; never shown to end users.")
    names: Names
    is_default: bool
    moves: list[AssetMoveIO]
    version: int

    @classmethod
    def of(cls, view: service.LifeCycleView) -> "AssetLifeCycleOut":
        """From the service's view."""
        return cls(
            id=view.record.id,
            code=view.record.code,
            names=view.record.names,
            is_default=view.record.is_default,
            moves=[AssetMoveIO.of(m) for m in view.moves],
            version=view.record.version,
        )


class AssetLifeCycleIn(BaseModel):
    """A new life cycle."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=40, description="Stable lowercase code, e.g. leased_laptops.")
    names: Names = Field(description=NAMES_DOC)
    moves: list[AssetMoveIO] = Field(default_factory=list, max_length=500)


class AssetLifeCyclePatch(BaseModel):
    """Life cycle fields to change; `moves` replaces every move."""

    model_config = ConfigDict(extra="forbid")

    names: Names | None = Field(default=None, description=NAMES_DOC)
    moves: list[AssetMoveIO] | None = Field(default=None, max_length=500)
    is_default: bool | None = None


@router.get("/life-cycles", summary="Asset life cycles")
async def list_life_cycles(session: TenantSession, subject: View) -> list[AssetLifeCycleOut]:
    """Every life cycle with its moves, the default first."""
    del subject
    return [AssetLifeCycleOut.of(v) for v in await service.list_life_cycles(session)]


@router.post(
    "/life-cycles",
    summary="Add an asset life cycle",
    status_code=status.HTTP_201_CREATED,
    response_model=AssetLifeCycleOut,
    dependencies=[audited("asset.life_cycle_saved", object_type="asset_life_cycle")],
)
async def create_life_cycle(
    body: AssetLifeCycleIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new life cycle with its moves. Send an Idempotency-Key."""

    async def run() -> Created:
        view = await service.create_life_cycle(
            session, subject, body.model_dump(), source=source_of(request)
        )
        return Created(
            body=AssetLifeCycleOut.of(view), headers={"ETag": f'"{view.record.version}"'}
        )

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/life-cycles/{life_cycle_id}",
    summary="Change an asset life cycle",
    responses=WRITE,
    dependencies=[
        audited(
            "asset.life_cycle_saved", object_type="asset_life_cycle", object_param="life_cycle_id"
        )
    ],
)
async def patch_life_cycle(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    life_cycle_id: uuid.UUID,
    body: AssetLifeCyclePatch,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> AssetLifeCycleOut:
    """Change the fields sent (If-Match)."""
    view = await service.update_life_cycle(
        session,
        subject,
        life_cycle_id,
        body.model_dump(include=body.model_fields_set, exclude_none=True),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, view.record.version)
    return AssetLifeCycleOut.of(view)


@router.delete(
    "/life-cycles/{life_cycle_id}",
    summary="Delete an asset life cycle",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited(
            "asset.life_cycle_deleted", object_type="asset_life_cycle", object_param="life_cycle_id"
        )
    ],
)
async def delete_life_cycle(
    life_cycle_id: uuid.UUID,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """Refused for the default and for one a product type uses."""
    await service.delete_life_cycle(
        session, subject, life_cycle_id, expected_version=version, source=source_of(request)
    )


# --- product types ----------------------------------------------------------------------------


class AssetProductTypeOut(BaseModel):
    """A node of the product type tree (REQ-AST-003)."""

    id: uuid.UUID
    parent_id: uuid.UUID | None
    api_name: str = Field(description="For integrations; never shown to end users.")
    names: Names
    icon: str | None
    category: AssetTypeCategory = Field(description="D-141: only IT assets count toward the limit.")
    kind: AssetTypeKind
    description: str | None
    life_cycle_id: uuid.UUID | None = Field(description="None: the default life cycle.")
    tag_pattern: str | None = Field(description="None: the tenant's pattern.")
    ack_required: bool
    holds_data: bool | None = Field(
        description="Stores data, so a disposal needs a data-wipe record (D-257). Null: as its "
        "parent; a top-level type with none doesn't."
    )
    depreciation_factor: Decimal = Field(
        default=Decimal(2),
        description="Declining balance: this factor times the straight-line rate (D-157).",
    )
    sort: int
    version: int

    @classmethod
    def of(cls, row: AssetProductType) -> "AssetProductTypeOut":
        """From the row."""
        return cls(
            id=row.id,
            parent_id=row.parent_id,
            api_name=row.api_name,
            names=row.names,
            icon=row.icon,
            category=AssetTypeCategory(row.category),
            kind=AssetTypeKind(row.kind),
            description=row.description,
            life_cycle_id=row.life_cycle_id,
            tag_pattern=row.tag_pattern,
            ack_required=row.ack_required,
            holds_data=row.holds_data,
            depreciation_factor=row.depreciation_factor,
            sort=row.sort,
            version=row.version,
        )


class AssetProductTypeIn(BaseModel):
    """A new type; under a parent it takes the parent's category and kind."""

    model_config = ConfigDict(extra="forbid")

    api_name: str = Field(max_length=64)
    names: Names = Field(description=NAMES_DOC)
    parent_id: uuid.UUID | None = None
    icon: str | None = Field(default=None, max_length=40)
    category: AssetTypeCategory | None = Field(default=None, description="Top-level types only.")
    kind: AssetTypeKind | None = Field(default=None, description="Top-level types only.")
    description: str | None = Field(default=None, max_length=service.TEXT_MAX)
    life_cycle_id: uuid.UUID | None = None
    tag_pattern: str | None = Field(default=None, max_length=40)
    ack_required: bool = False
    holds_data: bool | None = None  # D-257: null inherits the parent's
    depreciation_factor: Decimal | None = Field(
        default=None,
        gt=0,
        le=10,
        max_digits=4,
        decimal_places=2,
        description="Declining balance's factor (D-157); 2 unless sent.",
    )


class AssetProductTypePatch(BaseModel):
    """Type fields to change (only those sent; null clears an optional one)."""

    model_config = ConfigDict(extra="forbid")

    names: Names | None = Field(default=None, description=NAMES_DOC)
    parent_id: uuid.UUID | None = None
    icon: str | None = Field(default=None, max_length=40)
    category: AssetTypeCategory | None = None
    kind: AssetTypeKind | None = None
    description: str | None = Field(default=None, max_length=service.TEXT_MAX)
    life_cycle_id: uuid.UUID | None = None
    tag_pattern: str | None = Field(default=None, max_length=40)
    ack_required: bool | None = None
    holds_data: bool | None = None  # D-257: sent null inherits the parent's again
    depreciation_factor: Decimal | None = Field(
        default=None,
        gt=0,
        le=10,
        max_digits=4,
        decimal_places=2,
        description="Declining balance's factor (D-157).",
    )
    sort: int | None = Field(default=None, ge=0, le=10_000)


@router.get("/product-types", summary="Product types")
async def list_product_types(session: TenantSession, subject: View) -> list[AssetProductTypeOut]:
    """The whole tree, flat: each type names its parent."""
    del subject
    return [AssetProductTypeOut.of(t) for t in await service.list_product_types(session)]


@router.post(
    "/product-types",
    summary="Add a product type",
    status_code=status.HTTP_201_CREATED,
    response_model=AssetProductTypeOut,
    dependencies=[audited("asset.product_type_saved", object_type="asset_product_type")],
)
async def create_product_type(
    body: AssetProductTypeIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new product type. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_product_type(
            session, subject, body.model_dump(exclude_none=True), source=source_of(request)
        )
        return Created(body=AssetProductTypeOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


# holds_data: null sent means "as its parent again" (D-257).
_NULLABLE_TYPE_FIELDS = {
    "parent_id",
    "icon",
    "description",
    "life_cycle_id",
    "tag_pattern",
    "holds_data",
}


@router.patch(
    "/product-types/{product_type_id}",
    summary="Change a product type",
    responses=WRITE,
    dependencies=[
        audited(
            "asset.product_type_saved",
            object_type="asset_product_type",
            object_param="product_type_id",
        )
    ],
)
async def patch_product_type(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    product_type_id: uuid.UUID,
    body: AssetProductTypePatch,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> AssetProductTypeOut:
    """Change the fields sent (If-Match). Category and kind flow down to the types below."""
    sent = body.model_dump(include=body.model_fields_set)
    values = {k: v for k, v in sent.items() if v is not None or k in _NULLABLE_TYPE_FIELDS}
    row = await service.update_product_type(
        session,
        subject,
        product_type_id,
        values,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return AssetProductTypeOut.of(row)


@router.delete(
    "/product-types/{product_type_id}",
    summary="Delete a product type",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited(
            "asset.product_type_deleted",
            object_type="asset_product_type",
            object_param="product_type_id",
        )
    ],
)
async def delete_product_type(
    product_type_id: uuid.UUID,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """Refused while types sit below it or products use it (the count is in the problem)."""
    await service.delete_product_type(
        session, subject, product_type_id, expected_version=version, source=source_of(request)
    )


# --- products ---------------------------------------------------------------------------------


class AssetProductOut(BaseModel):
    """A product (REQ-AST-005); D-141: price and tax apart, `total` is their sum."""

    id: uuid.UUID
    product_type_id: uuid.UUID
    name: str
    manufacturer: str | None
    part_number: str | None
    price: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    currency: str | None
    gl_code: str | None
    hide_from_purchase_orders: bool
    depreciation_method: AssetDepreciationMethod | None
    useful_life_years: int | None
    salvage_value: Decimal | None
    description: str | None
    updated_at: datetime
    version: int

    @classmethod
    def of(cls, row: AssetProduct, subject: Subject) -> "AssetProductOut":
        """From the row; its money null without assets.view_financials (D-157 2b)."""
        money = subject.holds(service.VIEW_FINANCIALS)
        return cls(
            id=row.id,
            product_type_id=row.product_type_id,
            name=row.name,
            manufacturer=row.manufacturer,
            part_number=row.part_number,
            price=row.price if money else None,
            tax=row.tax if money else None,
            total=service.product_total(row) if money else None,
            currency=row.currency,
            gl_code=row.gl_code,
            hide_from_purchase_orders=row.hide_from_purchase_orders,
            depreciation_method=(
                AssetDepreciationMethod(row.depreciation_method)
                if money and row.depreciation_method
                else None
            ),
            useful_life_years=row.useful_life_years if money else None,
            salvage_value=row.salvage_value if money else None,
            description=row.description,
            updated_at=row.updated_at,
            version=row.version,
        )


class AssetProductIn(BaseModel):
    """A new product."""

    model_config = ConfigDict(extra="forbid")

    product_type_id: uuid.UUID
    name: str = Field(min_length=1, max_length=service.NAME_MAX)
    manufacturer: str | None = Field(default=None, max_length=service.NAME_MAX)
    part_number: str | None = Field(default=None, max_length=service.PART_MAX)
    price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    tax: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    gl_code: str | None = Field(default=None, max_length=service.GL_MAX)
    hide_from_purchase_orders: bool = False
    depreciation_method: AssetDepreciationMethod | None = None
    useful_life_years: int | None = Field(default=None, ge=1, le=100)
    salvage_value: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    description: str | None = Field(default=None, max_length=service.TEXT_MAX)


class AssetProductPatch(BaseModel):
    """Product fields to change (only those sent; null clears an optional one)."""

    model_config = ConfigDict(extra="forbid")

    product_type_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=service.NAME_MAX)
    manufacturer: str | None = Field(default=None, max_length=service.NAME_MAX)
    part_number: str | None = Field(default=None, max_length=service.PART_MAX)
    price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    tax: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    gl_code: str | None = Field(default=None, max_length=service.GL_MAX)
    hide_from_purchase_orders: bool | None = None
    depreciation_method: AssetDepreciationMethod | None = None
    useful_life_years: int | None = Field(default=None, ge=1, le=100)
    salvage_value: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    description: str | None = Field(default=None, max_length=service.TEXT_MAX)


_REQUIRED_PRODUCT_FIELDS = {"product_type_id", "name", "hide_from_purchase_orders"}


@router.get("/products", summary="Products")
async def list_products(
    session: TenantSession, query: ProductsQuery, subject: View
) -> Page[AssetProductOut]:
    """Products, filtered (`product_type_id=`, `manufacturer=`, the DSL) and paged."""
    await service.ensure_defaults(session)
    page = await paginate(session, service.products_query(), query)
    return Page[AssetProductOut](
        items=[AssetProductOut.of(row, subject) for row in page.rows],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


@router.post(
    "/products",
    summary="Add a product",
    status_code=status.HTTP_201_CREATED,
    response_model=AssetProductOut,
    dependencies=[audited("asset.product_saved", object_type="asset_product")],
)
async def create_product(
    body: AssetProductIn,
    session: TenantSession,
    subject: Configure,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new product. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await service.create_product(
            session, subject, body.model_dump(exclude_none=True), source=source_of(request)
        )
        return Created(body=AssetProductOut.of(row, subject), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.get(
    "/products/{product_id}",
    summary="Get a product",
    responses={404: {"model": ProblemDetail, "description": "asset_product_not_found"}},
)
async def get_product(
    product_id: uuid.UUID, session: TenantSession, subject: View, response: Response
) -> AssetProductOut:
    """One product."""
    row = await service.get_product(session, product_id)
    set_etag(response, row.version)
    return AssetProductOut.of(row, subject)


@router.patch(
    "/products/{product_id}",
    summary="Change a product",
    responses=WRITE,
    dependencies=[
        audited("asset.product_saved", object_type="asset_product", object_param="product_id")
    ],
)
async def patch_product(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    product_id: uuid.UUID,
    body: AssetProductPatch,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> AssetProductOut:
    """Change the fields sent (If-Match). Assets keep the cost they were bought at."""
    sent = body.model_dump(include=body.model_fields_set)
    values = {k: v for k, v in sent.items() if v is not None or k not in _REQUIRED_PRODUCT_FIELDS}
    row = await service.update_product(
        session, subject, product_id, values, expected_version=version, source=source_of(request)
    )
    set_etag(response, row.version)
    return AssetProductOut.of(row, subject)


@router.delete(
    "/products/{product_id}",
    summary="Delete a product",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited("asset.product_deleted", object_type="asset_product", object_param="product_id")
    ],
)
async def delete_product(
    product_id: uuid.UUID,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """Moves it to the trash."""
    await service.delete_product(
        session, subject, product_id, expected_version=version, source=source_of(request)
    )


# --- what a person or department holds (REQ-AST-019 AC2, 020) -------------------------------
# A fixed path, so here: the records router's /assets/{asset_id} would take it otherwise.


@router.get("/held-by", summary="The assets a person or department holds, or held")
async def held_by(
    session: TenantSession,
    subject: Annotated[Subject, Depends(require_permission("assets.view"))],
    kind: Annotated[Literal["user", "department"], Query()],
    holder_id: Annotated[uuid.UUID, Query(alias="id")],
    current: Annotated[bool, Query(description="Only what they hold now.")] = False,  # noqa: FBT002 - a query flag (FastAPI)
) -> list[HeldAssetOut]:
    """Newest first, within what you may see; `current` keeps only the open holdings."""
    found = await ownership.held_by(session, subject, ownership.Holder(kind, holder_id))
    return [
        HeldAssetOut(asset=AssetOut.of(asset, subject), holding=AssetHoldingOut.of(holding))
        for asset, holding in found
        if not current or holding.ended_at is None
    ]


# --- my assets and acknowledgements (REQ-AST-023, 024) ---------------------------------------
# For whoever is signed in, requesters included: what they hold needs no asset permission.

SignedIn = Annotated[Subject, Depends(require_signed_in())]


class AcknowledgementOut(BaseModel):
    """A person's acknowledgement of an asset given to them."""

    id: uuid.UUID
    status: Literal["pending", "accepted", "disputed"]
    comment: str | None
    channel: str | None
    answered_at: datetime | None
    asked_at: datetime
    audit_id: uuid.UUID | None = Field(
        default=None, description="Asked by this self-audit (WP-049b s3): confirm it again."
    )
    audit_name: str | None = None


class MyAssetOut(BaseModel):
    """An asset the person holds, or their department does (`through_department`)."""

    id: uuid.UUID
    tag: str | None
    name: str
    product_type_id: uuid.UUID
    state_id: uuid.UUID
    through_department: bool
    acknowledgement: AcknowledgementOut | None
    loan_due_at: datetime | None = Field(description="When it is due back, while out on a loan.")
    loan_overdue: bool = Field(default=False, description="Out on a loan past its due time.")


class AcknowledgementAnswerIn(BaseModel):
    """Accept, or dispute with a comment saying what is wrong."""

    model_config = ConfigDict(extra="forbid")

    accept: bool
    comment: str | None = Field(default=None, max_length=2000)
    channel: Literal["portal", "console"] = "portal"


def _ack_out(
    row: AssetAcknowledgement, audits: dict[uuid.UUID, str] | None = None
) -> AcknowledgementOut:
    return AcknowledgementOut(
        audit_id=row.audit_id,
        audit_name=None if row.audit_id is None else (audits or {}).get(row.audit_id),
        id=row.id,
        # The table's check holds it to these three.
        status=cast("Literal['pending', 'accepted', 'disputed']", row.status),
        comment=row.comment,
        channel=row.channel,
        answered_at=row.answered_at,
        asked_at=row.created_at,
    )


@router.get("/mine", summary="The assets I hold")
async def my_assets(session: TenantSession, subject: SignedIn) -> list[MyAssetOut]:
    """Mine, and my department's when the organisation shows them; live (REQ-AST-024)."""
    held = await acknowledgements.mine(session, subject)
    due = await loans.due_dates(session, [m.asset.id for m in held])
    audits = await acknowledgements.audit_names(
        session, [m.acknowledgement.audit_id for m in held if m.acknowledgement is not None]
    )
    now = system_clock.now()
    return [
        MyAssetOut(
            id=m.asset.id,
            tag=m.asset.tag,
            name=m.asset.name,
            product_type_id=m.asset.product_type_id,
            state_id=m.asset.state_id,
            through_department=m.through_department,
            acknowledgement=None
            if m.acknowledgement is None
            else _ack_out(m.acknowledgement, audits),
            loan_due_at=due.get(m.asset.id),
            loan_overdue=m.asset.id in due and due[m.asset.id] <= now,
        )
        for m in held
    ]


@router.post(
    "/acknowledgements/{acknowledgement_id}/answer",
    summary="Accept or dispute an asset given to me",
    responses={
        404: {"model": ProblemDetail, "description": "asset_acknowledgement_not_found"},
        409: {"model": ProblemDetail, "description": "asset_acknowledgement_answered"},
    },
)
async def answer_acknowledgement(
    acknowledgement_id: uuid.UUID,
    body: AcknowledgementAnswerIn,
    session: TenantSession,
    subject: SignedIn,
) -> AcknowledgementOut:
    """Only my own, only once. A dispute tells the person who gave it to me (AC3)."""
    row = await acknowledgements.answer(
        session,
        subject,
        acknowledgement_id,
        accept=body.accept,
        comment=body.comment,
        channel=body.channel,
    )
    return _ack_out(row)


# --- groups (REQ-AST-028) --------------------------------------------------------------------

AssetsView = Annotated[Subject, Depends(require_permission("assets.view"))]
AssetsManage = Annotated[Subject, Depends(require_permission("assets.manage"))]


class AssetGroupIn(BaseModel):
    """A static group, or a dynamic one with its filter (the asset list's filter DSL)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    kind: Literal["static", "dynamic"]
    # Any: a filter DSL tree, compiled (and refused with its path) when saved.
    filter: Any | None = None


class AssetGroupPatch(BaseModel):
    """Rename, describe, or change a dynamic group's filter."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    filter: Any | None = None  # Any: as above


class AssetGroupOut(BaseModel):
    """A group with how many of its assets you may see (matches its list, AC3)."""

    id: uuid.UUID
    name: str
    description: str | None
    kind: Literal["static", "dynamic"]
    filter: Any | None  # Any: as above
    count: int
    version: int


class AssetGroupMembersIn(BaseModel):
    """Assets to add to a static group in one step (the list's selection)."""

    model_config = ConfigDict(extra="forbid")

    asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


def _group_out(view: groups.GroupView) -> AssetGroupOut:
    row = view.row
    return AssetGroupOut(
        id=row.id,
        name=row.name,
        description=row.description,
        kind=cast("Literal['static', 'dynamic']", row.kind),  # the table's check holds it
        filter=row.filter,
        count=view.count,
        version=row.version,
    )


@router.get("/groups", summary="Asset groups")
async def list_groups(session: TenantSession, subject: AssetsView) -> list[AssetGroupOut]:
    """By name, each with its count."""
    return [_group_out(v) for v in await groups.list_groups(session, subject)]


@router.post(
    "/groups",
    summary="Add an asset group",
    status_code=status.HTTP_201_CREATED,
    response_model=AssetGroupOut,
    dependencies=[audited("asset_group.created", object_type="asset_group")],
)
async def create_group(
    body: AssetGroupIn, session: TenantSession, subject: AssetsManage, idempotency: Idempotency
) -> Response:
    """Idempotency-Key. A dynamic group's filter is checked now (422 invalid_filter)."""

    async def run() -> Created:
        row = await groups.create_group(session, subject, body.model_dump())
        view = groups.GroupView(row, await groups.count_members(session, subject, row))
        return Created(body=_group_out(view), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/groups/{group_id}",
    summary="Change an asset group",
    dependencies=[
        audited("asset_group.updated", object_type="asset_group", object_param="group_id")
    ],
)
async def update_group(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    group_id: uuid.UUID,
    body: AssetGroupPatch,
    session: TenantSession,
    subject: AssetsManage,
    version: ExpectedVersion,
    response: Response,
) -> AssetGroupOut:
    """If-Match. The kind never changes."""
    row = await groups.update_group(
        session, subject, group_id, body.model_dump(exclude_unset=True), expected_version=version
    )
    set_etag(response, row.version)
    return _group_out(groups.GroupView(row, await groups.count_members(session, subject, row)))


@router.delete(
    "/groups/{group_id}",
    summary="Remove an asset group",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited("asset_group.deleted", object_type="asset_group", object_param="group_id")
    ],
)
async def delete_group(
    group_id: uuid.UUID, session: TenantSession, subject: AssetsManage, version: ExpectedVersion
) -> Response:
    """If-Match. Its assets are untouched."""
    await groups.delete_group(session, subject, group_id, expected_version=version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/groups/{group_id}/assets", summary="An asset group's assets")
async def group_assets(
    group_id: uuid.UUID, session: TenantSession, subject: AssetsView
) -> list[AssetOut]:
    """The ones you may see, by name (the count above counts the same)."""
    _, rows = await groups.group_assets(session, subject, group_id)
    return [AssetOut.of(r, subject) for r in rows]


@router.post(
    "/groups/{group_id}/members",
    summary="Add assets to a static group",
    dependencies=[
        audited("asset_group.members_added", object_type="asset_group", object_param="group_id")
    ],
)
async def add_group_members(
    group_id: uuid.UUID, body: AssetGroupMembersIn, session: TenantSession, subject: AssetsManage
) -> dict[str, int]:
    """In one step; assets already in it are left as they are. `added`: how many were new."""
    return {"added": await groups.add_members(session, subject, group_id, body.asset_ids)}


@router.delete(
    "/groups/{group_id}/members/{asset_id}",
    summary="Take an asset out of a static group",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited("asset_group.member_removed", object_type="asset_group", object_param="group_id")
    ],
)
async def remove_group_member(
    group_id: uuid.UUID, asset_id: uuid.UUID, session: TenantSession, subject: AssetsManage
) -> Response:
    """The asset itself is untouched."""
    await groups.remove_member(session, subject, group_id, asset_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- the asset picker on records (REQ-AST-025) -----------------------------------------------


class PickedAssetOut(BaseModel):
    """An asset offered by the picker; `mine`: the person's own (listed first)."""

    id: uuid.UUID
    tag: str | None
    name: str
    state_id: uuid.UUID | None
    mine: bool


PickerType = Annotated[
    uuid.UUID | None, Query(description="This product type and the types below it.")
]
PickerSite = Annotated[uuid.UUID | None, Query(description="Assets at this site.")]


@router.get("/picker", summary="Assets to attach to a record")
async def asset_picker(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and filters
    session: TenantSession,
    subject: SignedIn,
    for_user: Annotated[
        uuid.UUID | None, Query(description="Whose assets first (staff only).")
    ] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    product_type_id: PickerType = None,
    site_id: PickerSite = None,
) -> list[PickedAssetOut]:
    """The person's own (and their department's, if shown) first; staff may also search."""
    found = await refs.picker(
        session, subject, for_user=for_user, text=q, product_type=product_type_id, site=site_id
    )
    return [_picked(r) for r in found]


def _picked(ref: refs.AssetRef) -> PickedAssetOut:
    return PickedAssetOut(
        id=ref.id, tag=ref.tag, name=ref.name or "", state_id=ref.state_id, mine=ref.mine
    )


class PickedAssetPageOut(BaseModel):
    """One page of the paged picker, by name; `next_cursor` none on the last page."""

    items: list[PickedAssetOut]
    next_cursor: str | None


@router.get("/picker/search", summary="Assets to attach, filtered and paged (REQ-AST-046)")
async def asset_picker_page(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and filters
    session: TenantSession,
    subject: SignedIn,
    q: Annotated[
        str | None,
        Query(
            max_length=200, description="Part of a name, tag, barcode, serial or discovered serial."
        ),
    ] = None,
    product_type_id: PickerType = None,
    site_id: PickerSite = None,
    cursor: Annotated[str | None, Query(max_length=400)] = None,
    limit: Annotated[int, Query(ge=1, le=refs.PAGED_MAX)] = refs.PAGED_DEFAULT,
) -> PickedAssetPageOut:
    """Staff search what their asset scope reaches; anyone else only what they hold."""
    page = await refs.picker_page(
        session, subject, text=q, product_type=product_type_id, site=site_id, cursor=cursor,
        limit=limit,
    )  # fmt: skip
    return PickedAssetPageOut(items=[_picked(r) for r in page.items], next_cursor=page.next_cursor)


# --- loans (REQ-AST-029, 030, 031) -------------------------------------------------------------


class LoanableIn(BaseModel):
    """Mark the selected assets loanable or not (up to 50)."""

    model_config = ConfigDict(extra="forbid")

    asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    loanable: bool


class LoanIn(BaseModel):
    """Loan loanable, in-stock assets to a person, or a department, until a date."""

    model_config = ConfigDict(extra="forbid")

    borrower_id: uuid.UUID = Field(description="Who takes them (for a department: who collects).")
    asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    due_at: datetime
    comment: str | None = Field(default=None, max_length=2000)
    department_id: uuid.UUID | None = Field(
        default=None, description="Lent to this department, which then holds the assets."
    )
    site_id: uuid.UUID | None = Field(default=None, description="The loan's site.")


class LoanReturnIn(BaseModel):
    """Some or all of a loan's assets come back: to stock, or to repair with what is wrong."""

    model_config = ConfigDict(extra="forbid")

    asset_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    outcome: Literal["in_stock", "in_repair"] = "in_stock"
    comment: str | None = Field(default=None, max_length=2000)


class LoanAssetOut(BaseModel):
    """An asset of a loan: what it is, and when and how it came back (None while out)."""

    id: uuid.UUID
    tag: str | None
    name: str
    returned_at: datetime | None
    outcome: Literal["in_stock", "in_repair"] | None


class LoanOut(BaseModel):
    """A loan: who, until when, its status (overdue computed now) and what is still out."""

    id: uuid.UUID
    display_id: str | None = Field(default=None, description="LN-1; loans before 0130 have none.")
    borrower_id: uuid.UUID
    department_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    booking_id: uuid.UUID | None = Field(default=None, description="The booking handed over.")
    starts_at: datetime
    due_at: datetime
    closed_at: datetime | None
    comment: str | None
    status: Literal["open", "overdue", "closed"]
    outstanding: list[uuid.UUID]
    assets: list[LoanAssetOut] = Field(
        description="The loan's assets you may see, by tag (the asset scope)."
    )
    hidden_items: int = Field(
        default=0, description="How many of the loan's assets you may not see: never which."
    )
    version: int


async def _loan_out(
    session: TenantSession,
    subject: Subject,
    row: AssetLoan,
    items: list[loans.LoanAsset] | None = None,
    hidden: int | None = None,
) -> LoanOut:
    # Only the assets the person may see are named (the asset scope, #423); the rest are a count.
    if items is None:
        items = (await loans.loan_assets(session, [row.id], subject))[row.id]
    if hidden is None:
        hidden = (await loans.hidden_loan_items(session, [row.id], subject))[row.id]
    out = [a.id for a in items if a.returned_at is None]
    # The loan's own state, never only the lines this person may see: a line outside their set
    # may still be out. The last return closes the loan (`closed_at`), so that is the truth.
    status = (
        "closed"
        if row.closed_at is not None
        else loan_status(due_at=row.due_at, outstanding=max(len(out), 1), now=system_clock.now())
    )
    return LoanOut(
        id=row.id,
        display_id=row.display_id,
        borrower_id=row.borrower_id,
        department_id=row.department_id,
        site_id=row.site_id,
        booking_id=row.booking_id,
        starts_at=row.starts_at,
        due_at=row.due_at,
        closed_at=row.closed_at,
        comment=row.comment,
        status=cast("Literal['open', 'overdue', 'closed']", status),  # loan_status's three
        outstanding=out,
        assets=[
            LoanAssetOut(
                id=a.id,
                tag=a.tag,
                name=a.name,
                returned_at=a.returned_at,
                outcome=cast("Literal['in_stock', 'in_repair'] | None", a.outcome),  # 0114's check
            )
            for a in items
        ],
        hidden_items=hidden,
        version=row.version,
    )


@router.post(
    "/loanable",
    summary="Mark assets loanable or not",
    dependencies=[audited("asset.loanable_set", object_type="asset")],
)
async def set_loanable(
    body: LoanableIn, session: TenantSession, subject: AssetsManage, request: Request
) -> dict[str, int]:
    """With history on each; `changed`: how many changed."""
    changed = await loans.set_loanable(
        session, subject, body.asset_ids, loanable=body.loanable, source=source_of(request)
    )
    return {"changed": changed}


class LoanableAssetOut(BaseModel):
    """An asset that can go on a new loan now."""

    id: uuid.UUID
    tag: str | None
    name: str


@router.get("/loanable", summary="Assets that can go on a new loan now")
async def loanable_assets(
    session: TenantSession, subject: AssetsManage, q: str | None = None
) -> list[LoanableAssetOut]:
    """Loanable, in stock and not out on a loan; `q` searches tag, serial or name (50 at most)."""
    rows = await loans.available(session, subject, text_=q)
    return [LoanableAssetOut(id=r.id, tag=r.tag, name=r.name) for r in rows]


@router.get("/loans", summary="The loan register: open loans, overdue first, or by status")
async def list_loans(
    session: TenantSession,
    subject: AssetsView,
    wanted: Annotated[
        Literal["open", "overdue", "closed"] | None,
        Query(
            alias="status", description="One status; none: every loan still out (open, overdue)."
        ),
    ] = None,
    site_id: Annotated[uuid.UUID | None, Query(description="That site's loans only.")] = None,
) -> list[LoanOut]:
    """Loans still out, those past due first; or one status (closed: latest first, 200 at most)."""
    rows = await loans.open_loans(session, subject, status=wanted, site_id=site_id)
    ids = [r.id for r in rows]
    items = await loans.loan_assets(session, ids, subject)
    hidden = await loans.hidden_loan_items(session, ids, subject)
    return [await _loan_out(session, subject, r, items[r.id], hidden[r.id]) for r in rows]


@router.post(
    "/loans",
    summary="Loan assets to a person",
    status_code=status.HTTP_201_CREATED,
    response_model=LoanOut,
    responses={
        409: {
            "model": ProblemDetail,
            "description": "asset_not_loanable, asset_on_loan, asset_booked",
        }
    },
    dependencies=[audited("asset_loan.created", object_type="asset_loan")],
)
async def create_loan(
    body: LoanIn,
    session: TenantSession,
    subject: AssetsManage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """Idempotency-Key. Each asset moves to in use and is given to the borrower."""

    async def run() -> Created:
        row = await loans.create_loan(
            session, subject, borrower_id=body.borrower_id, asset_ids=body.asset_ids,
            due_at=body.due_at, comment=body.comment, source=source_of(request),
            department_id=body.department_id, site_id=body.site_id,
        )  # fmt: skip
        return Created(body=await _loan_out(session, subject, row))

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.post(
    "/loans/{loan_id}/returns",
    summary="Return some or all of a loan's assets",
    responses={404: {"model": ProblemDetail, "description": "asset_loan_not_found"}},
    dependencies=[audited("asset_loan.returned", object_type="asset_loan", object_param="loan_id")],
)
async def return_loan_items(
    loan_id: uuid.UUID, body: LoanReturnIn, session: TenantSession, subject: AssetsManage,
    request: Request,
) -> LoanOut:  # fmt: skip
    """The last return closes the loan; to repair needs a comment."""
    row = await loans.return_items(
        session, subject, loan_id, body.asset_ids, outcome=body.outcome, comment=body.comment,
        source=source_of(request),
    )  # fmt: skip
    return await _loan_out(session, subject, row)
