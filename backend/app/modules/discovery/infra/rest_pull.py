"""A REST pull's read: pages of JSON through the guarded client (WP-065 I3; ADR-059).

Built on a publicly documented shape (Microsoft Graph's device list: OAuth client credentials,
`value` holding the records, `@odata.nextLink` the next page) until the bank names its product
(D-233, D-243); the contract file beside this one says what is read and why.

Everything the API sends is untrusted (lane B's I3 review):
- every call goes through app/shared/egress (pinned IP, SSRF rules, no redirects), asking for no
  content coding and refusing one anyway;
- bytes are counted across pages before each page is parsed: a page asks egress for at most what
  is left of the run's budget, so the cap holds mid-stream (condition 6);
- a page is parsed with RecursionError and ValueError caught, then its depth checked (5);
- a next link must pass the address rules, keep the configured origin and never repeat (1); its
  query is the server's paging state, never stored, logged or shown;
- a 401 asks for a new token once, for OAuth only; an API key's 401 fails at once (2);
- a 429 or 503 waits for its Retry-After (seconds or a date; missing or bad is 30 s, never more
  than 30 s), at most 3 times a page; every wait counts against the run's deadline and stops when
  the run is cancelled, paused or its source removed (4);
- the token request sends the client secret in its body only, reads at most 64 KiB, and its
  access token is never logged or shown (3).

A failure is a labelled code only: never a body, a header or an address.

A pull is not replayable (a live system changes between reads): a run that dies reads again from
the first page, and the source's match key keeps it from making a record twice (lane C's #1075).
"""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

from app.modules.discovery.domain import rest_pull as rules
from app.shared.connectors.ports import SecretType
from app.shared.egress import Allowance, EgressError, OutboundRequest, OutboundResponse, send
from app.shared.egress.client import MAX_DOWNLOAD_BYTES
from app.shared.imports import domain as core

MODULE = "discovery"

PAGE_BYTES = 4 << 20  # a Graph page of 1,000 devices is ~2-3 MiB
RUN_BYTES = MAX_DOWNLOAD_BYTES  # 25 MiB across every page of a run
TOKEN_BYTES = 64 << 10
MAX_PAGES = 200
RUN_SECONDS = 600.0  # the whole pull, waits included
CALL_SECONDS = 60.0  # one page or token call
RETRY_AFTER_DEFAULT = 30.0
RETRY_AFTER_MAX = 30.0
RETRIES_PER_PAGE = 3
MAX_TOKENS = 2  # token requests per run: the first and one refresh after a 401
MAX_DEPTH = 32
MAX_COLUMNS = 200
COLUMN_NAME_MAX = 200
_WAIT_STEP = 1.0  # how often a wait looks at whether the run was stopped

UNAUTHORIZED = "import_rest_unauthorized"
RATE_LIMITED = "import_rest_rate_limited"
DEADLINE = "import_rest_deadline"
TOO_LARGE = "import_rest_too_large"
TOO_MANY_PAGES = "import_rest_too_many_pages"
TOO_MANY_COLUMNS = "import_rest_too_many_columns"
NOT_JSON = "import_rest_not_json"
TOO_DEEP = "import_rest_too_deep"
ITEMS_MISSING = "import_rest_items_missing"
ENCODED = "import_rest_encoded"
NEXT_LINK_INVALID = "import_rest_next_link_invalid"
NEXT_LINK_ORIGIN = "import_rest_next_link_origin"
NEXT_LINK_LOOP = "import_rest_next_link_loop"
TOKEN_REFUSED = "import_rest_token_refused"  # noqa: S105 - a label code
TOKEN_INVALID = "import_rest_token_invalid"  # noqa: S105 - a label code
CREDENTIAL_MISSING = "import_rest_credential_missing"
CREDENTIAL_TYPE = "import_rest_credential_type"
CREDENTIAL_UNREADABLE = "import_rest_credential_unreadable"
# Egress's stable codes, each with its own label (never the status line or body).
FETCH = {
    code: f"import_rest_{code}"
    for code in (
        "blocked",
        "unreachable",
        "timeout",
        "too_large",
        "tls",
        "redirect",
        "http_status",
        "invalid",
        "insecure",
    )
}
FETCH_FAILED = "import_rest_fetch_failed"  # an egress code this list does not know yet

