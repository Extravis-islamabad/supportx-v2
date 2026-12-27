"""DEV ONLY: render built-in reports from the Northwind bank's data (VMQA-55 look review).

    uv run python -m tooling.report_render_bank <stack backend .env> <out-dir>

Reads the dev stack's bank tenant through the real export path (`render_file`: the app's tenant
role and supportx_report, under RLS), with the coordinator's conditions (12-25):
- every connection is READ ONLY at the server (`default_transaction_read_only`), so nothing,
  not even a stray UPDATE, can write: no export row, no stored object, no event, no audit;
- no Keycloak call; only the bank tenant's built-in report; the PDF goes to `out-dir` only.
"""

import asyncio
import os
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import event, text

from app.core.config import Settings
from app.core.database import Database, create_engine
from app.core.modules import discover_modules
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.analytics.domain.builtin import BUILTIN_REPORTS
from app.modules.analytics.infra.template import render_report
from app.modules.analytics.service.exports import Worker, render_file
from app.modules.identity_access import subject_for
from app.modules.organization import tenant_for_slug
from app.shared.labels import plain_label

REPORTS = ("incidents_open_by_priority", "assets_by_state", "assets_by_product_type")
SLUG = "bank"  # the default tenant; `--tenant showcase` for one with demo incidents


def _env(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of a .env (values are never printed)."""
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            found[key.strip()] = value.strip().strip('"')
    return found


def _read_only(url: str, name: str) -> Database:
    engine = create_engine(url, application_name=name, use_null_pool=True)

    @event.listens_for(engine.sync_engine, "connect")
    def _no_writes(dbapi_connection: Any, _record: Any) -> None:  # noqa: ANN401 - DBAPI types
        cursor = dbapi_connection.cursor()
        cursor.execute("SET default_transaction_read_only = on")
        cursor.close()

    return Database(engine)


@dataclass
class _Spec:
    tenant_id: uuid.UUID
    requested_by: uuid.UUID
    title: str
    definition: dict[str, Any]
    language: str
    format: str = "pdf"
    content: str = "summary"
    time_zone: str = "Asia/Karachi"
    extra: dict[str, Any] = field(default_factory=dict)


async def _bank(app: Database, slug: str = SLUG) -> tuple[uuid.UUID, uuid.UUID]:
    """The bank tenant and its first active admin, read as the platform (no writes)."""
    found = await tenant_for_slug(app, slug)
    if found is None:
        msg = "no bank tenant on this stack (make bank-seed)"
        raise SystemExit(msg)
    tenant = found.tenant_id
    async with app.tenant_session(TenantContext(tenant)) as session:
        admin = await session.scalar(
            text(
                "SELECT u.id FROM users u JOIN user_roles ur ON ur.user_id = u.id "
                "JOIN roles r ON r.id = ur.role_id WHERE u.tenant_id = :t "
                "AND r.key = 'tenant_admin' AND u.status = 'active' ORDER BY u.created_at LIMIT 1"
            ),
            {"t": tenant},
        )
    if admin is None:
        msg = "the bank has no active admin"
        raise SystemExit(msg)
    return tenant, admin


async def render(
    env_file: Path, out: Path, slug: str = SLUG, reports: tuple[str, ...] = REPORTS
) -> list[Path]:
    """Write the bank's priority report in English and Arabic to `out`."""
    values = _env(env_file)
    app_url = values["SUPPORTX_DATABASE_URL"]
    report_url = values.get("SUPPORTX_REPORTING_DATABASE_URL") or app_url
    app = _read_only(app_url, "report-render-bank")
    reporting = _read_only(report_url, "report-render-bank-reports")
    written: list[Path] = []
    # The entitlement interface, as the consumers worker starts it (subject_for asks it).
    os.environ.update(values)
    stop = await licensing.start_worker_service(Settings(), app, discover_modules())
    try:
        tenant, admin = await _bank(app, slug)
        worker = Worker(
            reporting=reporting,
            storage=None,
            load_subject=subject_for,
            render_pdf=render_report,
            timeout_seconds=60,
            max_rows=1000,
            link_days=1,
        )
        for code, language in [(c, lang) for c in reports for lang in ("en", "ar")]:
            report = next(r for r in BUILTIN_REPORTS if r.code == code)
            spec = _Spec(
                tenant_id=tenant,
                requested_by=admin,
                title=plain_label(f"report.{code}", language),
                definition=report.definition.model_dump(mode="json"),
                language=language,
            )
            async with app.tenant_session(TenantContext(tenant, admin)) as session:
                made = await render_file(session, spec, worker)
            if isinstance(made, str):
                msg = f"the export refused: {made}"
                raise SystemExit(msg)
            path, _rows = made
            name = "northwind" if slug == "bank" else slug
            target = out / f"{name}-{code.replace('_', '-')}-{language}.pdf"
            target.write_bytes(path.read_bytes())
            path.unlink()
            written.append(target)
    finally:
        await stop()
        await app.dispose()
        await reporting.dispose()
    return written


def main(argv: list[str]) -> int:  # pragma: no cover - dev tool
    """CLI: the stack's backend .env, then the output folder."""
    slug = SLUG
    if len(argv) == 4 and argv[2] == "--tenant":  # noqa: PLR2004 - env, out, --tenant, slug
        slug = argv[3]
    elif len(argv) != 2:  # noqa: PLR2004 - two arguments
        sys.stderr.write("usage: report_render_bank <stack .env> <out-dir> [--tenant <slug>]\n")
        return 2
    out = Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    reports = REPORTS if slug == SLUG else ("incidents_open_by_priority",)
    for path in asyncio.run(render(Path(argv[0]), out, slug, reports)):
        sys.stdout.write(f"wrote {path}\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
