"""Probe behaviour against real sockets on localhost, without the dev stack.

A closed port proves "unreachable"; a server that accepts but never answers proves the timeout is
honoured. Successful probing against the real services is covered by
tests/integration/test_ready_dev_stack.py.
"""

import asyncio
import socket
from collections.abc import AsyncIterator, Callable

import pytest

from app.core.config import Settings
from app.modules.system import build_readiness_service
from app.modules.system.domain.readiness import (
    CheckStatus,
    DependencyProbe,
    FailureReason,
    ProbeFailedError,
)
from app.modules.system.infra.probes import (
    DatabaseLocaleProbe,
    NatsProbe,
    PostgresProbe,
    ValkeyProbe,
    ascii_only_ctype,
)
from app.modules.system.service.readiness import ReadinessService


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


@pytest.fixture
async def silent_port() -> AsyncIterator[int]:
    """A server that accepts connections and never sends a byte."""
    held: list[asyncio.StreamWriter] = []

    async def accept(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        held.append(writer)

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    port: int = server.sockets[0].getsockname()[1]
    yield port
    for writer in held:
        writer.close()
    server.close()
    await server.wait_closed()


def probes_for(port: int) -> list[DependencyProbe]:
    return [
        PostgresProbe(f"postgresql://app:pw@127.0.0.1:{port}/supportx"),
        ValkeyProbe(f"valkey://:pw@127.0.0.1:{port}/0"),
        NatsProbe(f"nats://127.0.0.1:{port}"),
    ]


async def test_closed_port_is_unreachable() -> None:
    report = await ReadinessService(probes_for(closed_port()), timeout=1.0).check()
    for name in ("postgres", "valkey", "nats"):
        assert report.checks[name].status is CheckStatus.FAILED, name
        assert report.checks[name].reason is FailureReason.UNREACHABLE, name


async def test_silent_server_times_out(silent_port: int) -> None:
    report = await ReadinessService(probes_for(silent_port), timeout=0.3).check()
    for name in ("postgres", "valkey", "nats"):
        assert report.checks[name].status is CheckStatus.FAILED, name
        assert report.checks[name].reason in {FailureReason.TIMEOUT, FailureReason.UNREACHABLE}


async def test_probe_failure_carries_reason() -> None:
    with pytest.raises(ProbeFailedError) as raised:
        await ValkeyProbe(f"valkey://127.0.0.1:{closed_port()}/0").check(0.5)
    assert raised.value.reason is FailureReason.UNREACHABLE


def test_service_probes_only_configured_dependencies(
    settings_factory: Callable[..., Settings],
) -> None:
    service = build_readiness_service(
        settings_factory(nats_url="nats://127.0.0.1:4222", readiness_timeout_seconds=0.7)
    )
    assert [p.name for p in service._probes] == ["nats"]  # noqa: SLF001 - wiring under test
    assert service._not_configured == ("postgres", "valkey", "keycloak")  # noqa: SLF001
    assert service._timeout == 0.7  # noqa: SLF001


def test_keycloak_is_probed_where_this_process_reaches_it(
    settings_factory: Callable[..., Settings],
) -> None:
    """Inside a cluster the public issuer is not reachable from pods (WP-014)."""
    service = build_readiness_service(
        settings_factory(
            oidc_issuer="https://desk.example.com/auth/realms/supportx",
            oidc_internal_url="http://keycloak:8080/auth/realms/supportx",
        )
    )
    keycloak = next(p for p in service._informational if p.name == "keycloak")  # noqa: SLF001
    assert keycloak._url == (  # type: ignore[attr-defined]  # noqa: SLF001 - KeycloakProbe internals
        "http://keycloak:8080/auth/realms/supportx/.well-known/openid-configuration"
    )


class _AnswersProbe:
    """A critical dependency that answers (stands in for PostgreSQL in the next test)."""

    name = "postgres"

    async def check(self, timeout_s: float) -> None:
        del timeout_s


async def test_unreachable_keycloak_is_degraded_not_unready(
    settings_factory: Callable[..., Settings],
) -> None:
    """ADR-051: a Keycloak outage stops new sign-ins only; the pods stay in service."""
    service = build_readiness_service(
        settings_factory(oidc_issuer=f"http://127.0.0.1:{closed_port()}/auth/realms/supportx")
    )
    assert "keycloak" not in [p.name for p in service._probes]  # noqa: SLF001 - wiring under test
    keycloak = [p for p in service._informational if p.name == "keycloak"]  # noqa: SLF001
    assert len(keycloak) == 1

    report = await ReadinessService([_AnswersProbe()], informational=keycloak, timeout=1.0).check()

    assert report.ready is True
    assert report.failed == []
    assert report.degraded == ["keycloak"]
    assert report.checks["keycloak"].status is CheckStatus.FAILED
    assert report.checks["keycloak"].reason is FailureReason.UNREACHABLE
    assert report.checks["keycloak"].critical is False


def test_database_locale_flags_only_ascii_only_ctypes() -> None:
    """C and POSIX see no Arabic or Urdu letters; any UTF-8 ctype does (Arabic search)."""
    for ctype in ("C", "c", "POSIX", " posix "):
        assert ascii_only_ctype(ctype), ctype
    for ctype in ("C.UTF-8", "C.utf8", "en_US.utf8", "ar_SA.UTF-8"):
        assert not ascii_only_ctype(ctype), ctype


async def test_database_locale_reads_the_ctype_once_and_warns() -> None:
    probe = DatabaseLocaleProbe("postgresql://unused@127.0.0.1:1/none")
    probe._ctype = "C"  # noqa: SLF001 - read once; this stands for the first read
    with pytest.raises(ProbeFailedError) as raised:
        await probe.check(0.5)
    assert raised.value.reason is FailureReason.TEXT_LOCALE
    probe._ctype = "C.UTF-8"  # noqa: SLF001
    await probe.check(0.5)  # no connection is made: port 1 would refuse one


def test_database_locale_is_informational_when_postgres_is_configured(
    settings_factory: Callable[..., Settings],
) -> None:
    service = build_readiness_service(
        settings_factory(database_url="postgresql://app:pw@127.0.0.1:5432/supportx")
    )
    assert "database_locale" in [p.name for p in service._informational]  # noqa: SLF001
    assert "database_locale" not in [p.name for p in service._probes]  # noqa: SLF001
    bare = build_readiness_service(settings_factory())
    assert "database_locale" not in [p.name for p in bare._informational]  # noqa: SLF001