_UNAUTHORIZED, _TOO_MANY, _UNAVAILABLE = 401, 429, 503
_TOKEN_CLIENT_ERRORS = frozenset({400, 401})
_IDENTITY = {"", "identity"}
_JSON_START = (b"{",)

Stopped = Callable[[], Awaitable[bool]]


class RestRefused(core.ReaderRefused):
    """The pull can't go on: the run fails with this code (rows already applied stay)."""


@dataclass(frozen=True)
class Credential:
    """The source's credential for the pull: its type and value (never logged)."""

    secret_type: str
    value: str


def retry_after(headers: Sequence[tuple[str, str]], now: datetime) -> float:
    """Seconds to wait from a Retry-After header: seconds or an HTTP date, never over 30.

    Missing, negative or unreadable counts as 30 s (lane B's I3 condition 4).
    """
    value = next((v.strip() for k, v in headers if k.lower() == "retry-after"), "")
    seconds: float | None = None
    if value.isascii() and value.isdigit():
        seconds = float(value)
    elif value:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            when = None
        if when is not None and when.tzinfo is not None:
            seconds = (when - now).total_seconds()
    if seconds is None or seconds < 0:
        return RETRY_AFTER_DEFAULT
    return min(seconds, RETRY_AFTER_MAX)


def _depth_ok(document: object) -> bool:
    """Whether no object or list nests deeper than MAX_DEPTH (iterative: no recursion)."""
    stack: list[tuple[object, int]] = [(document, 1)]
    while stack:
        value, depth = stack.pop()
        if isinstance(value, dict):
            children: Sequence[object] = list(value.values())
        elif isinstance(value, list):
            children = value
        else:
            continue
        if depth > MAX_DEPTH:
            return False
        stack += [(child, depth + 1) for child in children]
    return True


def parse_page(body: bytes) -> Mapping[str, object]:
    """A page's JSON object, or RestRefused: sniffed, parsed with errors caught, depth checked."""
    if not body.lstrip().startswith(_JSON_START):
        raise RestRefused(NOT_JSON)  # a page is an object; never trust Content-Type
    try:
        document = json.loads(body)
    except RecursionError:
        raise RestRefused(TOO_DEEP) from None
    except ValueError:  # JSONDecodeError and UnicodeDecodeError
        raise RestRefused(NOT_JSON) from None
    if not isinstance(document, dict) or not _depth_ok(document):
        raise RestRefused(TOO_DEEP if isinstance(document, dict) else NOT_JSON)
    return document


def _clean_name(name: str) -> bool:
    return 0 < len(name) <= COLUMN_NAME_MAX and rules.clean(name)


def flatten(item: Mapping[str, object]) -> dict[str, str]:
    """A record as columns: nested objects joined with ".", lists as JSON, null as empty.

    A key with a control character, or a column name over COLUMN_NAME_MAX, is dropped.
    """
    out: dict[str, str] = {}
    stack: list[tuple[str, Mapping[str, object]]] = [("", item)]
    while stack:
        prefix, here = stack.pop()
        for key, value in here.items():
            name = f"{prefix}{key}"
            if not isinstance(key, str) or not _clean_name(name):
                continue
            if isinstance(value, dict):
                stack.append((f"{name}.", value))
            elif isinstance(value, list):
                out[name] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            elif value is None:
                out[name] = ""
            elif isinstance(value, bool):
                out[name] = "true" if value else "false"
            else:
                out[name] = str(value)
    return out


