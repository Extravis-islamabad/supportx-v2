"""The MonetX client: the module's only way out, and it only ever reads (ADR-017, D-001).

**GET only, by construction.** The one method this module names is `GET` (`_READ`); there's no
write call, no write verb and no request body. `tests/test_monetx_contract.py` reads this file
and fails if that ever changes (the coordinator's S6 condition 1).

Every call goes through `app/shared/egress` (ADR-043 §8): the address checked and pinned, TLS
verified, no redirects followed, a 10 s limit. The API token travels only as a secret header,
which egress never logs or returns. MonetX's API has no docs yet (D-172), so the paths and fields
below are our assumption, written down in `tests/fixtures/monetx-openapi.yaml`, and the
`FakeMonetX` serves exactly that.
"""

import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import urlencode

from app.modules.monitoring_integrations.domain.monitoring import (
    ADDRESS_BLOCKED,
    INSECURE,
    INVALID_ANSWER,
    KIND_MAX,
    REFUSED,
    TOO_LARGE,
    UNREACHABLE,
)
from app.shared.egress import Allowance, Destination, EgressError, OutboundRequest, send

_READ = "GET"  # the only method this module ever sends
_HTTP_REFUSED = frozenset({401, 403})
PAGE = 500
# The most devices or links one import holds in memory: a hostile or broken MonetX that never
# stops paging (or ignores `limit`) is refused, never allowed to exhaust the worker (lane C, #640).
MAX_ITEMS = 50_000


class MonitoringUnavailableError(Exception):
    """MonetX couldn't be read; `code` is a labelled reason, never MonetX's own text."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Device:
    """A MonetX device, as the topology import uses it."""

    id: str
    name: str
    kind: str
    group: str | None


@dataclass(frozen=True)
class Link:
    """A MonetX link between two devices."""

    id: str
    from_id: str
    to_id: str
    kind: str | None = None  # ASSUMED (D-172, 0252): the link's kind, for the admin's map


@dataclass(frozen=True)
class DeviceHealth:
    """One device's health as MonetX reports it (its own status word, mapped by the domain)."""

    status: str
    since: datetime | None
    problem_count: int


class MonetXTransport(Protocol):
    """Reads one MonetX path: the decoded JSON, or `MonitoringUnavailableError`."""

    async def read(self, path: str, query: Mapping[str, str]) -> Any:  # noqa: ANN401 - JSON
        """GET `path` with `query`."""
        ...


