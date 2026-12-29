"""A vendor's bank details: bank, account title and IBAN (item 34 S3, D-256).

Haider (2026-12-28, D-256): visible only with the money right, masked by default, every reveal
audited, the same pattern as licence keys (2026-12-29): a dedicated reveal right on top of seeing
them, as `software.reveal_keys` is. So, all in this file:

- see them, the IBAN masked (•••• last four): `purchase_orders.view_costs` (`may_see_bank_details`);
- change them: that and `vendors.manage` (`CHANGE_RIGHTS`);
- reveal the IBAN in clear: that and `vendors.reveal_bank_details` (`may_reveal_iban`), with a
  recent sign-in and an audit entry (the route). Administrators hold it; vendor support never
  does (support_access.py).

The IBAN is sealed with the field cipher (`field.procurement.vendor_iban`, bound to the vendor);
only its last four characters are kept in clear, for the mask. History records THAT a bank field
changed, never a value (`REDACTED` both sides), and the vendor's event names the fields only.
"""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import SESSION_SETTINGS_KEY
from app.core.errors import NotFound, PermissionDenied
from app.modules.identity_access import Subject
from app.modules.procurement.domain.vendor_finance import (
    BANK_FIELDS,
    clean_bank_details,
    iban_mask_of,
)
from app.modules.procurement.domain.vendors import Problem
from app.modules.procurement.infra.models import Vendor
from app.shared.fields import Binding, field_cipher_for, purpose
from app.shared.history import Change
from app.shared.history.config import REDACTED

IBAN = purpose(module="procurement", what="vendor_iban")

MONEY = "purchase_orders.view_costs"  # purchasing's money right (D-164)
REVEAL = "vendors.reveal_bank_details"
SEE_RIGHTS: tuple[str, ...] = (MONEY,)
CHANGE_RIGHTS: tuple[str, ...] = ("vendors.manage", MONEY)
REVEAL_RIGHTS: tuple[str, ...] = (MONEY, REVEAL)


def may_see_bank_details(subject: Subject) -> bool:
    """Whether the reader sees the bank details at all (the IBAN masked); else they are absent."""
    return all(subject.holds(right) for right in SEE_RIGHTS)


def may_reveal_iban(subject: Subject) -> bool:
    """Whether the reader may reveal the IBAN in clear (the screen offers it only then)."""
    return all(subject.holds(right) for right in REVEAL_RIGHTS)


def bank_fields_sent(values: Mapping[str, Any]) -> dict[str, Any]:
    """The bank fields in a create or update body (they never go through the plain columns)."""
    return {k: values[k] for k in BANK_FIELDS if k in values}


def _require(subject: Subject, rights: tuple[str, ...]) -> None:
    """403 naming the first right the subject lacks (the screen says which)."""
    for right in rights:
        if not subject.holds(right):
            raise PermissionDenied(params={"permission": right})


def _settings(session: AsyncSession, settings: Settings | None) -> Settings:
    if settings is not None:
        return settings
    found = session.info.get(SESSION_SETTINGS_KEY)
    return found if isinstance(found, Settings) else get_settings()


def _binding(vendor_id: uuid.UUID) -> Binding:
    return Binding(table="vendors", record_id=vendor_id, field="bank_iban")


def check_bank_details(
    subject: Subject, values: Mapping[str, Any]
) -> tuple[dict[str, Any], list[Problem]]:
    """The bank fields sent, cleaned; 403 first when the subject may not handle them."""
    sent = bank_fields_sent(values)
    if not sent:
        return {}, []
    _require(subject, CHANGE_RIGHTS)
    return clean_bank_details(sent)


async def apply_bank_details(
    session: AsyncSession,
    row: Vendor,
    cleaned: Mapping[str, Any],
    *,
    settings: Settings | None = None,
) -> list[Change]:
    """Set the cleaned bank fields on the row (the IBAN sealed); the redacted changes made.

    The row must already have its ID (the IBAN is bound to it).
    """
    changes: list[Change] = []
    for name in ("bank_name", "bank_account_title"):
        if name in cleaned and getattr(row, name) != cleaned[name]:
            changes.append(Change(name, REDACTED, REDACTED))
            setattr(row, name, cleaned[name])
    if "bank_iban" in cleaned:
        iban: str | None = cleaned["bank_iban"]
        if iban is None:
            if row.bank_iban_sealed is not None:
                changes.append(Change("bank_iban", REDACTED, REDACTED))
            row.bank_iban_sealed = None
            row.bank_iban_last4 = None
        elif iban != await _opened(session, row, settings):
            cipher = field_cipher_for(session, _settings(session, settings))
            row.bank_iban_sealed = await cipher.seal(IBAN, _binding(row.id), iban)
            row.bank_iban_last4 = iban_mask_of(iban)
            changes.append(Change("bank_iban", REDACTED, REDACTED))
    return changes


async def _opened(session: AsyncSession, row: Vendor, settings: Settings | None) -> str | None:
    """The stored IBAN in clear, only to tell whether a save changes it (never returned out)."""
    if row.bank_iban_sealed is None:
        return None
    cipher = field_cipher_for(session, _settings(session, settings))
    return await cipher.open(IBAN, _binding(row.id), row.bank_iban_sealed)


async def reveal_iban(
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    *,
    settings: Settings | None = None,
) -> tuple[str | None, bool]:
    """The vendor's IBAN in clear and whether one is stored; the route audits every call.

    (None, True): stored but the cipher can't open it (the cipher logs and counts that, never
    the value). (None, False): none stored.
    """
    if not subject.holds("vendors.view"):
        raise PermissionDenied(params={"permission": "vendors.view"})
    _require(subject, REVEAL_RIGHTS)
    row = await session.scalar(
        select(Vendor).where(Vendor.id == vendor_id, Vendor.deleted_at.is_(None))
    )
    if row is None:
        raise NotFound(code="vendor_not_found")
    if row.bank_iban_sealed is None:
        return None, False
    return await _opened(session, row, settings), True
