"""The data-wipe record's pure rules (B9 data-wipe, D-257). No I/O.

A device whose product type stores data needs a record of how its data was wiped before it is
disposed of. The methods follow NIST SP 800-88's grouping so an auditor recognises them (clear,
purge, destroy), plus a vendor's service and `other` (with a note):

- `vendor_service` names the vendor (procurement's); the person who wiped it is optional;
- every other method names the person who wiped it;
- `other` says what was done (a note);
- the day is never after today (the tenant's calendar: the caller passes "today");
- a certificate is required for the methods in `CERTIFICATE_REQUIRED_FOR` (D-257: the lanes'
  recommendation is "for a vendor's service"; Haider may make it optional always by emptying it).

Problems are field problems with labelled codes (`errors.field.<code>`), all at once.
"""

from datetime import date
from enum import StrEnum

from app.modules.assets.domain.catalogue import Problem


class DataWipeMethod(StrEnum):
    """How the data was wiped (labels `asset_wipe_method.<code>`). Same list as 9013's check."""

    OVERWRITE = "overwrite"  # clear
    CRYPTOGRAPHIC_ERASE = "cryptographic_erase"  # purge
    DEGAUSS = "degauss"  # purge
    PHYSICAL_DESTRUCTION = "physical_destruction"  # destroy
    VENDOR_SERVICE = "vendor_service"
    OTHER = "other"


# NIST SP 800-88's groups, in the form's order (labels `asset_wipe_group.<key>`).
METHOD_GROUPS: tuple[tuple[str, tuple[DataWipeMethod, ...]], ...] = (
    ("clear", (DataWipeMethod.OVERWRITE,)),
    ("purge", (DataWipeMethod.CRYPTOGRAPHIC_ERASE, DataWipeMethod.DEGAUSS)),
    ("destroy", (DataWipeMethod.PHYSICAL_DESTRUCTION,)),
    ("elsewhere", (DataWipeMethod.VENDOR_SERVICE, DataWipeMethod.OTHER)),
)

# D-257 (open for Haider): the methods whose record needs a certificate. One line to change.
CERTIFICATE_REQUIRED_FOR: frozenset[DataWipeMethod] = frozenset({DataWipeMethod.VENDOR_SERVICE})

NOTE_MAX = 1000  # as 9013's check

# The refusal when a device that stores data is disposed of without a live record.
WIPE_REQUIRED = "asset_disposal_wipe_required"
# The same, for a fitted component disposed of with its parent (components="dispose"), naming the
# component (params `asset`: its tag, else its name): the parent may have its own record (lane A).
COMPONENT_WIPE_REQUIRED = "asset_disposal_component_wipe_required"


def method_of(code: str | None) -> DataWipeMethod | None:
    """The method for a code, or None when it is no method."""
    try:
        return None if code is None else DataWipeMethod(code)
    except ValueError:
        return None


def _general(method: str | None, wiped_on: date | None, today: date, note: str) -> list[Problem]:
    """The method, the day and the note's length: the same for every method."""
    problems: list[Problem] = []
    if method is None:
        problems.append(Problem("method", "required"))
    elif method_of(method) is None:
        problems.append(Problem("method", "invalid_choice"))
    if wiped_on is None:
        problems.append(Problem("wiped_on", "required"))
    elif wiped_on > today:
        problems.append(Problem("wiped_on", "asset_wipe_date_in_future"))
    if len(note) > NOTE_MAX:
        problems.append(Problem("note", "value_too_long", (("max", NOTE_MAX),)))
    return problems


def _for_method(
    chosen: DataWipeMethod, wiped_by: object, vendor: object, note: str, certificate: object
) -> list[Problem]:
    """Who, what and the certificate: what the chosen method asks for."""
    problems: list[Problem] = []
    if chosen is DataWipeMethod.VENDOR_SERVICE:
        if vendor is None:
            problems.append(Problem("vendor_id", "asset_wipe_vendor_required"))
    elif wiped_by is None:
        problems.append(Problem("wiped_by_id", "asset_wipe_person_required"))
    if chosen is DataWipeMethod.OTHER and not note:
        problems.append(Problem("note", "asset_wipe_note_required"))
    if chosen in CERTIFICATE_REQUIRED_FOR and certificate is None:
        problems.append(Problem("certificate_file_id", "asset_wipe_certificate_required"))
    return problems


def wipe_problems(  # noqa: PLR0913 - one field each, checked together
    *,
    method: str | None,
    wiped_on: date | None,
    today: date,
    wiped_by: object,
    vendor: object,
    note: str | None,
    certificate: object,
) -> list[Problem]:
    """What is wrong with a wipe record, field by field (all at once, never the first only).

    `wiped_by`, `vendor` and `certificate` are only checked for presence here (None or not); the
    service checks that they exist, are active and are the tenant's.
    """
    text = (note or "").strip()
    problems = _general(method, wiped_on, today, text)
    chosen = method_of(method)
    if chosen is not None:
        problems += _for_method(chosen, wiped_by, vendor, text, certificate)
    return problems


def cleaned_vendor(method: DataWipeMethod, vendor: object) -> object:
    """Only a vendor's service names a vendor (9013's check): any other method drops it."""
    return vendor if method is DataWipeMethod.VENDOR_SERVICE else None
