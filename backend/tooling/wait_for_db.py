"""`python -m tooling.wait_for_db`: hold a pod until PostgreSQL answers (PG node-loss failover).

Keycloak runs it as an init container. Keycloak 26 has no JDBC retry while it boots: a start
that meets no database (a failover: the -rw Service has no endpoint for about 24 s) ends the
process, and the pod goes into Kubernetes' crash back-off (nightlies 45407944540 and
47020531675). Waiting here first means Keycloak boots against a primary that answers.

"Answers" is PostgreSQL's own first reply, not only an open port: the SSLRequest message that
every client may send first (8 bytes), to which the server answers one byte, `S` or `N`, before
any authentication. No credentials, nothing logged but the host, the port and the wait.

Environment: SUPPORTX_DB_HOST, SUPPORTX_DB_PORT (5432), optional SUPPORTX_WAIT_TIMEOUT_SECONDS
(600; past it exit 1, so the pod restarts the wait and says why).
"""

import os
import socket
import struct
import sys
import time
from collections.abc import Callable

# PostgreSQL's SSLRequest: length 8, then the code 1234 5679 (protocol docs, "SSLRequest").
SSL_REQUEST = struct.pack("!II", 8, 80877103)
POLL_SECONDS = 2.0
ATTEMPT_TIMEOUT_SECONDS = 3.0
REPORT_EVERY_SECONDS = 10.0


def answers(host: str, port: int, timeout: float = ATTEMPT_TIMEOUT_SECONDS) -> bool:
    """Whether a PostgreSQL server at host:port replies to an SSLRequest within `timeout`."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(SSL_REQUEST)
            return sock.recv(1) in {b"S", b"N"}
    except OSError:  # refused, unreachable, no DNS answer yet, timed out
        return False


def wait(  # noqa: PLR0913 - three of them are keyword-only test seams (probe, sleep, clock)
    host: str,
    port: int,
    timeout: float,
    *,
    probe: Callable[[str, int], bool] = answers,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool:
    """Poll until the server answers (True) or `timeout` seconds pass (False)."""
    started = clock()
    reported = started
    while True:
        if probe(host, port):
            return True
        now = clock()
        if now - started >= timeout:
            return False
        if now - reported >= REPORT_EVERY_SECONDS:
            sys.stdout.write(
                f"wait_for_db: {host}:{port} not answering after {now - started:.0f}s\n"
            )
            reported = now
        sleep(POLL_SECONDS)


def main() -> int:  # pragma: no cover - the init-container entry point; wait and answers are tested
    """Init-container entry point."""
    host = os.environ["SUPPORTX_DB_HOST"]
    port = int(os.environ.get("SUPPORTX_DB_PORT", "5432"))
    timeout = float(os.environ.get("SUPPORTX_WAIT_TIMEOUT_SECONDS", "600"))
    started = time.monotonic()
    if wait(host, port, timeout):
        sys.stdout.write(
            f"wait_for_db: {host}:{port} answers ({time.monotonic() - started:.0f}s)\n"
        )
        return 0
    sys.stdout.write(f"wait_for_db: {host}:{port} did not answer within {timeout:.0f}s\n")
    return 1


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
