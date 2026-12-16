"""Raising one record with everything that goes with it (the create route, an order's lines).

A record, then in the same transaction what the person chose with it: its source record for a
change (REQ-CHG-002), the assets (REQ-AST-025) and CIs (WP-053 S5) it is about, and the records
its form's answers name (WP-047b S2c). The create route and each line of an order (WP-047b S4b,
REQ-SR-013) raise through here, so a line is checked and linked exactly as a single request is.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject
from app.modules.work_items.domain.types import WorkItemType, WorkItemTypeCode
from app.modules.work_items.service import (
    asset_links,
    change_links,
    ci_links,
    form_links,
)
from app.modules.work_items.service import work_items as service
from app.shared.history import Source

WITH_ASSETS = frozenset({WorkItemTypeCode.INCIDENT, WorkItemTypeCode.SERVICE_REQUEST})


async def raise_record(  # noqa: PLR0913 - the record's inputs and the engine's context
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    values: Mapping[str, Any],
    *,
    source: Source,
    holders: service.PermissionHolders,
) -> service.WorkItemView:
    """The new record, linked to what was chosen with it; nothing is committed here."""
    values = dict(values)
    from_record = values.pop("from_record_id", None)
    if from_record is not None and wtype.code is not WorkItemTypeCode.CHANGE:
        raise service.field_errors([("from_record_id", "not_allowed")])
    asset_ids = values.pop("asset_ids", None) or []
    if asset_ids and wtype.code not in WITH_ASSETS:
        raise service.field_errors([("asset_ids", "not_allowed")])
    ci_ids = values.pop("ci_ids", None) or []
    if ci_ids and not ci_links.links_cis(wtype):
        raise service.field_errors([("ci_ids", "not_allowed")])
    view = await service.create(session, subject, wtype, values, source=source, holders=holders)
    if from_record is not None:  # REQ-CHG-002: linked to its source, on both records
        await change_links.link_new(session, subject, view.record, from_record, source=source)
    if asset_ids:  # REQ-AST-025: in the same transaction as the record
        await asset_links.link_new(session, subject, view.record, asset_ids, source=source)
    if ci_ids:  # WP-053 S5 (REQ-SR-019 AC1): attached even with no CI field shown
        await ci_links.link_new(session, subject, view.record, ci_ids, source=source)
    # WP-047b S2c (REQ-CAT-009 AC3): a request's chosen assets and CIs, linked.
    await form_links.link_form_records(session, subject, view.record, source=source)
    return view


__all__ = ["WITH_ASSETS", "raise_record"]
