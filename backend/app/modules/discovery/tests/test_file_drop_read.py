"""A file drop's fetch and read (WP-065 I2; lane B's conditions 5 and 6). No real network.

The guarded client runs for real against httpcore's mock backend; the resolver is a fake that
answers a public address.
"""

import gzip
import io
import ipaddress
import uuid

import httpcore
import pytest
from openpyxl import Workbook

from app.modules.discovery.infra import file_drop as fd
from app.shared.egress import Allowance
from app.shared.egress.addresses import IPAddress
from app.shared.files.infra.scanner import EICAR, FakeScanner
from app.shared.imports import domain as core

URL = "https://epm.example.com/export/assets.csv"


async def _public(host: str, port: int) -> list[IPAddress]:
    del host, port
    return [ipaddress.ip_address("93.184.216.34")]


def _http(body: bytes, *headers: str, status: int = 200) -> list[bytes]:
    extra = "".join(f"{h}\r\n" for h in headers)
    head = f"HTTP/1.1 {status} X\r\n{extra}Content-Length: {len(body)}\r\n\r\n"
    return [head.encode(), body]


class _Seen(httpcore.AsyncMockBackend):
    """Keeps what the client wrote, to check the request's headers."""

    def __init__(self, buffer: list[bytes]) -> None:
        super().__init__(buffer)
        self.sent = b""

    async def connect_tcp(self, *args: object, **kwargs: object) -> httpcore.AsyncNetworkStream:
        del args, kwargs
        seen = self

        class _Stream(httpcore.AsyncMockStream):
            async def write(self, buffer: bytes, timeout: float | None = None) -> None:  # noqa: ASYNC109 - httpcore's own signature
                del timeout
                seen.sent += buffer

        return _Stream(list(self._buffer))


async def _fetch(backend: httpcore.AsyncNetworkBackend, **kwargs: object) -> bytes:
    options: dict[str, object] = {
        "credential": None,
        "allowance": Allowance(),
        "tenant_id": uuid.uuid4(),
        "max_bytes": 5 << 20,
    }
    options.update(kwargs)
    return await fd.fetch(URL, resolver=_public, backend=backend, **options)  # type: ignore[arg-type]  # test shorthand


async def test_a_file_comes_back_and_the_request_asks_for_no_coding_with_the_token_apart() -> None:
    backend = _Seen(_http(b"serial,name\nS1,Laptop\n"))
    body = await _fetch(backend, credential=fd.Credential("api_token", "tok-123"))
    assert body == b"serial,name\nS1,Laptop\n"
    sent = backend.sent.lower()
    assert b"accept-encoding: identity" in sent
    assert b"authorization: bearer tok-123" in sent


async def test_a_gzip_bomb_is_refused_without_being_inflated() -> None:
    bomb = gzip.compress(b"0" * (50 << 20))  # 50 MiB of zeros in about 50 KB
    backend = httpcore.AsyncMockBackend(_http(bomb, "Content-Encoding: gzip"))
    with pytest.raises(fd.FileDropRefused) as refused:
        await _fetch(backend)
    assert refused.value.code == fd.ENCODED


@pytest.mark.parametrize(
    ("status", "code"),
    [(404, "import_file_drop_http_status"), (302, "import_file_drop_redirect")],
)
async def test_a_failed_fetch_is_a_label_never_the_body(status: int, code: str) -> None:
    secret = b"<html>internal stack trace: token=abc</html>"
    backend = httpcore.AsyncMockBackend(_http(secret, status=status))
    with pytest.raises(fd.FileDropRefused) as refused:
        await _fetch(backend)
    assert refused.value.code == code
    assert "token" not in str(refused.value)


async def test_a_file_over_the_importers_limit_is_refused() -> None:
    backend = httpcore.AsyncMockBackend(_http(b"x" * 2001))
    with pytest.raises(fd.FileDropRefused) as refused:
        await _fetch(backend, max_bytes=2000)
    assert refused.value.code == "import_file_drop_too_large"


