"""A REST pull's read, on the documented Graph device-list shape (WP-065 I3; lane B's I3 review).

Contract tests: the guarded client runs for real against httpcore's mock backend, which answers
each connection with the next queued response, from our own fixtures written to the documented
shape (D-243: not a recording; tests/fixtures/rest_pull/README.md). The resolver is a fake that
answers a public address. Time and sleep are fakes, so no test waits.
"""

import ipaddress
import json
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpcore
import pytest

from app.modules.discovery.infra import rest_pull as rp
from app.shared.egress import Allowance
from app.shared.egress.addresses import IPAddress

FIXTURES = Path(__file__).parent / "fixtures" / "rest_pull"
URL = "https://graph.example.test/v1.0/deviceManagement/managedDevices?$top=2"
TOKEN_URL = "https://login.example.test/tenant-for-tests/oauth2/v2.0/token"
SECRET = "fake-client-secret-for-tests"
API_KEY = "fake-api-key-for-tests"
OAUTH: dict[str, object] = {
    "url": URL,
    "auth": "oauth_client_credentials",
    "token_url": TOKEN_URL,
    "client_id": "client-for-tests",
    "scope": "https://graph.example.test/.default",
    "items_path": ["value"],
    "paging": "next_link",
    "next_link_path": ["@odata.nextLink"],
}
KEYED: dict[str, object] = {
    k: v for k, v in OAUTH.items() if k not in {"token_url", "client_id", "scope"}
}
KEYED.update({"auth": "api_key", "api_key_header": "authorization_bearer"})
NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _http(body: bytes, *headers: str, status: int = 200) -> list[bytes]:
    extra = "".join(f"{h}\r\n" for h in headers)
    head = f"HTTP/1.1 {status} X\r\nContent-Type: application/json\r\n{extra}"
    return [f"{head}Content-Length: {len(body)}\r\n\r\n".encode(), body]


async def _public(host: str, port: int) -> list[IPAddress]:
    del host, port
    return [ipaddress.ip_address("93.184.216.34")]


class _Queue(httpcore.AsyncMockBackend):
    """Each connection answers with the next response; what each request wrote is kept."""

    def __init__(self, *responses: list[bytes]) -> None:
        super().__init__([])
        self.responses = list(responses)
        self.requests: list[bytes] = []

    async def connect_tcp(self, *args: object, **kwargs: object) -> httpcore.AsyncNetworkStream:
        del args, kwargs
        if not self.responses:
            msg = "no response queued"
            raise AssertionError(msg)
        index = len(self.requests)
        self.requests.append(b"")
        queue = self

        class _Stream(httpcore.AsyncMockStream):
            async def write(self, buffer: bytes, timeout: float | None = None) -> None:  # noqa: ASYNC109 - httpcore's own signature
                del timeout
                queue.requests[index] += buffer

        return _Stream(self.responses.pop(0))


class _Clock:
    def __init__(self) -> None:
        self.at = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.at

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.at += seconds


def _pull(
    backend: httpcore.AsyncNetworkBackend,
    settings: Mapping[str, object],
    *,
    clock: _Clock | None = None,
    stopped: Sequence[bool] = (),
    secret: rp.Credential | None = None,
) -> rp.Pull:
    answers = list(stopped)

    async def is_stopped() -> bool:
        return answers.pop(0) if answers else False

    clock = clock or _Clock()
    oauth = settings["auth"] == "oauth_client_credentials"
    return rp.Pull(
        settings=settings,
        credential=secret
        or rp.Credential("client_secret" if oauth else "api_token", SECRET if oauth else API_KEY),
        allowance=Allowance(),
        tenant_id=uuid.uuid4(),
        stopped=is_stopped,
        egress={"resolver": _public, "backend": backend},
        clock=clock,
        now=lambda: NOW,
        sleep=clock.sleep,
    )


async def _all(pull: rp.Pull) -> tuple[list[str], list[list[str]]]:
    reader = await rp.start(pull)
    return list(reader.header()), [list(row.cells) async for row in reader.rows()]


def _column(header: list[str], rows: list[list[str]], name: str) -> list[str]:
    return [row[header.index(name)] for row in rows]


# --- the contract ---------------------------------------------------------------------------


