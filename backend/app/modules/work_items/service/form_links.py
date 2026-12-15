"""A request's lookup answers linked as its assets and CIs (WP-047b S2c; REQ-CAT-009 AC3).

The chosen asset is linked to the request as any linked asset (REQ-INC-015), and a chosen CI as
any linked CI, through the same link services: each re-checks that the person may see what they
link, in the same transaction as the record (the coordinator's condition 2), so the owners'
approver kinds (REQ-SR-031) find them. Answers keep only the IDs.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import service_catalog
from app.modules.identity_access import Subject
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service import asset_links, ci_links
from app.shared.history import Source


def _ids(value: object) -> list[uuid.UUID]:
    given = value if isinstance(value, list) else [value]
    found: list[uuid.UUID] = []
    for v in given:
        try:
            found.append(uuid.UUID(str(v)))
        except ValueError:
            continue  # refused by the form's own check before this runs
    return found


async def link_form_records(
    session: AsyncSession, subject: Subject, record: WorkItem, *, source: Source
) -> None:
    """Link the assets and CIs the request's lookup answers name (none: nothing happens)."""
    if record.catalog_item_id is None or not record.answers:
        return
    item = await service_catalog.item_decides(
        session, record.catalog_item_id, record.catalog_item_version
    )
    if item is None or not item.lookups:
        return
    answers = dict(record.answers)
    chosen_assets: list[uuid.UUID] = []
    chosen_cis: list[uuid.UUID] = []
    for key, kind, _scope in item.lookups:
        if kind == "asset":
            chosen_assets += _ids(answers.get(key)) if answers.get(key) else []
        elif kind == "ci":
            chosen_cis += _ids(answers.get(key)) if answers.get(key) else []
    # Two questions may name the same record: linked once (the link services skip it too).
    chosen_assets, chosen_cis = list(dict.fromkeys(chosen_assets)), list(dict.fromkeys(chosen_cis))
    if chosen_assets:
        await asset_links.link_new(session, subject, record, chosen_assets, source=source)
    if chosen_cis:
        await ci_links.link_new(session, subject, record, chosen_cis, source=source)
