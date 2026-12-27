"""`python -m workers.trusted_certificates <add|bundle>`: the operator's trusted CAs (D-250).

Haider 12-25: an operator command on the server installs the installation's trusted CA certificates
into the sign-in server's (Keycloak's) trust store, also before the console can be reached. The
installer (`supportx-install trust add --file PATH` / `trust apply`) runs this in the API's pod with
`kubectl exec`, attached, so what it prints comes back to the installer only, never into a log:

- `add`: the certificate file arrives on stdin (the installer reads the operator's file by path,
  never pasted text; 64 KB at most), is checked by the same rules as the console's upload, and is
  added to the installation's list;
- `bundle`: prints every live certificate as one PEM bundle, which the installer writes into the
  trust store's Secret before restarting the sign-in server.

The answer is one JSON line on stdout, a refusal too (`{"error": "<code>"}`, exit status 1, or 2
for an unknown command); logs go to stderr. Certificates are public: nothing secret is printed.
"""

import asyncio
import json
import sys

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import ValidationFailed
from app.core.logging import configure_logging, get_logger
from app.modules.integrations import trusted_certificate_store as store

log = get_logger("workers.trusted_certificates")
COMMANDS = ("add", "bundle")


def _answer(body: dict[str, object]) -> None:
    print(json.dumps(body))  # noqa: T201 - the CLI's answer, read by the installer


async def main(command: str, stdin: bytes) -> int:
    """One command; the exit status."""
    if command not in COMMANDS:
        _answer({"error": "unknown_command"})
        return 2
    settings = Settings.load(service_name="supportx-trusted-certificates")
    configure_logging(settings)
    database = Database.from_settings(settings)
    if database is None:
        _answer({"error": "no_database"})
        return 1
    try:
        if command == "bundle":
            _answer({"pem": await store.installation_bundle(database) or ""})
            return 0
        async with database.platform_session() as session:
            added, _details = await store.add(session, stdin, actor=None, source="operator")
    except ValidationFailed as refused:
        _answer({"error": refused.errors[0].code if refused.errors else "invalid"})
        return 1
    finally:
        await database.dispose()
    _answer(
        {
            "added": [
                {
                    "fingerprint": c.fingerprint,
                    "subject": c.subject,
                    "not_after": c.not_after.isoformat(),
                }
                for c in added
            ]
        }
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    # At most one byte past the limit is read, so an oversized file is refused, never buffered.
    data = sys.stdin.buffer.read(store.MAX_UPLOAD_BYTES + 1) if name == "add" else b""
    sys.exit(asyncio.run(main(name, data)))