async def test_oauth_pull_reads_every_page_of_the_documented_shape() -> None:
    backend = _Queue(
        _http(_fixture("graph_token.json")),
        _http(_fixture("graph_devices_page1.json")),
        _http(_fixture("graph_devices_page2.json")),
    )
    header, rows = await _all(_pull(backend, OAUTH))
    assert _column(header, rows, "serialNumber") == ["FAKE-SN-0001", "FAKE-SN-0002", "FAKE-SN-0003"]
    assert _column(header, rows, "ethernetMacAddress") == ["", "00005E005302", ""]  # null → empty
    assert _column(header, rows, "isEncrypted") == ["true", "false", "true"]
    for name in ("deviceName", "manufacturer", "model", "operatingSystem", "userPrincipalName"):
        assert name in header
    token_request, first, second = backend.requests
    # The client secret goes in the token request's body only, never an address or header.
    assert token_request.startswith(b"POST /tenant-for-tests/oauth2/v2.0/token ")
    assert b"client_secret=" + SECRET.encode() in token_request
    assert b"grant_type=client_credentials" in token_request
    assert SECRET.encode() not in first + second
    assert first.startswith(b"GET /v1.0/deviceManagement/managedDevices?$top=2 ")
    assert b"authorization: bearer fake-token-for-tests" in first.lower()
    assert b"$skiptoken=fake-skiptoken-for-tests" in second.split(b"\r\n")[0]
    assert b"accept-encoding: identity" in first.lower()


async def test_an_api_key_goes_in_its_header_and_one_page_needs_no_paging() -> None:
    backend = _Queue(_http(_fixture("graph_devices_page2.json")))
    header, rows = await _all(_pull(backend, {**KEYED, "api_key_header": "x_api_key"}))
    assert _column(header, rows, "serialNumber") == ["FAKE-SN-0003"]
    assert b"x-api-key: " + API_KEY.encode() in backend.requests[0].lower()
    backend = _Queue(_http(_fixture("graph_devices_page1.json")))
    _, rows = await _all(_pull(backend, {**KEYED, "paging": "none"}))
    assert len(rows) == 2  # the next link is not followed


async def test_the_pull_is_not_replayable() -> None:
    backend = _Queue(_http(_fixture("graph_devices_page2.json")))
    reader = await rp.start(_pull(backend, KEYED))
    assert reader.replayable is False


# --- 401 (condition 2) ----------------------------------------------------------------------


async def test_an_api_key_401_fails_at_once() -> None:
    backend = _Queue(_http(_fixture("graph_error_401.json"), status=401))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == rp.UNAUTHORIZED
    assert len(backend.requests) == 1


async def test_an_oauth_401_asks_for_one_new_token_then_goes_on() -> None:
    backend = _Queue(
        _http(_fixture("graph_token.json")),
        _http(_fixture("graph_error_401.json"), status=401),
        _http(_fixture("graph_token.json")),
        _http(_fixture("graph_devices_page2.json")),
    )
    _, rows = await _all(_pull(backend, OAUTH))
    assert len(rows) == 1
    assert sum(r.startswith(b"POST ") for r in backend.requests) == 2


async def test_an_oauth_401_after_the_refresh_fails_with_at_most_two_token_requests() -> None:
    backend = _Queue(
        _http(_fixture("graph_token.json")),
        _http(_fixture("graph_error_401.json"), status=401),
        _http(_fixture("graph_token.json")),
        _http(_fixture("graph_error_401.json"), status=401),
    )
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, OAUTH))
    assert refused.value.code == rp.UNAUTHORIZED
    assert sum(r.startswith(b"POST ") for r in backend.requests) == rp.MAX_TOKENS


@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        (b'{"error":"invalid_client"}', 401, rp.TOKEN_REFUSED),
        (b'{"error":"invalid_request"}', 400, rp.TOKEN_REFUSED),
        (b"<html>not json</html>", 200, rp.TOKEN_INVALID),
        (b'{"token_type":"Bearer"}', 200, rp.TOKEN_INVALID),
        (b'{"access_token":""}', 200, rp.TOKEN_INVALID),
        (b'{"access_token":"a\\r\\nX-Injected: 1"}', 200, rp.TOKEN_INVALID),
        (b'{"access_token":"x","token_type":"mac"}', 200, rp.TOKEN_INVALID),
        (b'["fake-token-for-tests"]', 200, rp.TOKEN_INVALID),
    ],
)
async def test_a_bad_token_answer_is_a_label_never_its_body(
    answer: bytes, status: int, code: str
) -> None:
    backend = _Queue(_http(answer, status=status))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, OAUTH))
    assert refused.value.code == code
    assert str(refused.value) == code


async def test_a_credential_of_the_wrong_type_or_none_is_refused_before_any_call() -> None:
    backend = _Queue()
    with pytest.raises(rp.RestRefused) as refused:
        _pull(backend, OAUTH, secret=rp.Credential("api_token", "x"))
    assert refused.value.code == rp.CREDENTIAL_TYPE
    with pytest.raises(rp.RestRefused) as refused:
        rp.Pull(
            settings=KEYED,
            credential=None,
            allowance=Allowance(),
            tenant_id=uuid.uuid4(),
            stopped=_false,
        )
    assert refused.value.code == rp.CREDENTIAL_MISSING
    assert backend.requests == []


async def _false() -> bool:
    return False


