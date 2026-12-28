"""Vendor categories and contacts under /api/v1/procurement (item 34, VMQA-84 S1). No logic.

Reading needs `vendors.view`; managing categories, and adding, changing, removing or erasing a
contact need `vendors.manage` (Haider Q3). Writes use If-Match; creates take an Idempotency-Key.
Erasing a contact asks for a recent sign-in and is audited with IDs only (Haider Q4).
"""

import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.core.recent_auth import RecentAuth
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.procurement.domain import vendors as rules
from app.modules.procurement.domain.vendors import DocumentType
from app.modules.procurement.infra.models import VendorCategory, VendorContact, VendorDocument
from app.modules.procurement.service import vendor_categories as categories
from app.modules.procurement.service import vendor_contacts as contacts
from app.modules.procurement.service import vendor_documents as documents
from app.modules.procurement.service.contracts import tenant_today
from app.modules.procurement.service.vendors import vendor_names
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, Page, list_query, paginate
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

View = Annotated[Subject, Depends(require_permission(categories.VIEW))]
Manage = Annotated[Subject, Depends(require_permission(categories.MANAGE))]
CATEGORY_WRITE: dict[int | str, dict[str, object]] = {
    404: {"model": ProblemDetail, "description": "vendor_category_not_found"},
    409: {
        "model": ProblemDetail,
        "description": "version_conflict, vendor_category_built_in or vendor_category_in_use.",
    },
}
CONTACT_WRITE: dict[int | str, dict[str, object]] = {
    404: {"model": ProblemDetail, "description": "vendor_not_found or vendor_contact_not_found"},
    409: {
        "model": ProblemDetail,
        "description": (
            "version_conflict, vendor_contact_erased, vendor_contact_primary_needed or "
            "vendor_contacts_too_many."
        ),
    },
}

# --- categories --------------------------------------------------------------------------------


class VendorCategoryOut(BaseModel):
    """A vendor category: a built-in is named by its label, a tenant's own by `names`."""

    id: uuid.UUID
    api_name: str
    built_in: bool
    names: dict[str, str] = Field(description="A tenant's own: en/ar/ur; empty for a built-in.")
    position: int
    is_active: bool = Field(description="Retired: stays on vendors that have it, not offered.")
    colour: str
    version: int

    @classmethod
    def of(cls, row: VendorCategory) -> "VendorCategoryOut":
        """From the row."""
        return cls(
            id=row.id,
            api_name=row.api_name,
            built_in=row.built_in,
            names=dict(row.names),
            position=row.position,
            is_active=row.is_active,
            colour=row.colour,
            version=row.version,
        )


class VendorCategoryIn(BaseModel):
    """A tenant's own category."""

    model_config = ConfigDict(extra="forbid")

    api_name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,62}$")
    names: dict[str, str]
    colour: str = "grey"
    position: int = Field(default=100, ge=0, le=10_000)


class VendorCategoryPatch(BaseModel):
    """Category fields to change (a built-in keeps its label: names refused)."""

    model_config = ConfigDict(extra="forbid")

    names: dict[str, str] | None = None
    colour: str | None = None
    position: int | None = Field(default=None, ge=0, le=10_000)
    is_active: bool | None = None


@router.get("/vendor-categories", summary="Vendor categories")
async def list_vendor_categories(session: TenantSession, subject: View) -> list[VendorCategoryOut]:
    """Every live category, built-ins first, in order (retired ones too, marked)."""
    return [VendorCategoryOut.of(r) for r in await categories.list_categories(session, subject)]


