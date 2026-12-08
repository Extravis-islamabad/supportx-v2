"""People as a report projection (ADR-056 §6; lane B): `rpt_identity_access_person`, 0234.

A report names a requester, technician or holder through this, never through `users`:

- **The name only** (D-180): the view has no address, phone, username or identity-provider
  subject. A name that is an address reads as empty (the console's stand-in), as
  `masking.shown_name` withholds it while contacts are masked.
- **Erased people** (D-171, ADR-052 step 5) read as the placeholder the erasure job wrote in the
  name's place ("Erased person <code>"), as the app shows them, never the old name, in reports
  saved earlier too (the view reads the row as it is now). Deactivated people keep their names.
- **Who sees names:** names are shown by default (D-180), as the shared "user" reference names
  people on every list. A request whose support grant masks names (D-180's tick) is offered no
  field. Measures about one person stay `check_people`'s (REQ-DSH-040, D-199): the name is a
  person dimension, so grouping or filtering by it counts as per-person as the source's own
  person fields do; analytics applies that to the joined report.
- **Rows:** every live person of the tenant (`true()`): a related person is never a secret
  (the source's own person reference already names them).
"""

from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa
from sqlalchemy import ColumnElement, FromClause, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access.service.masking import names_masked
from app.shared.api.filters import FieldType
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ProjectionField,
    register_projection,
    unregister_projection,
)

NAME = "identity_access.person"
VIEW_NAME = "rpt_identity_access_person"

FIELDS: Mapping[str, ProjectionField] = {
    # A person: grouping or filtering by it gives measures about one person (REQ-DSH-040).
    "name": ProjectionField(
        "name",
        FieldType.STRING,
        "report_field.name",
        # The name is its own words, shown as it is (TEXT: lane B's OK for reports S6).
        Dimension(DimensionKind.TEXT, person=True),
    ),
}
VIEW_TABLE = sa.table(
    VIEW_NAME,
    sa.column("tenant_id", sa.Uuid()),
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
)


def visible_field_names(session: AsyncSession) -> frozenset[str]:
    """The name, unless this request's support grant masks names (D-180)."""
    return frozenset() if names_masked(session) else frozenset(FIELDS)


class PersonProjection:
    """`identity_access.person`, registered at import (ADR-056 §3)."""

    @property
    def name(self) -> str:
        """`<module>.<entity>`."""
        return NAME

    @property
    def view(self) -> FromClause:
        """The view's columns."""
        return VIEW_TABLE

    @property
    def key(self) -> str:
        """Joined to a source's person ID."""
        return "id"

    @property
    def fields(self) -> Mapping[str, ProjectionField]:
        """The name (no internal columns)."""
        return FIELDS

    async def visible_fields(self, session: AsyncSession, subject: Any) -> frozenset[str]:  # noqa: ANN401 - Subject; the port is typed for shared code
        """The name, unless names are masked for this request."""
        del subject
        return visible_field_names(session)

    async def visible_rows(self, session: AsyncSession, subject: Any) -> ColumnElement[bool]:  # noqa: ANN401 - Subject; the port is typed for shared code
        """Every live person of the tenant (the view already keeps to it)."""
        del session, subject
        return true()


PROJECTION = PersonProjection()


def register() -> None:
    """Make people joinable in other modules' reports (at import)."""
    register_projection(PROJECTION)


def unregister() -> None:
    """Undo `register` (tests)."""
    unregister_projection(NAME)