# --- 429 / 503 and the deadline (condition 4) -------------------------------------------------


def test_retry_after_reads_seconds_or_a_date_and_never_waits_over_30_seconds() -> None:
    def wait(value: str | None) -> float:
        headers = [] if value is None else [("Retry-After", value)]
        return rp.retry_after(headers, NOW)

    assert wait("5") == 5.0
    assert wait("0") == 0.0
    assert wait("3600") == rp.RETRY_AFTER_MAX
    date = (NOW + timedelta(seconds=12)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert wait(date) == 12.0
    past = (NOW - timedelta(seconds=12)).strftime("%a, %d %b %Y %H:%M:%S GMT")
    for value in (None, "", "-5", "soon", "5.5", "٥", past):  # noqa: RUF001 - an Arabic-Indic five
        assert wait(value) == rp.RETRY_AFTER_DEFAULT, value


async def test_a_429_waits_its_retry_after_then_goes_on() -> None:
    clock = _Clock()
    backend = _Queue(
        _http(_fixture("graph_error_429.json"), "Retry-After: 3", status=429),
        _http(b"", "Retry-After: garbage", status=503),
        _http(_fixture("graph_devices_page2.json")),
    )
    _, rows = await _all(_pull(backend, KEYED, clock=clock))
    assert len(rows) == 1
    assert sum(clock.slept) == 3.0 + rp.RETRY_AFTER_DEFAULT


async def test_more_than_three_waits_for_a_page_fail_the_run() -> None:
    busy = _http(_fixture("graph_error_429.json"), "Retry-After: 1", status=429)
    backend = _Queue(*[list(busy) for _ in range(rp.RETRIES_PER_PAGE + 1)])
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == rp.RATE_LIMITED


async def test_the_run_deadline_ends_a_wait_that_would_outlast_it() -> None:
    clock = _Clock()
    clock.at = 0.0
    pull = _pull(_Queue(), KEYED, clock=clock)
    clock.at = rp.RUN_SECONDS - 10  # 10 s left: a 30 s wait would outlast the run
    pull.egress = {
        "resolver": _public,
        "backend": _Queue(_http(b"{}", "Retry-After: 30", status=429)),
    }
    with pytest.raises(rp.RestRefused) as refused:
        await pull.page(URL)
    assert refused.value.code == rp.DEADLINE
    clock.at = rp.RUN_SECONDS + 1
    with pytest.raises(rp.RestRefused) as refused:
        await pull.page(URL)
    assert refused.value.code == rp.DEADLINE


async def test_a_wait_stops_when_the_run_is_cancelled_or_paused() -> None:
    clock = _Clock()
    backend = _Queue(
        _http(_fixture("graph_devices_page1.json")),
        _http(_fixture("graph_error_429.json"), "Retry-After: 20", status=429),
    )
    # First check: before page 2 (not stopped); then during the wait: stopped.
    pull = _pull(backend, KEYED, clock=clock, stopped=[False, False, True])
    _, rows = await _all(pull)
    assert len(rows) == 2  # page 1 only; the core then finishes the run as cancelled
    assert sum(clock.slept) < 20


async def test_a_run_stopped_between_pages_reads_no_further() -> None:
    backend = _Queue(_http(_fixture("graph_devices_page1.json")))
    _, rows = await _all(_pull(backend, KEYED, stopped=[True]))
    assert len(rows) == 2
    assert len(backend.requests) == 1


# --- next links (condition 1) ---------------------------------------------------------------


def _page(next_link: object, *records: object) -> bytes:
    body: dict[str, object] = {"value": list(records) or [{"serialNumber": "FAKE-SN-9"}]}
    if next_link is not None:
        body["@odata.nextLink"] = next_link
    return json.dumps(body).encode()


@pytest.mark.parametrize(
    ("link", "code"),
    [
        ("https://attacker.example.net/v1.0/devices?$skiptoken=x", rp.NEXT_LINK_ORIGIN),
        ("https://graph.example.test:8443/v1.0/devices", rp.NEXT_LINK_ORIGIN),
        ("http://graph.example.test/v1.0/devices", rp.NEXT_LINK_INVALID),
        ("https://u:p@graph.example.test/v1.0/devices", rp.NEXT_LINK_INVALID),
        ("https://graph.example.test/v1.0/devices?a=1\r\nX: y", rp.NEXT_LINK_INVALID),
        (42, rp.NEXT_LINK_INVALID),
        (URL, rp.NEXT_LINK_LOOP),  # back to the first page
    ],
)
async def test_a_bad_next_link_fails_the_run_before_any_call_to_it(link: object, code: str) -> None:
    backend = _Queue(_http(_page(link)))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == code
    assert len(backend.requests) == 1  # the token never went anywhere else


async def test_a_next_link_seen_before_is_a_loop() -> None:
    again = "https://graph.example.test/v1.0/deviceManagement/managedDevices?$skiptoken=a"
    backend = _Queue(_http(_page(again)), _http(_page(again)))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == rp.NEXT_LINK_LOOP
    assert len(backend.requests) == 2


# --- the body (conditions 5 and 6) ----------------------------------------------------------


async def test_deep_json_is_refused_without_recursing() -> None:
    """Lane B's I3 condition 5: CPython's json recurses; ~1 MiB of '[' must be a label."""
    bomb = b'{"value":' + b"[" * ((1 << 20) - 16)
    backend = _Queue(_http(bomb))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code in {rp.TOO_DEEP, rp.NOT_JSON}
    nested: object = "x"
    for _ in range(rp.MAX_DEPTH):
        nested = {"a": nested}
    with pytest.raises(rp.RestRefused) as refused:
        rp.parse_page(json.dumps({"value": [nested]}).encode())
    assert refused.value.code == rp.TOO_DEEP
    assert rp.parse_page(json.dumps({"value": []}).encode()) == {"value": []}


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (b"<html>maintenance</html>", rp.NOT_JSON),
        (b"[1, 2]", rp.NOT_JSON),  # a page is an object
        (b'{"value": ', rp.NOT_JSON),
        (b'{"value": "not a list"}', rp.ITEMS_MISSING),
        (b'{"items": []}', rp.ITEMS_MISSING),
        (b"\xff\xfe{", rp.NOT_JSON),
    ],
)
async def test_a_bad_page_is_a_label_never_its_body(body: bytes, code: str) -> None:
    backend = _Queue(_http(body))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == code
    assert str(refused.value) == code


