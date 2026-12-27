"""Names of a contract's references, as the reader may see them (WP-054 S1; rule d).

A contract points at an owner (a person), the people it tells of renewals (WP-065 B4), a vendor,
sites and a parent contract. The list and the
record name them here, never by ID. Each kind is named once per response:

- the owner by display name (identity_access.user_names), as every history line names its actor;
- the vendor by its name (procurement's own table; the record names who it is with);
- sites (organization.site_names) only for a reader who may view sites, otherwise `restricted`;
- the parent contract by its display ID and name.

Something since removed is `gone`; a label is never an ID.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject, user_names
from app.modules.organization import site_names
from app.modules.procurement.infra.models import Contract, Vendor

SITES_VIEW = "sites.view"


@dataclass(frozen=True)
class RefName:
    """How one reference reads: its label, or why it has none."""

    label: str | None = None
    restricted: bool = False  # the reader may not see it now
    gone: bool = False  # it no longer exists


async def names_for(
    session: AsyncSession, subject: Subject, rows: Iterable[Contract]
) -> dict[str, RefName]:
    """{referenced id: how it reads} for every reference of `rows`, one query per kind."""
    rows = list(rows)
    people = {str(r.owner_id) for r in rows} | {str(p) for r in rows for p in (r.notify_ids or [])}
    vendors = {r.vendor_id for r in rows}
    sites = {str(s) for r in rows for s in (r.site_ids or [])}
    parents = {r.parent_id for r in rows if r.parent_id is not None}
    out: dict[str, RefName] = {}
    if people:
        named = await user_names(session, sorted(people))
        out |= {p: RefName(label=named[p]) if p in named else RefName(gone=True) for p in people}
    if vendors:
        found = dict(
            (await session.execute(select(Vendor.id, Vendor.name).where(Vendor.id.in_(vendors))))
            .tuples()
            .all()
        )
        out |= {
            str(v): RefName(label=found[v]) if v in found else RefName(gone=True) for v in vendors
        }
    if sites:
        if not subject.holds(SITES_VIEW):
            out |= dict.fromkeys(sites, RefName(restricted=True))
        else:
            named_sites = await site_names(session, [uuid.UUID(s) for s in sorted(sites)])
            out |= {
                s: RefName(label=named_sites[uuid.UUID(s)])
                if uuid.UUID(s) in named_sites
                else RefName(gone=True)
                for s in sites
            }
    if parents:
        found_parents = {
            pid: f"{display} · {name}"
            for pid, display, name in (
                await session.execute(
                    select(Contract.id, Contract.display_id, Contract.name).where(
                        Contract.id.in_(parents), Contract.deleted_at.is_(None)
                    )
                )
            )
            .tuples()
            .all()
        }
        out |= {
            str(p): RefName(label=found_parents[p]) if p in found_parents else RefName(gone=True)
            for p in parents
        }
    return out
