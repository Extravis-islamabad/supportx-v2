"""`python -m tooling.platform_audit verify|export`: the platform audit chain (ADR-054), CLI only.

There is no HTTP route to it: platform operators verify and export it here, as the integrity job
does, through the app role's reading definers (`platform_audit_rows`, `platform_audit_anchors`).
- `verify`: the kept chain and its anchors, with the trusted anchor keys; exit 1 on a problem.
- `export [file]`: JSON lines, one per row then one per anchor (hashes as hex), for an offline
  check or an archive.
Uses SUPPORTX_DATABASE_URL and the audit key settings (SUPPORTX_AUDIT_SIGNING_KEY and
SUPPORTX_AUDIT_RETIRED_KEYS) as the worker does.
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.core.database import Database
from app.modules.audit.service import platform_chain
from app.modules.audit.service.jobs import trusted_from


def _plain(row: dict[str, Any]) -> dict[str, Any]:
    return {
        k: (bytes(v).hex() if isinstance(v, (bytes, memoryview)) else v) for k, v in row.items()
    }


async def _run(command: str, target: str | None) -> tuple[int, str]:
    settings = Settings.load(service_name="supportx-platform-audit")
    database = Database.from_settings(settings)
    if database is None:
        return 2, "platform audit: no database configured\n"
    try:
        async with database.platform_session() as session:
            rows = await platform_chain.rows(session)
            anchors = await platform_chain.anchors(session)
    finally:
        await database.dispose()
    if command == "verify":
        result = platform_chain.verify_rows(rows, anchors, trusted_from(settings))
        if result.finding is None:
            return 0, f"platform chain: {result.checked} entries verified\n"
        problem = result.finding
        return 1, f"platform chain: {problem.problem.value} at seq {problem.seq}\n"
    lines = [json.dumps(_plain(r), default=str, sort_keys=True) for r in rows + anchors]
    del target  # written by main(), outside the event loop
    return 0, "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:  # pragma: no cover - thin CLI over tested functions
    """Entry point."""
    if not argv or argv[0] not in {"verify", "export"}:
        sys.stderr.write("usage: python -m tooling.platform_audit verify | export [file]\n")
        return 2
    target = argv[1] if len(argv) > 1 else None
    status, text = asyncio.run(_run(argv[0], target))
    if argv[0] == "export" and target and status == 0:
        Path(target).write_text(text, encoding="utf-8")
    else:
        (sys.stdout if status in {0, 1} else sys.stderr).write(text)
    return status


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