async def test_a_coded_body_is_refused() -> None:
    backend = _Queue(_http(_fixture("graph_devices_page2.json"), "Content-Encoding: gzip"))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == rp.ENCODED


async def test_the_run_byte_budget_counts_across_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    page1 = _fixture("graph_devices_page1.json")
    monkeypatch.setattr(rp, "RUN_BYTES", len(page1) + 100)  # page 2 doesn't fit what is left
    backend = _Queue(_http(page1), _http(_fixture("graph_devices_page2.json")))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == rp.TOO_LARGE


async def test_too_many_pages_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rp, "MAX_PAGES", 1)
    backend = _Queue(_http(_fixture("graph_devices_page1.json")))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == rp.TOO_MANY_PAGES


async def test_a_failed_call_is_a_label_never_the_body() -> None:
    backend = _Queue(_http(b'{"error":"secret detail"}', status=500))
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(backend, KEYED))
    assert refused.value.code == "import_rest_http_status"
    assert "secret" not in str(refused.value)


# --- records as columns ---------------------------------------------------------------------


def test_flatten_joins_nested_objects_and_drops_bad_names() -> None:
    record = {
        "serialNumber": "FAKE-SN-1",
        "hardwareInformation": {"serialNumber": "FAKE-SN-1", "tpm": {"version": "2.0"}},
        "tags": ["a", "b"],
        "count": 3,
        "ok": True,
        "none": None,
        "bad\nname": "x",
        "x" * (rp.COLUMN_NAME_MAX + 1): "y",
    }
    assert rp.flatten(record) == {
        "serialNumber": "FAKE-SN-1",
        "hardwareInformation.serialNumber": "FAKE-SN-1",
        "hardwareInformation.tpm.version": "2.0",
        "tags": '["a","b"]',
        "count": "3",
        "ok": "true",
        "none": "",
    }


async def test_a_record_that_is_not_an_object_is_an_empty_row_not_dropped() -> None:
    backend = _Queue(_http(_page(None, {"serialNumber": "FAKE-SN-1"}, "oops", 7)))
    header, rows = await _all(_pull(backend, KEYED))
    assert header == ["serialNumber"]
    assert rows == [["FAKE-SN-1"], [""], [""]]


async def test_the_first_pages_keys_are_the_columns_and_too_many_fail() -> None:
    later = "https://graph.example.test/v1.0/deviceManagement/managedDevices?$skiptoken=b"
    first = _page(later, {"serialNumber": "S1"}, {"serialNumber": "S2", "model": "M"})
    second = _page(None, {"serialNumber": "S3", "late": "not a column"})
    header, rows = await _all(_pull(_Queue(_http(first), _http(second)), KEYED))
    assert header == ["serialNumber", "model"]
    assert rows == [["S1", ""], ["S2", "M"], ["S3", ""]]
    wide = {f"field{i}": "x" for i in range(rp.MAX_COLUMNS + 1)}
    with pytest.raises(rp.RestRefused) as refused:
        await _all(_pull(_Queue(_http(_page(None, wide))), KEYED))
    assert refused.value.code == rp.TOO_MANY_COLUMNS