@dataclass
class Pull:
    """One run's pull: its settings, credential and bounds, and what it has read so far."""

    settings: Mapping[str, object]
    credential: Credential | None
    allowance: Allowance
    tenant_id: uuid.UUID
    stopped: Stopped
    egress: Mapping[str, object] = field(default_factory=dict)  # tests: resolver and backend
    clock: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    token: str | None = None
    tokens_asked: int = 0
    bytes_read: int = 0
    pages: int = 0
    seen: set[str] = field(default_factory=set)
    deadline: float = 0.0

    def __post_init__(self) -> None:
        """Start the run's clock and check the credential fits the authentication kind."""
        self.deadline = self.clock() + RUN_SECONDS
        self._check_credential()

    @property
    def oauth(self) -> bool:
        """Whether the pull signs in with OAuth client credentials (else an API key)."""
        return self.settings.get("auth") == "oauth_client_credentials"

    def _check_credential(self) -> None:
        if self.credential is None:
            raise RestRefused(CREDENTIAL_MISSING)
        wanted = SecretType.CLIENT_SECRET if self.oauth else SecretType.API_TOKEN
        if self.credential.secret_type != wanted:
            raise RestRefused(CREDENTIAL_TYPE)

    def _left(self) -> float:
        left = self.deadline - self.clock()
        if left <= 0:
            raise RestRefused(DEADLINE)
        return left

    async def _wait(self, seconds: float) -> bool:
        """Wait, a step at a time; False when the run was stopped meanwhile."""
        end = self.clock() + seconds
        while (left := end - self.clock()) > 0:
            if self.deadline - self.clock() <= left:
                raise RestRefused(DEADLINE)  # the wait would outlast the run
            if await self.stopped():
                return False
            await self.sleep(min(_WAIT_STEP, left))
        return not await self.stopped()

    async def _send(
        self, request: OutboundRequest, *, max_bytes: int, accept: frozenset[int]
    ) -> OutboundResponse:
        try:
            response = await send(
                request,
                allowance=self.allowance,
                module=MODULE,
                tenant_id=self.tenant_id,
                max_bytes=max_bytes,
                total_seconds=min(CALL_SECONDS, self._left()),
                accept_statuses=accept,
                **self.egress,  # type: ignore[arg-type]  # tests: a resolver and a mock backend
            )
        except EgressError as error:
            raise RestRefused(FETCH.get(error.code, FETCH_FAILED)) from None
        coding = {v.strip().lower() for k, v in response.headers if k.lower() == "content-encoding"}
        if coding - _IDENTITY:
            raise RestRefused(ENCODED)
        return response

    async def _new_token(self) -> str:
        """An access token by client credentials: the secret in the body, never the address."""
        if self.tokens_asked >= MAX_TOKENS:
            raise RestRefused(UNAUTHORIZED)
        self.tokens_asked += 1
        assert self.credential is not None  # noqa: S101 - checked at construction
        form = {
            "grant_type": "client_credentials",
            "client_id": str(self.settings["client_id"]),
            "client_secret": self.credential.value,
        }
        if self.settings.get("scope"):
            form["scope"] = str(self.settings["scope"])
        request = OutboundRequest(
            "POST",
            str(self.settings["token_url"]),
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "Accept-Encoding": "identity",
            },
            body=urlencode(form).encode("ascii"),
        )
        response = await self._send(request, max_bytes=TOKEN_BYTES, accept=_TOKEN_CLIENT_ERRORS)
        if response.status in _TOKEN_CLIENT_ERRORS:
            raise RestRefused(TOKEN_REFUSED)
        try:
            answer = json.loads(response.body)
        except (ValueError, RecursionError):
            raise RestRefused(TOKEN_INVALID) from None
        token = answer.get("access_token") if isinstance(answer, dict) else None
        kind = answer.get("token_type", "Bearer") if isinstance(answer, dict) else ""
        if (
            not isinstance(token, str)
            or not token
            or rules.credential_problem(token) is not None
            or not isinstance(kind, str)
            or kind.lower() != "bearer"
        ):
            raise RestRefused(TOKEN_INVALID)
        return token

    async def _auth(self) -> dict[str, str]:
        assert self.credential is not None  # noqa: S101 - checked at construction
        if self.oauth:
            if self.token is None:
                self.token = await self._new_token()
            return {"Authorization": f"Bearer {self.token}"}
        if self.settings.get("api_key_header") == "x_api_key":
            return {"X-API-Key": self.credential.value}
        return {"Authorization": f"Bearer {self.credential.value}"}

    async def _get(self, url: str, max_bytes: int) -> OutboundResponse:
        request = OutboundRequest(
            "GET",
            url,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            secret_headers=await self._auth(),
        )
        try:
            return await self._send(
                request,
                max_bytes=max_bytes,
                accept=frozenset({_UNAUTHORIZED, _TOO_MANY, _UNAVAILABLE}),
            )
        except RestRefused as refused:
            if refused.code == FETCH["too_large"]:
                raise RestRefused(TOO_LARGE) from None  # the run's budget, not one call's
            raise

    async def page(self, url: str) -> Mapping[str, object] | None:
        """One page, parsed; None when the run was stopped during a wait."""
        if self.pages >= MAX_PAGES:
            raise RestRefused(TOO_MANY_PAGES)
        retries = 0
        while True:
            left = RUN_BYTES - self.bytes_read
            if left <= 0:
                raise RestRefused(TOO_LARGE)
            response = await self._get(url, min(PAGE_BYTES, left))
            self.bytes_read += len(response.body)  # every body counts, a 429's too
            if response.status == _UNAUTHORIZED:
                if not self.oauth:
                    raise RestRefused(UNAUTHORIZED)  # an API key won't get better by asking
                self.token = await self._new_token()  # refused past MAX_TOKENS
                continue
            if response.status in {_TOO_MANY, _UNAVAILABLE}:
                retries += 1
                if retries > RETRIES_PER_PAGE:
                    raise RestRefused(RATE_LIMITED)
                if not await self._wait(retry_after(response.headers, self.now())):
                    return None
                continue
            self.pages += 1
            return parse_page(response.body)

    def next_link(self, page: Mapping[str, object]) -> str | None:
        """The next page's address, checked; None when this was the last page."""
        if self.settings.get("paging") != "next_link":
            return None
        link = rules.path_value(page, self._path("next_link_path"))
        if link is None:
            return None
        if rules.next_link_problem(link) is not None:
            raise RestRefused(NEXT_LINK_INVALID)
        assert isinstance(link, str)  # noqa: S101 - next_link_problem refuses anything else
        if not rules.same_origin(str(self.settings["url"]), link):
            raise RestRefused(NEXT_LINK_ORIGIN)  # the token never goes to another origin
        if link in self.seen:
            raise RestRefused(NEXT_LINK_LOOP)
        self.seen.add(link)
        return link

    def _path(self, key: str) -> list[str]:
        value = self.settings.get(key)
        return [str(part) for part in value] if isinstance(value, list) else []

    def items(self, page: Mapping[str, object]) -> list[object]:
        """The page's records, at the source's items path (refused when not a list)."""
        found = rules.path_value(page, self._path("items_path"))
        if not isinstance(found, list):
            raise RestRefused(ITEMS_MISSING)
        return found


