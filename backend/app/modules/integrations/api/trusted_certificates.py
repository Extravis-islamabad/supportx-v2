"""Trusted CA certificates HTTP API under /api/v1/integrations/trusted-certificates (D-250).

The installation's list of the organisation's own CA certificates, which every outbound
connection trusts beside the public CAs. Installation admins only (Haider 12-25): a single-tenant
installation's tenant admins; on a multi-tenant one the home tenant's, and with none set the
operator's `supportx-install trust add` only. Adding and removing ask for a recent sign-in and are
audited twice: the installation's platform chain (by the service) and the admin's own tenant log
(here). The upload is the file's bytes, base64 in JSON (PEM or DER, 64 KB at most). Certificates
are public: nothing here is secret. No business logic here.
"""

import base64
import binascii
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import FieldError, PermissionDenied, ProblemDetail, ValidationFailed
from app.core.recent_auth import RecentAuth
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.modules.integrations.domain import trusted_certificates as rules
from app.modules.integrations.service import trusted_certificates as service
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit

# base64 of the largest upload, with its padding.
ENCODED_MAX = (rules.MAX_UPLOAD_BYTES + 2) // 3 * 4
Responses = dict[int | str, dict[str, object]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {
        "model": ProblemDetail,
        "description": (
            "Not an installation admin (trusted_certificates_installation_admin_only), or only "
            "the operator's command changes this installation's list "
            "(trusted_certificates_operator_only)."
        ),
    },
}

router = APIRouter(
    prefix="/integrations/trusted-certificates",
    tags=["integrations"],
    dependencies=[Depends(rate_limit("integrations"))],
    responses=RESPONSES,
)


async def _installation_admin(
    request: Request,
    subject: Annotated[Any, Depends(require_permission(service.MANAGE_TRUST))],  # noqa: ANN401 - identity_access's Subject
) -> Subject:
    """The caller, when they may see and change the installation's list (else 403)."""
    settings = request.app.state.settings
    refusal = rules.installation_admin_refusal(
        tenant_admin=subject.is_tenant_admin,
        person=subject.person,
        support_grant=subject.support_grant_id is not None,
        multi_tenant=bool(settings.multi_tenant),
        home_tenant_id=settings.home_tenant_id,
        tenant_id=subject.tenant_id,
    )
    if refusal is not None:
        raise PermissionDenied(code=refusal)
    found: Subject = subject
    return found


InstallationAdmin = Annotated[Subject, Depends(_installation_admin)]


class TrustedCertificateOut(BaseModel):
    """One trusted certificate: public facts only."""

    id: uuid.UUID
    subject: str
    issuer: str
    fingerprint: str = Field(description="SHA-256, colon-separated, as browsers show it.")
    not_before: datetime
    not_after: datetime
    expiring: bool = Field(description="Within 30 days of its end: the page warns.")
    added_at: datetime

    @classmethod
    def of(cls, shown: service.Shown) -> "TrustedCertificateOut":
        """From the service's view."""
        return cls(
            id=shown.id,
            subject=shown.subject,
            issuer=shown.issuer,
            fingerprint=shown.fingerprint,
            not_before=shown.not_before,
            not_after=shown.not_after,
            expiring=shown.expiring,
            added_at=shown.added_at,
        )


class TrustedCertificatesOut(BaseModel):
    """The installation's list, soonest to expire first."""

    certificates: list[TrustedCertificateOut]
    limit: int = Field(description="The most the list holds.")


class TrustedCertificateIn(BaseModel):
    """A certificate file: its bytes, base64. PEM (one or several) or DER."""

    model_config = ConfigDict(extra="forbid")

    certificate: str = Field(min_length=1, max_length=ENCODED_MAX)


class TrustedCertificatesAddedOut(BaseModel):
    """The certificates the upload added (all of the file's, or none)."""

    added: list[TrustedCertificateOut]


def _decoded(body: TrustedCertificateIn) -> bytes:
    try:
        return base64.b64decode(body.certificate, validate=True)
    except (binascii.Error, ValueError):
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.certificate",
                    code=rules.NOT_A_CERTIFICATE,
                    message_key=f"errors.field.{rules.NOT_A_CERTIFICATE}",
                )
            ]
        ) from None


@router.get("", summary="Trusted CA certificates")
async def list_trusted_certificates(
    request: Request, subject: InstallationAdmin
) -> TrustedCertificatesOut:
    """The installation's list: who each certificate names, its fingerprint and its end."""
    del subject
    async with request.app.state.db.platform_session() as platform:
        shown = await service.listed(platform)
    return TrustedCertificatesOut(
        certificates=[TrustedCertificateOut.of(s) for s in shown], limit=rules.MAX_CERTIFICATES
    )


@router.post(
    "",
    summary="Trust a CA certificate file",
    status_code=status.HTTP_201_CREATED,
    response_model=TrustedCertificatesAddedOut,
    dependencies=[RecentAuth],
    responses={
        422: {
            "model": ProblemDetail,
            "description": "Not a CA certificate the rules accept, already trusted, or too many.",
        }
    },
)
async def add_trusted_certificate(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: TrustedCertificateIn,
    request: Request,
    session: TenantSession,
    subject: InstallationAdmin,
    idempotency: Idempotency,
    note: Annotated[
        AuditNote, audited("trusted_certificate.added", object_type="trusted_certificate")
    ],
) -> Response:
    """Send an Idempotency-Key. Outbound connections trust it within a minute.

    The sign-in server (LDAPS) trusts it after the operator's `supportx-install trust apply`,
    which restarts it: about a minute with no new sign-ins.
    """
    data = _decoded(body)

    async def run() -> Created:
        async with request.app.state.db.platform_session() as platform:
            added, details = await service.add(platform, data, subject.user_id, source="console")
        note.object_id = str(added[0].id)
        note.details = details
        await service.announce(session, [a.id for a in added], "added")
        out = TrustedCertificatesAddedOut(added=[TrustedCertificateOut.of(a) for a in added])
        return Created(body=out)

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.delete(
    "/{certificate_id}",
    summary="Stop trusting a CA certificate",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[RecentAuth],
    responses={
        404: {
            "model": ProblemDetail,
            "description": "Not in the list (trusted_certificate_not_found).",
        }
    },
)
async def remove_trusted_certificate(
    certificate_id: uuid.UUID,
    request: Request,
    session: TenantSession,
    subject: InstallationAdmin,
    note: Annotated[
        AuditNote,
        audited(
            "trusted_certificate.removed",
            object_type="trusted_certificate",
            object_param="certificate_id",
        ),
    ],
) -> Response:
    """Never refused for use: connections that relied on it fail their certificate check after."""
    async with request.app.state.db.platform_session() as platform:
        note.details = await service.remove(
            platform, certificate_id, subject.user_id, source="console"
        )
    await service.announce(session, [certificate_id], "removed")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
