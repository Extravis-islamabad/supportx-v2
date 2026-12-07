"""Keycloak's init container waits until PostgreSQL answers (tooling/wait_for_db.py).

A local socket stands in for the server: one that answers the SSLRequest with `N` (as
PostgreSQL without TLS does) counts; a closed port or a listener that never answers does not.
"""

import socket
import struct
import threading
from collections.abc import Iterator

import pytest

from tooling import wait_for_db


def _serve(reply: bytes | None) -> Iterator[int]:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = int(server.getsockname()[1])
        received: list[bytes] = []

        def accept() -> None:
            conn, _ = server.accept()
            with conn:
                received.append(conn.recv(8))
                if reply is not None:
                    conn.sendall(reply)
                else:
                    conn.recv(1)  # silent until the client gives up and closes

        thread = threading.Thread(target=accept, daemon=True)
        thread.start()
        yield port
        thread.join(timeout=5)
        if received:
            assert received[0] == struct.pack("!II", 8, 80877103)


@pytest.fixture
def answering() -> Iterator[int]:
    yield from _serve(b"N")


@pytest.fixture
def silent() -> Iterator[int]:
    yield from _serve(None)


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_a_server_answering_the_ssl_request_counts(answering: int) -> None:
    assert wait_for_db.answers("127.0.0.1", answering)


def test_a_closed_port_does_not() -> None:
    assert not wait_for_db.answers("127.0.0.1", _closed_port())


def test_an_open_port_that_never_answers_does_not(silent: int) -> None:
    assert not wait_for_db.answers("127.0.0.1", silent, timeout=0.5)


def test_wait_returns_once_the_server_answers() -> None:
    replies = iter([False, False, True])
    sleeps: list[float] = []
    now = [0.0]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    assert wait_for_db.wait(
        "pg", 5432, 60, probe=lambda _h, _p: next(replies), sleep=sleep, clock=lambda: now[0]
    )
    assert sleeps == [wait_for_db.POLL_SECONDS] * 2


def test_wait_gives_up_after_its_timeout() -> None:
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    assert not wait_for_db.wait(
        "pg", 5432, 10, probe=lambda _h, _p: False, sleep=sleep, clock=lambda: now[0]
    )
    assert now[0] == 10
