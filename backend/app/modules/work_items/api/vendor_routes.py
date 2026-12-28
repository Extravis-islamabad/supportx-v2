"""Vendors and contracts linked to a record (BID-035): list, link and unlink.

    GET    /{record_id}/vendors                the record's vendors, as they are now
    POST   /{record_id}/vendors                link vendors (Idempotency-Key; vendors.view)
    DELETE /{record_id}/vendors/{link_id}      unlink one (If-Match on the link)
    GET    /{record_id}/contracts              the record's contracts, as the reader may see them
    POST   /{record_id}/contracts              link contracts (Idempotency-Key; contracts.view)
    DELETE /{record_id}/contracts/{link_id}    unlink one (If-Match on the link)

A removed vendor or contract is listed marked `gone`, a contract the reader may not see marked
`restricted`, without its name or number: never a bare ID, never a 404 on the record.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.entitlements import requires_feature
from app.modules import procurement
from app.modules.identity_access import Subject
from app.modules.licensing import Feature
from app.modules.work_items.domain.types import WorkItemType
from app.modules.work_items.infra.models import WorkItemContract, WorkItemVendor
from app.modules.work_items.service import vendor_links as service
from app.shared.api.concurrency import ExpectedVersion
from app.shared.api.idempotency import Created, Idempotency
from app.shared.history import source_of

CONFLICT_409: dict[int | str, dict[str, object]] = {
    409: {"description": "Someone changed the link meanwhile (RFC 9457 problem)."}
}


class WorkItemVendorOut(BaseModel):
    """One linked vendor, as it is now."""

    id: uuid.UUID = Field(description="The link (for unlinking).")
    vendor_id: uuid.UUID
    name: str | None = Field(description="None when the vendor was removed.")
    active: bool = Field(description="It may still be picked for a new link.")
    gone: bool = Field(description="The vendor was removed.")
    source: str = Field(description="How it was linked: ui, api.")
    version: int
    created_at: datetime

    @classmethod
    def of(cls, row: WorkItemVendor, ref: procurement.VendorRef) -> "WorkItemVendorOut":
        """The link with the vendor as it is now."""
        return cls(
            id=row.id,
            vendor_id=row.vendor_id,
            name=None if ref.gone else ref.name,
            active=ref.active,
            gone=ref.gone,
            source=row.source,
            version=row.version,
            created_at=row.created_at,
        )


class WorkItemVendorsOut(BaseModel):
    """A record's linked vendors, in the order they were linked."""

    items: list[WorkItemVendorOut]


class WorkItemVendorsIn(BaseModel):
    """Vendors to link; ones already linked are left as they are."""

    model_config = ConfigDict(extra="forbid")

    vendor_ids: list[uuid.UUID] = Field(min_length=1, max_length=service.MAX_LINKS)


class WorkItemContractOut(BaseModel):
    """One linked contract; never more than the reader may see of it (never its cost)."""

    id: uuid.UUID = Field(description="The link (for unlinking).")
    contract_id: uuid.UUID
    display_id: str | None = Field(description="CON-12; none when gone or restricted.")
    name: str | None = Field(description="None when gone or restricted.")
    gone: bool = Field(description="The contract was removed.")
    restricted: bool = Field(description="You may not see contracts.")
    source: str = Field(description="How it was linked: ui, api.")
    version: int
    created_at: datetime

    @classmethod
    def of(cls, row: WorkItemContract, ref: procurement.ContractRef) -> "WorkItemContractOut":
        """The link with the contract as the reader may see it."""
        hidden = ref.gone or ref.restricted
        return cls(
            id=row.id,
            contract_id=row.contract_id,
            display_id=None if hidden else ref.display_id,
            name=None if hidden else ref.name,
            gone=ref.gone,
            restricted=ref.restricted,
            source=row.source,
            version=row.version,
            created_at=row.created_at,
        )


class WorkItemContractsOut(BaseModel):
    """A record's linked contracts, in the order they were linked."""

    items: list[WorkItemContractOut]


class WorkItemContractsIn(BaseModel):
    """Contracts to link; ones already linked are left as they are."""

    model_config = ConfigDict(extra="forbid")

    contract_ids: list[uuid.UUID] = Field(min_length=1, max_length=service.MAX_LINKS)


