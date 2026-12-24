"""A file drop's read: fetch through the guarded client, scan, decode, rows (WP-065 I2; ADR-059).

Everything about the file is untrusted (D-092, lane B's I2 conditions 5 and 6):
- it is fetched only through app/shared/egress (pinned IP, SSRF rules, no redirects), asking for
  no content coding and refusing one anyway, so the size cap counts exactly the bytes a parser
  sees (a gzip bomb is never inflated);
- its size is capped by the importer's own file limit, refused mid-stream;
- its kind is sniffed (an xlsx is a zip), never taken from Content-Type, and must be the kind
  the source says;
- it is scanned before anything parses it, failing closed when the scanner is installed but
  unreachable;
- its text is decoded strictly in the source's encoding: an invalid byte fails the run, never a
  replacement character;
- it is parsed only by the shared sheet reader (app/shared/sheets), with the zip-bomb check.

A failure is a labelled code only: never the response's body, headers or the address, which
users see in the run and which CI logs show (the repository is public).

The bytes live in memory for the run and are never stored (condition 7).
"""

import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass

from app.shared import sheets
from app.shared.connectors.ports import SecretType
from app.shared.egress import Allowance, EgressError, OutboundRequest, send
from app.shared.files.infra.scanner import Scanner, ScannerUnavailableError
from app.shared.imports import domain as core

MODULE = "discovery"
TOTAL_SECONDS = 60.0  # a file drop's whole download; connect and read timeouts are egress's own

ENCODED = "import_file_drop_encoded"
FORMAT_MISMATCH = "import_file_drop_format_mismatch"
ENCODING = "import_file_drop_encoding"
INFECTED = "import_file_drop_infected"
SCANNER_UNAVAILABLE = "import_file_drop_scanner_unavailable"
CREDENTIAL_TYPE = "import_file_drop_credential_type"
CREDENTIAL_UNREADABLE = "import_file_drop_credential_unreadable"
EMPTY = "import_file_drop_empty"
# Egress's stable codes, each with its own label (never the status line or body).
FETCH = {
    code: f"import_file_drop_{code}"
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
FETCH_FAILED = "import_file_drop_fetch_failed"  # an egress code this list does not know yet

_IDENTITY = {"", "identity"}


class FileDropRefused(core.ReaderRefused):
    """The drop can't be read: the run fails with this code, nothing applied."""


@dataclass(frozen=True)
class Credential:
    """The source's credential for the request: its type and value (never logged)."""

    secret_type: str
    value: str


def _auth(credential: Credential | None) -> dict[str, str]:
    if credential is None:
        return {}
    if credential.secret_type != SecretType.API_TOKEN:
        raise FileDropRefused(CREDENTIAL_TYPE)  # a password needs a user name; OAuth is I3's
    return {"Authorization": f"Bearer {credential.value}"}


async def fetch(
    url: str,
    *,
    credential: Credential | None,
    allowance: Allowance,
    tenant_id: uuid.UUID,
    max_bytes: int,
    **egress: object,
) -> bytes:
    """The file's bytes, or FileDropRefused with a labelled code."""
    request = OutboundRequest(
        "GET",
        url,
        headers={"Accept-Encoding": "identity", "Accept": "*/*"},
        secret_headers=_auth(credential),
    )
    try:
        response = await send(
            request,
            allowance=allowance,
            module=MODULE,
            tenant_id=tenant_id,
            max_bytes=max_bytes,
            total_seconds=TOTAL_SECONDS,
            **egress,  # type: ignore[arg-type]  # tests: a resolver and a mock backend
        )
    except EgressError as error:
        raise FileDropRefused(FETCH.get(error.code, FETCH_FAILED)) from None
    coding = {v.strip().lower() for k, v in response.headers if k.lower() == "content-encoding"}
    if coding - _IDENTITY:
        raise FileDropRefused(ENCODED)
    if not response.body:
        raise FileDropRefused(EMPTY)
    return response.body


async def _once(content: bytes) -> AsyncIterator[bytes]:
    yield content


async def scan(content: bytes, scanner: Scanner, *, required: bool) -> None:
    """Scan before parsing; fail closed when a scanner is installed but gives no verdict.

    With no scanner installed at all, a drop is read when the installation does not require
    scanning, exactly as an attachment is (files' own rule, shown to admins).
    """
    if not scanner.available:
        if required:
            raise FileDropRefused(SCANNER_UNAVAILABLE)
        return
    try:
        verdict = await scanner.scan(_once(content))
    except ScannerUnavailableError:
        raise FileDropRefused(SCANNER_UNAVAILABLE) from None
    if verdict.infected:
        raise FileDropRefused(INFECTED)


def sniffed(content: bytes) -> str:
    """The file's kind by its bytes: an xlsx is a zip; anything else is read as text."""
    return "xlsx" if content.startswith(sheets.XLSX_MAGIC) else "csv"


def as_utf8(content: bytes, encoding: str) -> bytes:
    """A CSV's text in UTF-8, decoded strictly from the source's encoding."""
    try:
        text = content.decode(encoding, errors="strict")
    except (UnicodeDecodeError, LookupError):
        raise FileDropRefused(ENCODING) from None
    return text.removeprefix("﻿").encode("utf-8")


@dataclass(frozen=True)
class DropRows:
    """The drop's rows, read once into memory: the header row and the data after it."""

    heading: Sequence[str]
    data: Sequence[core.SourceRow]

    @property
    def replayable(self) -> bool:
        """The same bytes give the same rows: a run that dies resumes after its last batch."""
        return True

    def header(self) -> Sequence[str]:
        """The header row's cells."""
        return self.heading

    async def rows(self) -> AsyncIterator[core.SourceRow]:
        """The data rows, numbered as in the file."""
        for row in self.data:
            yield row


def read(content: bytes, *, file_format: str, header_row: int, encoding: str) -> DropRows:
    """Parse the drop with the shared sheet reader: rows above the header row are skipped."""
    if sniffed(content) != file_format:
        raise FileDropRefused(FORMAT_MISMATCH)
    body = content if file_format == "xlsx" else as_utf8(content, encoding)
    limits = sheets.SheetLimits(max_rows=core.MAX_ROWS + header_row, max_file_bytes=len(body))
    try:
        rows = list(sheets.raw_rows(file_format, body, limits))
    except sheets.SheetRefused as refused:
        code = f"import_{refused.code}"  # the import core's own labels (import_file_*)
        raise FileDropRefused(code) from None
    if len(rows) < header_row:
        raise FileDropRefused(EMPTY)
    data = [
        core.SourceRow(number, cells)
        for number, cells in enumerate(rows[header_row:], start=header_row + 1)
        if any(cell.strip() for cell in cells)
    ]
    return DropRows(rows[header_row - 1], data)