class EgressTransport:
    """MonetX over `app/shared/egress`: the real transport."""

    def __init__(
        self,
        *,
        base_url: str,
        token: str,
        allowance: Allowance,
        tenant_id: uuid.UUID,
        destination: Destination | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._token = token
        self._allowance = allowance
        self._tenant = tenant_id
        self._destination = destination

    async def read(self, path: str, query: Mapping[str, str]) -> Any:  # noqa: ANN401 - JSON
        """One guarded read; the token only as a secret header."""
        url = f"{self._base}{path}"
        if query:
            url = f"{url}?{urlencode(query)}"
        request = OutboundRequest(
            method=_READ,
            url=url,
            headers={"Accept": "application/json"},
            secret_headers={"Authorization": f"Bearer {self._token}"},
        )
        try:
            response = await send(
                request,
                allowance=self._allowance,
                module="monitoring_integrations",
                tenant_id=self._tenant,
                destination=self._destination,
            )
        except EgressError as error:
            raise MonitoringUnavailableError(_reason(error)) from None
        try:
            return json.loads(response.body)
        except ValueError:
            raise MonitoringUnavailableError(INVALID_ANSWER) from None


def _reason(error: EgressError) -> str:
    """Egress's code as ours (a labelled reason, never MonetX's text).

    `blocked` is an address this installation's outbound rules refuse (for a hosted
    installation, a private MonetX waits for the relay, D-172). The same code everywhere.
    """
    if error.code == "blocked":
        return ADDRESS_BLOCKED
    if error.code == "insecure":
        return INSECURE
    if error.status in _HTTP_REFUSED:
        return REFUSED
    return UNREACHABLE


def _text(value: object, field: str) -> str:
    if not isinstance(value, str | int) or str(value) == "":
        raise MonitoringUnavailableError(INVALID_ANSWER) from ValueError(field)
    return str(value)


def _when(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class MonetXClient:
    """What S6 reads: devices, links and health. Pages through cursors; never writes."""

    def __init__(self, transport: MonetXTransport) -> None:
        self._transport = transport

    async def _pages(
        self, path: str, extra: Mapping[str, str] | None = None
    ) -> list[Mapping[str, Any]]:
        items: list[Mapping[str, Any]] = []
        cursor: str | None = None
        seen = 0  # every item MonetX sent, readable or not
        while True:  # ends: every page adds items or stops, and MAX_ITEMS bounds the total
            query = {
                **(extra or {}),
                "limit": str(PAGE),
                **({"cursor": cursor} if cursor else {}),
            }
            page = await self._transport.read(path, query)
            if not isinstance(page, Mapping) or not isinstance(page.get("items"), list):
                raise MonitoringUnavailableError(INVALID_ANSWER)
            got = page["items"]
            seen += len(got)
            if seen > MAX_ITEMS:
                raise MonitoringUnavailableError(TOO_LARGE)
            items.extend(i for i in got if isinstance(i, Mapping))
            nxt = page.get("next_cursor")
            if not isinstance(nxt, str) or not nxt:
                return items
            if not got or nxt == cursor:  # an empty page or a repeated cursor: a loop
                raise MonitoringUnavailableError(INVALID_ANSWER)
            cursor = nxt

    async def check(self) -> None:
        """A connection test: one small read."""
        await self._transport.read("/api/v1/devices", {"limit": "1"})

    async def devices(self) -> list[Device]:
        """Every device MonetX reports for this connection."""
        return [
            Device(
                id=_text(item.get("id"), "id"),
                name=_text(item.get("name") or item.get("id"), "name")[:200],
                kind=str(item.get("kind") or ""),
                group=str(item["group"]) if item.get("group") not in (None, "") else None,
            )
            for item in await self._pages("/api/v1/devices")
        ]

    async def links(self) -> list[Link]:
        """Every link between two devices."""
        return [
            Link(
                id=_text(item.get("id"), "id"),
                from_id=_text(item.get("from"), "from"),
                to_id=_text(item.get("to"), "to"),
                kind=item["kind"][:KIND_MAX] if isinstance(item.get("kind"), str) else None,
            )
            for item in await self._pages("/api/v1/links")
        ]

    async def problems(self, since: datetime) -> list[Mapping[str, Any]]:
        """Problems changed since `since` (S7a's catch-up), as MonetX sent them; GET only.

        Raw items: the caller parses each (`domain.problems.parse`), so one bad item never
        stops the rest. Bounded like every list (`MAX_ITEMS`).
        """
        return await self._pages("/api/v1/problems", {"since": since.isoformat()})

    async def device_problems(self, device_id: str) -> list[Mapping[str, Any]]:
        """One device's problems, as MonetX sent them (REQ-CMDB-012's titles on the CI page).

        ASSUMED (D-172, to confirm with the MonetX team): a `device_ids` filter (a comma-separated
        list, as Zabbix 7.0's problem.get takes `hostids`; MonetX is built on Zabbix 7.0) on the
        same list S7a reads, with `since` then optional. Raw items, GET only, bounded.
        """
        return await self._pages("/api/v1/problems", {"device_ids": device_id})

    async def health(self, device_ids: Sequence[str]) -> dict[str, DeviceHealth]:
        """Health of these devices; a device MonetX doesn't report is left out."""
        if not device_ids:
            return {}
        page = await self._transport.read("/api/v1/health", {"device_ids": ",".join(device_ids)})
        if not isinstance(page, Mapping) or not isinstance(page.get("items"), list):
            raise MonitoringUnavailableError(INVALID_ANSWER)
        found: dict[str, DeviceHealth] = {}
        for item in page["items"]:
            if not isinstance(item, Mapping) or item.get("device_id") is None:
                continue
            count = item.get("problem_count")
            found[str(item["device_id"])] = DeviceHealth(
                status=str(item.get("status") or ""),
                since=_when(item.get("since")),
                problem_count=count if isinstance(count, int) and count >= 0 else 0,
            )
        return found
