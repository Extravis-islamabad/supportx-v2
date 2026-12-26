"""D-250: an outbound TLS connection trusts the installation's CAs beside the system's.

A real handshake against a local server whose certificate a private CA signed: refused with the
system's CAs alone, accepted once that CA is trusted; the host name is still checked and nothing
ever turns verification off. The cache follows `forget` and its time limit.
"""

import asyncio
import ssl
import uuid
from pathlib import Path

import pytest

from app.shared.egress import trust
from tests.tls_certs import Certs, make_certs


async def _handshake(certs: Certs, client: ssl.SSLContext, server_name: str) -> None:
    """Connect to a local TLS server presenting `certs`' server certificate."""
    served = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    served.load_cert_chain(certs.cert, certs.key)

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        del reader
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0, ssl=served)
    port = server.sockets[0].getsockname()[1]
    try:
        _, writer = await asyncio.open_connection(
            "127.0.0.1", port, ssl=client, server_hostname=server_name
        )
        writer.close()
    finally:
        server.close()
        await server.wait_closed()


async def test_a_private_ca_is_refused_until_it_is_trusted(tmp_path: Path) -> None:
    certs = make_certs(tmp_path, ["localhost"])
    with pytest.raises(ssl.SSLCertVerificationError):
        await _handshake(certs, trust.context(None), "localhost")  # the system's CAs alone
    await _handshake(certs, trust.context(certs.ca.read_text()), "localhost")  # now trusted


async def test_trust_never_turns_off_the_host_name_check(tmp_path: Path) -> None:
    certs = make_certs(tmp_path, ["localhost"])
    context = trust.context(certs.ca.read_text())
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2
    with pytest.raises(ssl.SSLCertVerificationError):
        await _handshake(certs, context, "elsewhere.example")  # a trusted CA, the wrong host


async def test_the_bundle_is_cached_forgotten_and_refreshed_after_its_time() -> None:
    calls: list[uuid.UUID | None] = []
    answers = iter(["A", "B", "C", "D"])

    async def loader(tenant: uuid.UUID | None) -> str | None:
        calls.append(tenant)
        return next(answers)

    tenant = uuid.uuid4()
    trust.set_loader(loader)
    try:
        clock = [0.0]
        assert await trust.bundle(tenant, clock=lambda: clock[0]) == "A"
        assert await trust.bundle(tenant, clock=lambda: clock[0]) == "A"  # cached
        trust.forget()
        assert await trust.bundle(tenant, clock=lambda: clock[0]) == "B"  # the list changed
        clock[0] = trust.TTL_SECONDS + 1
        assert await trust.bundle(tenant, clock=lambda: clock[0]) == "C"  # another process's change
        assert len(calls) == 3
        trust.forget()
        assert await trust.bundle(None, clock=lambda: clock[0]) is not None  # the installation's
    finally:
        trust.set_loader(None)


async def test_an_unreadable_list_keeps_the_last_bundle_and_warns_once() -> None:
    """Lane A's #1103 review: a database outage never fails every connection and mail send."""
    failing = [False]
    warnings: list[str] = []

    async def loader(tenant: uuid.UUID | None) -> str | None:
        del tenant
        if failing[0]:
            raise ConnectionError
        return "GOOD"

    trust.set_loader(loader)
    original = trust.log
    trust.log = type(  # a recorder in place of structlog: the warning is counted, not printed
        "Recorder",
        (),
        {
            "warning": staticmethod(lambda event, **_: warnings.append(event)),
            "info": staticmethod(lambda event, **_: warnings.append(event)),
        },
    )()
    try:
        clock = [0.0]
        tenant = uuid.uuid4()
        assert await trust.bundle(tenant, clock=lambda: clock[0]) == "GOOD"
        failing[0] = True
        for step in range(1, 4):  # three refreshes while the database is down
            clock[0] = step * (trust.TTL_SECONDS + 1)
            assert await trust.bundle(tenant, clock=lambda: clock[0]) == "GOOD"  # the last good
        assert await trust.bundle(uuid.uuid4(), clock=lambda: clock[0]) is None  # never loaded
        assert warnings == ["trusted_certificates_unreadable"]  # once, not per call
        failing[0] = False
        clock[0] += trust.TTL_SECONDS + 1
        assert await trust.bundle(tenant, clock=lambda: clock[0]) == "GOOD"
        assert warnings[-1] == "trusted_certificates_readable_again"
    finally:
        trust.log = original
        trust.set_loader(None)