def _heading(records: Sequence[dict[str, str]]) -> list[str]:
    """The columns: every key of the first page, in the order first seen."""
    heading: dict[str, None] = {}
    for record in records:
        for name in record:
            heading.setdefault(name, None)
    if len(heading) > MAX_COLUMNS:
        raise RestRefused(TOO_MANY_COLUMNS)
    return list(heading)


@dataclass
class RestRows:
    """A pull's rows: the first page read at run start (its keys are the header), the rest on."""

    pull: Pull
    first: list[object]
    after_first: str | None
    heading: list[str] = field(default_factory=list)

    @property
    def replayable(self) -> bool:
        """A live system changes between reads: a dead run reads again from the first page."""
        return False

    def header(self) -> Sequence[str]:
        """The first page's keys, flattened (later new keys are not read)."""
        return self.heading

    def _cells(self, item: object) -> list[str]:
        # A record that is not an object is kept as an empty row, which the run then counts as a
        # failed row (no match key value), rather than dropped unseen (lane B's I3 condition 5).
        record = flatten(item) if isinstance(item, dict) else {}
        return [record.get(name, "") for name in self.heading]

    async def rows(self) -> AsyncIterator[core.SourceRow]:
        """Every record, page after page; between pages the run's stop is checked."""
        number = 0
        for item in self.first:
            number += 1
            yield core.SourceRow(number, self._cells(item))
        link = self.after_first
        while link is not None:
            if await self.pull.stopped():
                return  # the core sees the cancel and finishes the run as cancelled
            page = await self.pull.page(link)
            if page is None:
                return
            for item in self.pull.items(page):
                number += 1
                yield core.SourceRow(number, self._cells(item))
            link = self.pull.next_link(page)


async def start(pull: Pull) -> RestRows:
    """The first page: read at run start, so the run knows its header before any row."""
    url = str(pull.settings["url"])
    pull.seen.add(url)
    page = await pull.page(url)
    if page is None:
        return RestRows(pull, [], None)
    first = pull.items(page)
    reader = RestRows(pull, first, pull.next_link(page))
    reader.heading = _heading([flatten(i) for i in first if isinstance(i, dict)])
    return reader