def add_vendor_routes(router: APIRouter, wtype: WorkItemType) -> None:  # noqa: C901 - six routes
    """The record's vendors and contracts."""
    View = Annotated[Subject, Depends(require_permission(wtype.permission("view")))]  # noqa: N806 - type alias
    licensed = [requires_feature(Feature.PROCUREMENT)]

    async def vendors_out(
        session: TenantSession, subject: Subject, record_id: uuid.UUID
    ) -> WorkItemVendorsOut:
        found = await service.linked_vendors(session, subject, wtype, record_id)
        return WorkItemVendorsOut(items=[WorkItemVendorOut.of(row, ref) for row, ref in found])

    async def contracts_out(
        session: TenantSession, subject: Subject, record_id: uuid.UUID
    ) -> WorkItemContractsOut:
        found = await service.linked_contracts(session, subject, wtype, record_id)
        return WorkItemContractsOut(items=[WorkItemContractOut.of(row, ref) for row, ref in found])

    @router.get("/{record_id}/vendors", summary="Vendors linked to a record", dependencies=licensed)
    async def list_vendors(
        record_id: uuid.UUID, session: TenantSession, subject: View
    ) -> WorkItemVendorsOut:
        """In the order they were linked; a removed vendor marked, never named."""
        return await vendors_out(session, subject, record_id)

    @router.post(
        "/{record_id}/vendors",
        summary="Link vendors to a record",
        status_code=status.HTTP_201_CREATED,
        response_model=WorkItemVendorsOut,
        dependencies=licensed,
    )
    async def link_vendors(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        body: WorkItemVendorsIn,
        session: TenantSession,
        subject: View,
        idempotency: Idempotency,
        request: Request,
    ) -> Response:
        """Link vendors: the record's edit right and vendors.view; active vendors, 10 a record."""

        async def run() -> Created:
            await service.link_vendors(
                session, subject, wtype, record_id, body.vendor_ids, source=source_of(request)
            )
            return Created(body=await vendors_out(session, subject, record_id))

        return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)

    @router.delete(
        "/{record_id}/vendors/{link_id}",
        summary="Unlink a vendor",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=CONFLICT_409,
        dependencies=licensed,
    )
    async def unlink_vendor(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        link_id: uuid.UUID,
        version: ExpectedVersion,
        session: TenantSession,
        subject: View,
        request: Request,
    ) -> Response:
        """Needs If-Match on the link; history names the vendor taken off."""
        await service.unlink_vendor(
            session,
            subject,
            wtype,
            record_id,
            link_id,
            expected_version=version,
            source=source_of(request),
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.get(
        "/{record_id}/contracts", summary="Contracts linked to a record", dependencies=licensed
    )
    async def list_contracts(
        record_id: uuid.UUID, session: TenantSession, subject: View
    ) -> WorkItemContractsOut:
        """In the order they were linked; removed or restricted ones marked, never named."""
        return await contracts_out(session, subject, record_id)

    @router.post(
        "/{record_id}/contracts",
        summary="Link contracts to a record",
        status_code=status.HTTP_201_CREATED,
        response_model=WorkItemContractsOut,
        dependencies=licensed,
    )
    async def link_contracts(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        body: WorkItemContractsIn,
        session: TenantSession,
        subject: View,
        idempotency: Idempotency,
        request: Request,
    ) -> Response:
        """Link contracts: the record's edit right and contracts.view; 10 a record."""

        async def run() -> Created:
            await service.link_contracts(
                session, subject, wtype, record_id, body.contract_ids, source=source_of(request)
            )
            return Created(body=await contracts_out(session, subject, record_id))

        return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)

    @router.delete(
        "/{record_id}/contracts/{link_id}",
        summary="Unlink a contract",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=CONFLICT_409,
        dependencies=licensed,
    )
    async def unlink_contract(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        link_id: uuid.UUID,
        version: ExpectedVersion,
        session: TenantSession,
        subject: View,
        request: Request,
    ) -> Response:
        """Needs If-Match on the link; history names the contract taken off."""
        await service.unlink_contract(
            session,
            subject,
            wtype,
            record_id,
            link_id,
            expected_version=version,
            source=source_of(request),
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["add_vendor_routes"]