async def test_a_private_address_is_blocked_unless_the_installation_opened_it() -> None:
    async def private(host: str, port: int) -> list[IPAddress]:
        del host, port
        return [ipaddress.ip_address("10.1.2.3")]

    request = {"credential": None, "tenant_id": uuid.uuid4(), "max_bytes": 1000}
    with pytest.raises(fd.FileDropRefused) as refused:
        await fd.fetch(
            URL,
            allowance=Allowance(),
            resolver=private,
            backend=httpcore.AsyncMockBackend(_http(b"a\n")),
            **request,  # type: ignore[arg-type]
        )
    assert refused.value.code == "import_file_drop_blocked"
    opened = Allowance.from_config(["10.1.2.0/24"])
    body = await fd.fetch(
        URL,
        allowance=opened,
        resolver=private,
        backend=httpcore.AsyncMockBackend(_http(b"a\n")),
        **request,  # type: ignore[arg-type]
    )
    assert body == b"a\n"


def test_only_an_api_token_is_sent() -> None:
    with pytest.raises(fd.FileDropRefused) as refused:
        fd._auth(fd.Credential("password", "p"))  # noqa: SLF001
    assert refused.value.code == fd.CREDENTIAL_TYPE


async def test_the_scan_comes_first_and_fails_closed() -> None:
    await fd.scan(b"serial\nS1\n", FakeScanner(), required=True)
    with pytest.raises(fd.FileDropRefused) as infected:
        await fd.scan(EICAR, FakeScanner(), required=False)
    assert infected.value.code == fd.INFECTED
    with pytest.raises(fd.FileDropRefused) as down:
        await fd.scan(b"serial\n", FakeScanner(down=True), required=False)
    assert down.value.code == fd.SCANNER_UNAVAILABLE
    none = FakeScanner(available=False)
    await fd.scan(b"serial\n", none, required=False)  # as an attachment: no scanner installed
    with pytest.raises(fd.FileDropRefused):
        await fd.scan(b"serial\n", none, required=True)


async def _all(rows: fd.DropRows) -> list[core.SourceRow]:
    return [row async for row in rows.rows()]


async def test_windows_1256_arabic_is_read_and_rows_above_the_header_skipped() -> None:
    text = "Exported 2026-12-24\nالرقم,الاسم\nS1,حاسوب محمول\n\nS2,طابعة\n"  # noqa: RUF001 - Arabic test data
    rows = fd.read(
        text.encode("windows-1256"), file_format="csv", header_row=2, encoding="windows-1256"
    )
    assert list(rows.header()) == ["الرقم", "الاسم"]
    assert [(r.number, list(r.cells)) for r in await _all(rows)] == [
        (3, ["S1", "حاسوب محمول"]),
        (5, ["S2", "طابعة"]),
    ]
    assert rows.replayable


def test_an_invalid_byte_fails_never_a_replacement_character() -> None:
    with pytest.raises(fd.FileDropRefused) as refused:
        fd.read(b"serial,name\nS1,\xff\xfe\n", file_format="csv", header_row=1, encoding="utf-8")
    assert refused.value.code == fd.ENCODING


def test_the_kind_is_sniffed_never_trusted() -> None:
    with pytest.raises(fd.FileDropRefused) as refused:
        fd.read(b"serial\nS1\n", file_format="xlsx", header_row=1, encoding="utf-8")
    assert refused.value.code == fd.FORMAT_MISMATCH
    with pytest.raises(fd.FileDropRefused):
        fd.read(b"PK\x03\x04junk", file_format="csv", header_row=1, encoding="utf-8")


async def test_an_excel_drop_reads_its_first_sheet() -> None:
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    sheet.append(["serial", "name"])
    sheet.append(["S1", "Laptop"])
    buffer = io.BytesIO()
    book.save(buffer)
    rows = fd.read(buffer.getvalue(), file_format="xlsx", header_row=1, encoding="utf-8")
    assert list(rows.header()) == ["serial", "name"]
    assert [list(r.cells) for r in await _all(rows)] == [["S1", "Laptop"]]


def test_a_header_row_past_the_end_is_empty() -> None:
    with pytest.raises(fd.FileDropRefused) as refused:
        fd.read(b"serial\n", file_format="csv", header_row=5, encoding="utf-8")
    assert refused.value.code == fd.EMPTY