@router.post(
    "/vendor-categories",
    summary="Add a vendor category",
    status_code=status.HTTP_201_CREATED,
    response_model=VendorCategoryOut,
    responses={409: {"model": ProblemDetail, "description": "vendor_category_exists"}},
    dependencies=[audited("vendor_category.created", object_type="vendor_category")],
)
async def create_vendor_category(
    body: VendorCategoryIn, session: TenantSession, subject: Manage, idempotency: Idempotency
) -> Response:
    """A tenant's own category with en/ar/ur names (English needed). Send an Idempotency-Key."""

    async def run() -> Created:
        row = await categories.create_category(session, subject, body.model_dump())
        return Created(body=VendorCategoryOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/vendor-categories/{category_id}",
    summary="Change a vendor category",
    responses=CATEGORY_WRITE,
    dependencies=[
        audited(
            "vendor_category.updated", object_type="vendor_category", object_param="category_id"
        )
    ],
)
async def patch_vendor_category(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    category_id: uuid.UUID,
    body: VendorCategoryPatch,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
) -> VendorCategoryOut:
    """Rename (a tenant's own), recolour, reorder or retire one (If-Match)."""
    row = await categories.update_category(
        session,
        subject,
        category_id,
        expected_version=version,
        changes=body.model_dump(include=body.model_fields_set),
    )
    set_etag(response, row.version)
    return VendorCategoryOut.of(row)


@router.delete(
    "/vendor-categories/{category_id}",
    summary="Remove a vendor category",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CATEGORY_WRITE,
    dependencies=[
        audited(
            "vendor_category.deleted", object_type="vendor_category", object_param="category_id"
        )
    ],
)
async def delete_vendor_category(
    category_id: uuid.UUID, session: TenantSession, subject: Manage, version: ExpectedVersion
) -> None:
    """Remove a tenant's own category no vendor has (retire a used one instead)."""
    await categories.delete_category(session, subject, category_id, expected_version=version)


# --- contacts ----------------------------------------------------------------------------------


class VendorContactOut(BaseModel):
    """A person at a vendor; `masked` names what this reader may not see (D-180)."""

    id: uuid.UUID
    vendor_id: uuid.UUID
    name: str | None
    job_title: str | None
    email: str | None
    phone: str | None
    notes: str | None
    is_primary: bool
    erased: bool = Field(description="Its personal data was erased on request (Haider Q4).")
    masked: list[str] = Field(description="Fields withheld from this reader (support sessions).")
    updated_at: datetime
    version: int

    @classmethod
    def of(cls, row: VendorContact, shown: dict[str, object]) -> "VendorContactOut":
        """From the row, as `vendor_contacts.shown` lets this request see it."""
        return cls.model_validate(
            {
                **shown,
                "id": row.id,
                "vendor_id": row.vendor_id,
                "is_primary": row.is_primary,
                "erased": row.erased_at is not None,
                "updated_at": row.updated_at,
                "version": row.version,
            }
        )


class VendorContactIn(BaseModel):
    """A new contact: a name, an e-mail or a phone at least."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=rules.SHORT_MAX)
    job_title: str | None = Field(default=None, max_length=rules.SHORT_MAX)
    email: str | None = Field(default=None, max_length=rules.EMAIL_MAX)
    phone: str | None = Field(default=None, max_length=rules.SHORT_MAX)
    notes: str | None = Field(default=None, max_length=rules.TEXT_MAX)
    is_primary: bool = False


class VendorContactPatch(BaseModel):
    """Contact fields to change (only those sent; null clears one)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=rules.SHORT_MAX)
    job_title: str | None = Field(default=None, max_length=rules.SHORT_MAX)
    email: str | None = Field(default=None, max_length=rules.EMAIL_MAX)
    phone: str | None = Field(default=None, max_length=rules.SHORT_MAX)
    notes: str | None = Field(default=None, max_length=rules.TEXT_MAX)
    is_primary: bool | None = None


@router.get(
    "/vendors/{vendor_id}/contacts",
    summary="A vendor's contacts",
    responses={404: {"model": ProblemDetail, "description": "vendor_not_found"}},
)
async def list_vendor_contacts(
    vendor_id: uuid.UUID, session: TenantSession, subject: View
) -> list[VendorContactOut]:
    """The live contacts, the primary first; e-mail and phone withheld for support (D-180)."""
    rows = await contacts.list_contacts(session, subject, vendor_id)
    return [VendorContactOut.of(r, contacts.shown(session, r)) for r in rows]


