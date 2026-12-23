"""Procurement settings over HTTP (D-234: purchase order numbers). No logic: po_settings decides.

- `GET   /procurement/settings`: the number format and the next number it gives (nothing
  reserved); `purchase_orders.configure`.
- `PATCH /procurement/settings`: change the fields sent (If-Match; "0" before the first save).
- WP-065 B5: the invoice match tolerance, in the same settings.
"""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.procurement.domain import po_numbers as rules
from app.modules.procurement.domain.purchase_orders import CENT
from app.modules.procurement.service import po_settings as service
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/procurement",
    tags=["procurement"],
    dependencies=[Depends(rate_limit("procurement"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    },
)
Configure = Annotated[Subject, Depends(require_permission(service.CONFIGURE))]


class ProcurementSettingsOut(BaseModel):
    """How the tenant's purchase orders are numbered (D-234)."""

    prefix: str = Field(description="2-6 capital letters (PO).")
    with_year: bool = Field(description="The year raised, in the tenant's time zone (YYYY).")
    padding: int = Field(description="Digits the number is padded to (0: none).")
    restart_yearly: bool = Field(description="Numbering restarts each year (needs the year).")
    next_number: str = Field(description="What the next order would get now; never reserved.")
    invoice_tolerance_percent: Decimal = Field(
        description="B5: an invoice price or amount this many percent off the order still "
        "matches (0: any difference is flagged)."
    )
    invoice_tolerance_amount: Decimal = Field(
        description="B5: ... or this much off, in the order's currency (0: none)."
    )
    version: int = Field(description="0 until the settings are first saved.")


class ProcurementSettingsPatch(BaseModel):
    """The fields to change (only those sent)."""

    model_config = ConfigDict(extra="forbid")

    prefix: str | None = Field(default=None, min_length=2, max_length=6)
    with_year: bool | None = None
    padding: int | None = Field(default=None, ge=0, le=rules.PADDING_MAX)
    restart_yearly: bool | None = None
    invoice_tolerance_percent: Decimal | None = Field(
        default=None, ge=0, le=100, max_digits=5, decimal_places=2
    )
    invoice_tolerance_amount: Decimal | None = Field(
        default=None, ge=0, max_digits=14, decimal_places=2
    )


def _out(saved: service.Saved) -> ProcurementSettingsOut:
    fmt = saved.format
    return ProcurementSettingsOut(
        prefix=fmt.prefix,
        with_year=fmt.with_year,
        padding=fmt.padding,
        restart_yearly=fmt.restart_yearly,
        next_number=saved.next_number,
        invoice_tolerance_percent=saved.tolerance.percent.quantize(CENT),
        invoice_tolerance_amount=saved.tolerance.amount.quantize(CENT),
        version=saved.version,
    )


@router.get("/settings", summary="How purchase orders are numbered")
async def get_settings(
    session: TenantSession, subject: Configure, response: Response
) -> ProcurementSettingsOut:
    """The number format and the next number (purchase_orders.configure)."""
    saved = await service.read(session, subject)
    set_etag(response, saved.version)
    return _out(saved)


@router.patch(
    "/settings",
    summary="Change how purchase orders are numbered",
    responses={
        409: {"model": ProblemDetail, "description": "version_conflict"},
        422: {"model": ProblemDetail, "description": "A field problem (po_restart_needs_year …)."},
    },
    dependencies=[audited("procurement.settings_changed", object_type="procurement_settings")],
)
async def patch_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: ProcurementSettingsPatch,
    session: TenantSession,
    subject: Configure,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ProcurementSettingsOut:
    """Change the fields sent (If-Match). Existing numbers never change."""
    saved = await service.save(
        session,
        subject,
        body.model_dump(exclude_unset=True, exclude_none=True),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, saved.version)
    return _out(saved)
