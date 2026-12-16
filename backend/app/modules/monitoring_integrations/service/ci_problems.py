"""A CI's open MonetX problems, read-only (REQ-CMDB-012: "open MonetX problems on the CI page").

The list is MonetX's live answer for the CI's devices (severity, state, since and title), so it
agrees with the health chip's live count even without a webhook; problems SupportX stored from
the webhook (codes only, never the text) stand in for a device MonetX couldn't be asked about.
Titles are never stored. When MonetX can't be reached, the stored part still shows and the
answer says titles are unavailable: never an error (the coordinator's conditions, 12-15).
Visible only to a reader who may see the CI (404 before MonetX is asked).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import NotFound
from app.core.logging import get_logger
from app.modules import cmdb
from app.modules.identity_access import Subject
from app.modules.monitoring_integrations.domain.problems import (
    ProblemInvalid,
    ProblemState,
    parse,
)
from app.modules.monitoring_integrations.infra.models import (
    MonitoredDevice,
    MonitoringConnection,
    MonitoringProblem,
)
from app.modules.monitoring_integrations.infra.monetx_client import MonitoringUnavailableError
from app.modules.monitoring_integrations.service.connections import client_for

log = get_logger(__name__)

TITLE_MAX = 300  # a title is outside text: cut, and shown as plain text only
RECOVERED = "recovered"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class OpenProblem:
    """One open problem as the CI page shows it."""

    external_id: str
    severity: str
    state: str
    opened_at: datetime | None
    title: str | None  # None: MonetX couldn't be asked, or didn't name it


@dataclass(frozen=True)
class CiProblems:
    """A CI's open problems, newest first; `titles_unavailable` when MonetX couldn't be read."""

    items: list[OpenProblem]
    titles_unavailable: bool


def _titles(items: list[Mapping[str, Any]]) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in items:
        external, title = item.get("id"), item.get("title")
        if isinstance(external, str | int) and isinstance(title, str) and title.strip():
            found[str(external)] = title.strip()[:TITLE_MAX]
    return found


async def _stored_open(session: AsyncSession, device: MonitoredDevice) -> list[MonitoringProblem]:
    """What the webhook stored as open for a device (codes only): when MonetX can't be asked."""
    return list(
        await session.scalars(
            select(MonitoringProblem).where(
                MonitoringProblem.connection_id == device.connection_id,
                MonitoringProblem.state != RECOVERED,
                MonitoringProblem.device_ids.cast(JSONB).contains([device.external_id]),
            )
        )
    )


async def ci_problems(
    session: AsyncSession, subject: Subject, settings: Settings, ci_id: uuid.UUID
) -> CiProblems:
    """The open problems of the MonetX devices this CI is (404 for a CI the reader can't see)."""
    if ci_id not in await cmdb.visible_ci_ids(session, subject, [ci_id]):
        raise NotFound(code="cmdb_ci_not_found")
    devices = list(
        await session.scalars(select(MonitoredDevice).where(MonitoredDevice.ci_id == ci_id))
    )
    if not devices:
        return CiProblems([], titles_unavailable=False)
    # The device's open problems as MonetX reports them now (lane C, #955: the health count is
    # live, so the list is too). Stored rows stand in only for a device MonetX couldn't be asked
    # about: when it answered, a stored row it didn't name has recovered (a missed webhook), so
    # it never comes back as open (lane C's #955 follow-up).
    live: dict[str, OpenProblem] = {}
    stored: list[MonitoringProblem] = []
    unavailable = False
    for device in devices:
        connection = await session.get(MonitoringConnection, device.connection_id)
        answer: list[Mapping[str, Any]] | None = None
        if connection is not None and connection.enabled:
            try:
                client = await client_for(session, settings, connection)
                answer = await client.device_problems(device.external_id)
            except MonitoringUnavailableError as error:
                log.warning("monitoring_problem_titles_unavailable", code=error.code)
        if answer is None:
            unavailable = True
            stored += await _stored_open(session, device)
            continue
        titles = _titles(answer)
        for item in answer:
            try:
                found = parse(item)
            except ProblemInvalid:
                continue  # one bad item never hides the rest
            if found.state is ProblemState.RECOVERED:
                continue
            live[found.external_id] = OpenProblem(
                found.external_id,
                found.severity.value,
                found.state.value,
                found.opened_at,
                titles.get(found.external_id),
            )
    items = list(live.values()) + [
        OpenProblem(p.external_id, p.severity, p.state, p.opened_at, None)
        for p in {p.external_id: p for p in stored}.values()
        if p.external_id not in live
    ]
    # Newest first; one with no start time last (never a None-to-None comparison).
    items.sort(key=lambda p: p.opened_at or _EPOCH, reverse=True)
    return CiProblems(items, titles_unavailable=unavailable)
