"""Names for a request's lookup answers (WP-047b S2c; REQ-CAT-009; lane C's #659 review).

A lookup answer keeps only IDs. The record pages name what was chosen, each through its owning
module and only for a reader who may see it (the coordinator's condition): an asset through
`assets.asset_refs`, a CI through `cmdb.ci_refs`, a site or a department by its name. A record the
reader may not see, or one gone since, is `None`: the page says "a record you can't view" and
never its name.
"""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import assets, cmdb, service_catalog
from app.modules.identity_access import Subject
from app.modules.organization import department_names, site_names
from app.modules.work_items.infra.models import WorkItem


def _ids(value: object) -> list[uuid.UUID]:
    given = value if isinstance(value, list) else [value]
    found: list[uuid.UUID] = []
    for v in given:
        try:
            found.append(uuid.UUID(str(v)))
        except ValueError:
            continue
    return found


async def answer_names(  # noqa: C901 - one step per kind of record, flat
    session: AsyncSession,
    subject: Subject,
    record: WorkItem,
    answers: Mapping[str, Any],
) -> dict[uuid.UUID, str | None]:
    """Each ID a lookup answer names: its name for this reader, or None when they may not see it.

    The caller has decided the reader may see the record itself, and passes only the answers
    this reader may see: the portal its requester's questions only (lane C's #659 review: never
    a technician's or an approver's lookup, by name or otherwise); staff the record's answers.
    """
    if record.catalog_item_id is None or not answers:
        return {}
    item = await service_catalog.item_decides(
        session, record.catalog_item_id, record.catalog_item_version
    )
    if item is None:
        return {}
    by_kind: dict[str, list[uuid.UUID]] = {}
    for key, kind, _scope in item.lookups:
        if key in answers:
            by_kind.setdefault(kind, []).extend(_ids(answers[key]))
    names: dict[uuid.UUID, str | None] = {}
    if wanted := by_kind.get("asset"):
        for asset_id, ref in (await assets.asset_refs(session, subject, wanted)).items():
            hidden = ref.hidden or ref.gone or ref.name is None
            names[asset_id] = (
                None if hidden else (f"{ref.tag} · {ref.name}" if ref.tag else ref.name)
            )
    if wanted := by_kind.get("ci"):
        for ci_id, ci in (await cmdb.ci_refs(session, subject, wanted)).items():
            hidden = ci.hidden or ci.gone or ci.name is None
            names[ci_id] = None if hidden else f"{ci.display_id} · {ci.name}"
    if wanted := by_kind.get("site"):
        found = await site_names(session, wanted)
        names |= {s: found.get(s) for s in wanted}
    if wanted := by_kind.get("department"):
        found = await department_names(session, wanted)
        names |= {d: found.get(d) for d in wanted}
    return names