@router.post(
    "/vendors/{vendor_id}/contacts",
    summary="Add a vendor contact",
    status_code=status.HTTP_201_CREATED,
    response_model=VendorContactOut,
    responses=CONTACT_WRITE,
    dependencies=[audited("vendor_contact.added", object_type="vendor", object_param="vendor_id")],
)
async def add_vendor_contact(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    vendor_id: uuid.UUID,
    body: VendorContactIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new contact; the vendor's first is its primary. Send an Idempotency-Key."""

    async def run() -> Created:
        row = await contacts.add_contact(
            session, subject, vendor_id, body.model_dump(), source=source_of(request)
        )
        out = VendorContactOut.of(row, contacts.shown(session, row))
        return Created(body=out, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/vendors/{vendor_id}/contacts/{contact_id}",
    summary="Change a vendor contact",
    responses=CONTACT_WRITE,
    dependencies=[
        audited("vendor_contact.updated", object_type="vendor", object_param="vendor_id")
    ],
)
async def patch_vendor_contact(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    vendor_id: uuid.UUID,
    contact_id: uuid.UUID,
    body: VendorContactPatch,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> VendorContactOut:
    """Change the fields sent (If-Match); making one primary makes the others not."""
    sent = body.model_dump(include=body.model_fields_set)
    values = {k: v for k, v in sent.items() if v is not None or k != "is_primary"}
    row = await contacts.update_contact(
        session,
        subject,
        vendor_id,
        contact_id,
        values,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return VendorContactOut.of(row, contacts.shown(session, row))


@router.delete(
    "/vendors/{vendor_id}/contacts/{contact_id}",
    summary="Remove a vendor contact",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONTACT_WRITE,
    dependencies=[
        audited("vendor_contact.removed", object_type="vendor", object_param="vendor_id")
    ],
)
async def remove_vendor_contact(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    vendor_id: uuid.UUID,
    contact_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """Remove one (If-Match); the next becomes primary if it was."""
    await contacts.remove_contact(
        session,
        subject,
        vendor_id,
        contact_id,
        expected_version=version,
        source=source_of(request),
    )


@router.post(
    "/vendors/{vendor_id}/contacts/{contact_id}/erase",
    summary="Erase a vendor contact's personal data",
    responses=CONTACT_WRITE,
    dependencies=[
        RecentAuth,
        audited("vendor_contact.erased", object_type="vendor", object_param="vendor_id"),
    ],
)
async def erase_vendor_contact(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    vendor_id: uuid.UUID,
    contact_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> VendorContactOut:
    """Blank its name, job title, e-mail, phone and notes for good (Haider Q4; If-Match).

    Asks for a recent sign-in. The audit entry names the vendor and the contact by ID only.
    """
    row = await contacts.erase_contact(
        session,
        subject,
        vendor_id,
        contact_id,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return VendorContactOut.of(row, contacts.shown(session, row))


# --- documents (S2: a type, an expiry date and reminders; Haider Q2) ------------------------


DOCUMENT_WRITE: dict[int | str, dict[str, object]] = {
    404: {"model": ProblemDetail, "description": "vendor_not_found or vendor_document_not_found"},
    409: {"model": ProblemDetail, "description": "version_conflict or vendor_documents_too_many."},
}


class VendorDocumentOut(BaseModel):
    """A vendor's document; its files are listed by the files API (record `vendor`)."""

    id: uuid.UUID
    vendor_id: uuid.UUID
    document_type: DocumentType
    reference: str | None
    issued_on: date | None
    expires_on: date | None = Field(description="Reminders 30 and 7 days before, if set.")
    notes: str | None
    updated_at: datetime
    version: int

    @classmethod
    def of(cls, row: VendorDocument) -> "VendorDocumentOut":
        """From the row."""
        return cls(
            id=row.id,
            vendor_id=row.vendor_id,
            document_type=DocumentType(row.document_type),
            reference=row.reference,
            issued_on=row.issued_on,
            expires_on=row.expires_on,
            notes=row.notes,
            updated_at=row.updated_at,
            version=row.version,
        )


class VendorDocumentIn(BaseModel):
    """A new document: its type at least."""

    model_config = ConfigDict(extra="forbid")

    document_type: DocumentType
    reference: str | None = Field(default=None, max_length=rules.DOCUMENT_REFERENCE_MAX)
    issued_on: date | None = None
    expires_on: date | None = None
    notes: str | None = Field(default=None, max_length=rules.TEXT_MAX)


class VendorDocumentPatch(BaseModel):
    """Document fields to change (only those sent; null clears an optional one)."""

    model_config = ConfigDict(extra="forbid")

    document_type: DocumentType | None = None
    reference: str | None = Field(default=None, max_length=rules.DOCUMENT_REFERENCE_MAX)
    issued_on: date | None = None
    expires_on: date | None = None
    notes: str | None = Field(default=None, max_length=rules.TEXT_MAX)


@router.get(
    "/vendors/{vendor_id}/documents",
    summary="A vendor's documents",
    responses={404: {"model": ProblemDetail, "description": "vendor_not_found"}},
)
async def list_vendor_documents(
    vendor_id: uuid.UUID, session: TenantSession, subject: View
) -> list[VendorDocumentOut]:
    """The live documents, the soonest to expire first."""
    rows = await documents.list_documents(session, subject, vendor_id)
    return [VendorDocumentOut.of(r) for r in rows]


@router.post(
    "/vendors/{vendor_id}/documents",
    summary="Add a vendor document",
    status_code=status.HTTP_201_CREATED,
    response_model=VendorDocumentOut,
    responses=DOCUMENT_WRITE,
    dependencies=[audited("vendor_document.added", object_type="vendor", object_param="vendor_id")],
)
async def add_vendor_document(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    vendor_id: uuid.UUID,
    body: VendorDocumentIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new document; attach its files after, to owner `vendor_document`. Idempotency-Key."""

    async def run() -> Created:
        row = await documents.add_document(
            session, subject, vendor_id, body.model_dump(), source=source_of(request)
        )
        return Created(body=VendorDocumentOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/vendors/{vendor_id}/documents/{document_id}",
    summary="Change a vendor document",
    responses=DOCUMENT_WRITE,
    dependencies=[
        audited("vendor_document.updated", object_type="vendor", object_param="vendor_id")
    ],
)
async def patch_vendor_document(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    vendor_id: uuid.UUID,
    document_id: uuid.UUID,
    body: VendorDocumentPatch,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> VendorDocumentOut:
    """Change the fields sent (If-Match); a new expiry date starts its reminders over."""
    sent = body.model_dump(include=body.model_fields_set)
    values = {k: v for k, v in sent.items() if v is not None or k != "document_type"}
    row = await documents.update_document(
        session,
        subject,
        vendor_id,
        document_id,
        values,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return VendorDocumentOut.of(row)


@router.delete(
    "/vendors/{vendor_id}/documents/{document_id}",
    summary="Remove a vendor document",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=DOCUMENT_WRITE,
    dependencies=[
        audited("vendor_document.removed", object_type="vendor", object_param="vendor_id")
    ],
)
async def remove_vendor_document(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    vendor_id: uuid.UUID,
    document_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """Remove one (If-Match); no more reminders for it."""
    await documents.remove_document(
        session,
        subject,
        vendor_id,
        document_id,
        expected_version=version,
        source=source_of(request),
    )


class ExpiringDocumentOut(VendorDocumentOut):
    """A document in the "Documents expiring" view, with its vendor's name."""

    vendor_name: str


@router.get("/vendor-documents/expiring", summary="Vendor documents expiring")
async def expiring_vendor_documents(
    session: TenantSession,
    subject: View,
    query: Annotated[ListQuery, Depends(list_query(documents.DOCUMENT_FIELDS))],
) -> Page[ExpiringDocumentOut]:
    """Live documents expired or expiring within 30 days, the soonest first, by vendor."""
    today = await tenant_today(session)
    page = await paginate(session, documents.expiring_rows(subject, today), query)
    names = await vendor_names(session, [r.vendor_id for r in page.rows])
    return Page[ExpiringDocumentOut](
        items=[
            ExpiringDocumentOut(
                **VendorDocumentOut.of(r).model_dump(), vendor_name=names.get(str(r.vendor_id), "")
            )
            for r in page.rows
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )
