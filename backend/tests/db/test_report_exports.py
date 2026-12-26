"""Report exports and report settings (WP-035 session 3). Test names cite parity file 09.

The incident world of test_reports_api.py (the real incident source); object storage is
an in-memory fake (nothing touches the dev stack's MinIO); the worker's subject loader is
identity_access.subject_for, as in the consumers worker (lane B, #82).
"""

import csv
import io
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from openpyxl import load_workbook

from app.core.database import Database, create_engine
from app.core.errors import ServiceUnavailable
from app.core.tenancy import TenantContext
from app.modules.analytics.api.routes import STORAGE_STATE
from app.modules.analytics.domain.document import ReportDocument
from app.modules.analytics.service import capabilities
from app.modules.analytics.service.exports import (
    SubjectLoader,
    Worker,
    build_export,
    fail_stalled_exports,
)
from app.modules.identity_access import subject_for
from app.modules.work_items.service.survey_reporting import RESPONSE
from app.shared.labels import label
from tests.db import test_reports_api
from tests.db.test_custom_fields_api import add_field, choices
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tooling.db_testing import ThrowawayDatabase

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports

OPEN = {"field": "status_category", "op": "in", "value": ["open", "paused"]}


class MemoryStorage:
    """ObjectStorage in a dict (the port's methods the export path uses)."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        del content_type
        self.files[key] = data

    async def put_stream(self, key: str, parts: AsyncIterator[bytes], content_type: str) -> int:
        del content_type
        data = b"".join([part async for part in parts])
        self.files[key] = data
        return len(data)

    async def get(self, key: str) -> bytes | None:
        return self.files.get(key)

    async def delete(self, key: str) -> None:
        self.files.pop(key, None)

    async def check(self) -> None:
        return None

    async def read_range(self, key: str, start: int, end: int) -> AsyncIterator[bytes]:
        yield self.files[key][start : end + 1]


@pytest_asyncio.fixture
async def exporting(reports: World) -> AsyncIterator[tuple[World, MemoryStorage]]:
    storage = MemoryStorage()
    setattr(reports.app.state, STORAGE_STATE, storage)
    try:
        yield reports, storage
    finally:
        setattr(reports.app.state, STORAGE_STATE, None)


async def _request(world: World, org: Any, user: uuid.UUID, **body: Any) -> Any:  # noqa: ANN401 - JSON
    return await world.call(
        "POST",
        "/reports/exports",
        org,
        user,
        json={"title": "Open incidents", "definition": {"entity": "incident"}, **body},
        headers=CONSOLE,
    )


async def _build(
    migrated_db: ThrowawayDatabase,
    storage: MemoryStorage,
    org: Org,
    export_id: str,
    load_subject: SubjectLoader = subject_for,
) -> None:
    """What the consumers worker does for one requested export."""
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(org.tenant)) as session:
            await build_export(
                session,
                uuid.UUID(export_id),
                Worker(
                    reporting=database,
                    storage=storage,
                    load_subject=load_subject,
                    render_pdf=None,
                    timeout_seconds=30,
                    max_rows=1000,
                    link_days=7,
                ),
            )
    finally:
        await database.dispose()


async def test_req_rpt_058_records_csv_holds_exactly_what_the_user_may_list(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    world, storage = exporting
    a = world.a
    await test_reports_api.seed(world)
    await world.create(a, a.admin, group_id=str(a.ga), subject='=HYPERLINK("http://x","y")')
    requested = await _request(
        world,
        a,
        a.tech_a,
        format="csv",
        content="records",
        definition={"entity": "incident", "filter": OPEN, "group_by": [{"field": "priority"}]},
    )
    assert requested.status_code == 202, requested.text
    export = requested.json()
    assert export["status"] == "running"
    await _build(migrated_db, storage, a, export["id"])

    listed = await world.call("GET", "/reports/exports", a, a.tech_a)
    mine = next(e for e in listed.json() if e["id"] == export["id"])
    assert mine["status"] == "ready", mine
    visible = await test_reports_api.listed(world, a, a.tech_a, OPEN)
    assert mine["row_count"] == len(visible)  # tech_a's scope (D-052), nothing more

    download = await world.call("GET", f"/reports/exports/{export['id']}/file", a, a.tech_a)
    assert download.status_code == 200, download.text
    assert download.content.startswith("﻿".encode())
    rows = list(csv.reader(io.StringIO(download.content.decode("utf-8-sig"))))
    table = rows[rows.index(next(r for r in rows if r and r[0] == "Priority")) :]
    ids = {r[1] for r in table[1:]}
    assert len(ids) == len(visible)
    subjects = [r[2] for r in table[1:]]
    assert '\'=HYPERLINK("http://x","y")' in subjects  # neutralised (D-100)
    assert not any(s.startswith("=") for s in subjects)
    assert not any(r[0] in {"p1", "p2", "p3", "p4"} for r in table[1:])  # labels, never codes
    header = table[0]
    groups = {r[header.index("Group")] for r in table[1:]}
    assert "Alpha GA" in groups  # named by organization's resolver, not an id
    statuses = {r[header.index("Status")] for r in table[1:]}
    assert statuses <= {"New", "Not set"}, statuses
    assert "Unknown value" not in {cell for r in table[1:] for cell in r}

    # Only the person who asked can download it.
    other = await world.call("GET", f"/reports/exports/{export['id']}/file", a, a.tech_b)
    assert other.status_code == 404
    audit = await world.sql(
        "SELECT action, details FROM audit_entries WHERE tenant_id = $1 AND action LIKE 'report.%'",
        a.tenant,
    )
    actions = {r["action"] for r in audit}
    assert {"report.exported", "report.export_downloaded"} <= actions
    exported = next(r for r in audit if r["action"] == "report.exported")
    assert '"rows": ' + str(len(visible)) in str(exported["details"]).replace("'", '"')


async def test_req_rpt_058_ac1_xlsx_summary_and_records_with_totals(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    world, storage = exporting
    a = world.a
    await test_reports_api.seed(world)
    requested = await _request(
        world,
        a,
        a.lead,
        format="xlsx",
        content="records",
        language="ar",
        definition={"entity": "incident", "group_by": [{"field": "status_category"}]},
    )
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    data = (
        await world.call("GET", f"/reports/exports/{requested.json()['id']}/file", a, a.lead)
    ).content
    workbook = load_workbook(io.BytesIO(data))
    summary, records = workbook.worksheets
    assert summary.sheet_view.rightToLeft is True
    values = [[c.value for c in row] for row in summary.iter_rows()]
    total = values[-1]
    assert total[1] == 6  # every incident of org A, a number not text
    assert isinstance(total[1], int)
    assert records.max_row - 6 == 6  # header lines + blank + header, then six records


async def test_exports_need_permission_and_storage(exporting: tuple[World, MemoryStorage]) -> None:
    world, _storage = exporting
    a = world.a
    refused = await _request(world, a, a.requester, format="csv")
    assert refused.status_code == 403
    setattr(world.app.state, STORAGE_STATE, None)
    no_storage = await _request(world, a, a.tech_a, format="csv")
    assert no_storage.status_code == 503
    assert no_storage.json()["code"] == "storage_not_configured"


async def test_pdf_without_the_worker_image_fails_visibly(
    exporting: tuple[World, MemoryStorage],
    migrated_db: ThrowawayDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    world, storage = exporting
    a = world.a
    # No worker says it can make PDFs: refused up front, with a reason (QA6-RPT-01).
    refused = await _request(world, a, a.tech_a, format="pdf")
    assert problem(refused) == (409, "pdf_not_available")

    # One said so, then stopped before building it: the export still fails visibly.
    async def with_pdf(settings: object) -> list[str]:
        del settings
        return ["xlsx", "csv", "pdf"]

    monkeypatch.setattr(capabilities, "export_formats", with_pdf)
    requested = await _request(world, a, a.tech_a, format="pdf")
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    mine = (await world.call("GET", "/reports/exports", a, a.tech_a)).json()[0]
    assert (mine["status"], mine["problem"]) == ("failed", "pdf_not_available")
    events = await world.sql(
        "SELECT id FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'analytics.report_export.finished'",
        a.tenant,
    )
    assert events  # the person who asked is told live (REQ-RPT-056)


async def test_d041_report_settings_are_editable_by_admins_and_shape_weeks(reports: World) -> None:
    world = reports
    a = world.a
    got = await world.call("GET", "/reports/settings", a, a.tech_a)
    assert got.status_code == 200, got.text
    assert got.json()["week_start"] == "monday"
    assert got.json()["interactive_timeout_seconds"] == 30
    version = got.json()["version"]
    refused = await world.call(
        "PATCH",
        "/reports/settings",
        a,
        a.tech_a,
        json={"week_start": "sunday"},
        headers={**CONSOLE, "If-Match": f'"{version}"'},
    )
    assert refused.status_code == 403
    changed = await world.call(
        "PATCH",
        "/reports/settings",
        a,
        a.admin,
        json={"week_start": "sunday", "export_link_days": 3},
        headers={**CONSOLE, "If-Match": f'"{version}"'},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["week_start"] == "sunday"
    stale = await world.call(
        "PATCH",
        "/reports/settings",
        a,
        a.admin,
        json={"export_link_days": 5},
        headers={**CONSOLE, "If-Match": f'"{version}"'},
    )
    assert stale.status_code == 409
    out_of_range = await world.call(
        "PATCH",
        "/reports/settings",
        a,
        a.admin,
        json={"interactive_timeout_seconds": 600},
        headers={**CONSOLE, "If-Match": f'"{changed.json()["version"]}"'},
    )
    assert out_of_range.status_code == 422

    # A Wednesday incident counts in the week that starts on the Sunday before it.
    item = await world.create(a, a.admin)
    await world.sql(
        "UPDATE work_items SET created_at = '2026-10-21T10:00:00+00' WHERE id = $1",
        uuid.UUID(item["id"]),
    )
    weeks = await test_reports_api.ran(
        world,
        a,
        a.admin,
        filter={
            "field": "created_at",
            "op": "between",
            "value": ["2026-10-18T00:00:00Z", "2026-10-25T00:00:00Z"],
        },
        group_by=[{"field": "created_at", "bucket": "week"}],
    )
    assert [r["keys"][0][:10] for r in weeks["rows"]] == ["2026-10-18"]  # a Sunday
    audit = await world.sql(
        "SELECT outcome FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'report.settings_changed'",
        a.tenant,
    )
    # The change, and the three refusals (permission, stale version, out of range), are audited.
    assert sorted(r["outcome"] for r in audit).count("done") == 1
    assert len(audit) == 4


async def test_req_rpt_028_ac2_a_saturday_week_starts_on_saturday(reports: World) -> None:
    world = reports
    a = world.a
    version = (await world.call("GET", "/reports/settings", a, a.admin)).json()["version"]
    changed = await world.call(
        "PATCH",
        "/reports/settings",
        a,
        a.admin,
        json={"week_start": "saturday"},
        headers={**CONSOLE, "If-Match": f'"{version}"'},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["week_start"] == "saturday"
    # A Wednesday incident counts in the week that starts on the Saturday before it.
    item = await world.create(a, a.admin)
    await world.sql(
        "UPDATE work_items SET created_at = '2026-10-21T10:00:00+00' WHERE id = $1",
        uuid.UUID(item["id"]),
    )
    weeks = await test_reports_api.ran(
        world,
        a,
        a.admin,
        filter={
            "field": "created_at",
            "op": "between",
            "value": ["2026-10-17T00:00:00Z", "2026-10-24T00:00:00Z"],
        },
        group_by=[{"field": "created_at", "bucket": "week"}],
    )
    assert [r["keys"][0][:10] for r in weeks["rows"]] == ["2026-10-17"]  # a Saturday
    assert weeks["rows"][0]["values"] == [1]
    drilled = await test_reports_api.listed(world, a, a.admin, weeks["rows"][0]["drill"])
    assert len(drilled) == 1


async def test_categories_are_named_by_their_full_path_like_the_screens(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    world, storage = exporting
    a = world.a
    await world.call("GET", "/incidents/categories", a, a.admin)  # seeds the tenant's tree
    printer = await world.sql(
        "SELECT id FROM work_item_categories WHERE tenant_id = $1 AND code = 'printer'", a.tenant
    )
    assert printer, "the default category tree has a printer under hardware"
    await world.create(a, a.admin, category_id=str(printer[0]["id"]))
    requested = await _request(
        world,
        a,
        a.admin,
        format="csv",
        definition={"entity": "incident", "group_by": [{"field": "category_id"}]},
    )
    await _build(migrated_db, storage, a, requested.json()["id"])
    data = (
        await world.call("GET", f"/reports/exports/{requested.json()['id']}/file", a, a.admin)
    ).content.decode("utf-8-sig")
    assert "Hardware \u203a Printer" in data  # "Hardware > Printer" with the angle quote


async def no_entitlements(session: Any, tenant_id: uuid.UUID, user_id: uuid.UUID) -> Any:  # noqa: ANN401 - SubjectLoader
    """A worker without the entitlement service, as the consumers worker was (e2e, 2026-10-28)."""
    del session, tenant_id, user_id
    raise ServiceUnavailable(code="entitlements_unavailable")


async def test_req_rpt_056_a_worker_missing_a_service_fails_the_export_visibly(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    world, storage = exporting
    a = world.a
    export = (await _request(world, a, a.tech_a, format="csv")).json()
    await _build(migrated_db, storage, a, export["id"], load_subject=no_entitlements)
    mine = next(
        e
        for e in (await world.call("GET", "/reports/exports", a, a.tech_a)).json()
        if e["id"] == export["id"]
    )
    assert (mine["status"], mine["problem"]) == ("failed", "report_failed")  # not "running"
    assert storage.files == {}


async def test_req_rpt_056_an_export_lost_by_its_worker_is_failed_by_the_sweep(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    world, _storage = exporting
    a = world.a
    lost = (await _request(world, a, a.tech_a, format="csv")).json()
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        now = datetime.now(UTC)
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            assert await fail_stalled_exports(session, now - timedelta(hours=1)) == 0  # recent
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            assert await fail_stalled_exports(session, now + timedelta(seconds=1)) == 1
    finally:
        await database.dispose()
    mine = next(
        e
        for e in (await world.call("GET", "/reports/exports", a, a.tech_a)).json()
        if e["id"] == lost["id"]
    )
    assert (mine["status"], mine["problem"]) == ("failed", "report_failed")
    finished = await world.sql(
        "SELECT 1 FROM outbox_events WHERE tenant_id = $1 AND aggregate_id = $2"
        " AND event_type = 'analytics.report_export.finished'",
        a.tenant,
        lost["id"],
    )
    assert finished  # the person sees it fail live


@pytest.mark.parametrize("language", ["en", "ar"])
async def test_bug_01_no_export_header_reads_unknown_value(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase, language: str
) -> None:
    """Records exports and a grouping by a custom field name every column (QA WP-035 BUG-01)."""
    world, storage = exporting
    a = world.a
    await add_field(
        world,
        a,
        field_type="choice",
        labels={"en": "Floor", "ar": "الطابق"},
        choices=choices("Ground", "First"),
    )
    await world.create(a, a.admin, custom={"floor": "first"})
    requested = await _request(
        world,
        a,
        a.admin,
        format="xlsx",
        content="records",
        language=language,
        definition={"entity": "incident", "group_by": [{"field": "custom.floor"}]},
    )
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    data = (
        await world.call("GET", f"/reports/exports/{requested.json()['id']}/file", a, a.admin)
    ).content
    unknown = label("reports.unknown_value", language)
    for sheet in load_workbook(io.BytesIO(data)).worksheets:
        cells = {c.value for row in sheet.iter_rows() for c in row}
        assert unknown not in cells, sheet.title
    summary, records = load_workbook(io.BytesIO(data)).worksheets
    floor = "الطابق" if language == "ar" else "Floor"
    assert floor in {c.value for row in summary.iter_rows() for c in row}
    header = next([c.value for c in row] for row in records.iter_rows() if row[0].value == floor)
    assert header[1:3] == (["المعرّف", "الموضوع"] if language == "ar" else ["ID", "Subject"])


async def test_records_export_takes_chosen_columns_and_sort_for_list_exports(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    """The incident list's export (WP-020d) reuses this job: its columns, its sort, its scope."""
    world, storage = exporting
    a = world.a
    await test_reports_api.seed(world)
    await world.create(a, a.admin, subject="Aardvark first", group_id=str(a.ga))
    requested = await _request(
        world,
        a,
        a.tech_a,
        format="csv",
        content="records",
        definition={
            "entity": "incident",
            "columns": ["subject", "display_id", "group_id"],
            "sort": [{"field": "subject", "desc": False}],
        },
    )
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    data = (
        await world.call("GET", f"/reports/exports/{requested.json()['id']}/file", a, a.tech_a)
    ).content
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    header_at = next(i for i, r in enumerate(rows) if r[:2] == ["Subject", "ID"])
    records = rows[header_at + 1 :]
    assert rows[header_at] == ["Subject", "ID", "Group"]
    assert records[0][0] == "Aardvark first"  # sorted by subject
    visible = await test_reports_api.listed(world, a, a.tech_a, None)
    assert len(records) == len(visible)  # the requester's scope, nothing more


async def test_d155_csv_dates_are_iso_with_the_zone_in_the_header(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    """D-155: whatever the person reads on screen, a CSV date is ISO 8601 in the export's zone,
    and its column header names that zone ("Created (Asia/Karachi)")."""
    world, storage = exporting
    a = world.a
    await test_reports_api.seed(world)
    requested = await _request(
        world,
        a,
        a.tech_a,
        format="csv",
        content="records",
        definition={"entity": "incident", "columns": ["subject", "created_at"]},
    )
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    data = (
        await world.call("GET", f"/reports/exports/{requested.json()['id']}/file", a, a.tech_a)
    ).content
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    header_at = next(i for i, r in enumerate(rows) if r[:1] == ["Subject"])
    header = rows[header_at][1]
    assert re.fullmatch(r"Created \([A-Za-z_]+(/[A-Za-z_+-]+)*\)", header), header
    values = [r[1] for r in rows[header_at + 1 :] if len(r) > 1 and r[1]]
    assert values
    assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", v) for v in values), values


@pytest.mark.parametrize(
    ("definition", "field", "code"),
    [
        ({"columns": ["subject", "nope"]}, "columns[1]", "unknown_column"),
        ({"columns": ["subject", "subject"]}, "columns", "duplicate_column"),
        ({"sort": [{"field": "nope"}]}, "sort[0].field", "unknown_column"),
    ],
)
async def test_chosen_columns_and_sort_are_checked(
    exporting: tuple[World, MemoryStorage],
    definition: dict[str, Any],
    field: str,
    code: str,
) -> None:
    world, _storage = exporting
    a = world.a
    refused = await _request(
        world,
        a,
        a.admin,
        format="csv",
        content="records",
        definition={"entity": "incident", **definition},
    )
    assert refused.status_code == 422
    assert {(e["field"], e["code"]) for e in refused.json()["errors"]} == {(field, code)}


async def test_req_adm_075_ac3_the_results_export_matches_the_list_filters(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    """REQ-ADM-075 AC3: the survey results (the survey report, lane A 2026-12-16) exported with
    the filters on screen hold exactly what the screen counts, per filter."""
    from tests.db import test_survey_reports as surveys  # noqa: PLC0415 - its seeding helpers

    world, storage = exporting
    a = world.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    survey = await surveys._anonymous(  # noqa: SLF001
        world, a, ["portal"] * 3 + ["mail"] * 2, anonymous=False
    )
    for channel, expected in (("portal", 3), ("mail", 2)):
        definition = {
            "entity": RESPONSE,
            "filter": {
                "and": [
                    {"field": "survey", "op": "eq", "value": str(survey)},
                    {"field": "channel", "op": "eq", "value": channel},
                ]
            },
            "group_by": [{"field": "survey"}],
        }
        screen = await world.call(
            "POST", "/reports/run", a, viewer, json={"definition": definition}, headers=CONSOLE
        )
        assert screen.status_code == 200, screen.text
        assert screen.json()["totals"] == [expected], channel
        requested = await _request(
            world, a, viewer, format="csv", content="records", definition=definition
        )
        assert requested.status_code == 202, requested.text
        await _build(migrated_db, storage, a, requested.json()["id"])
        listed = await world.call("GET", "/reports/exports", a, viewer)
        mine = next(e for e in listed.json() if e["id"] == requested.json()["id"])
        assert (mine["status"], mine["row_count"]) == ("ready", expected), mine


async def test_d199_exports_never_reach_a_withheld_anonymous_group(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    """A records export lists no anonymous survey's response, and a summary export leaves out
    what the screen withholds (the coordinator's check on the D-199 follow-up)."""
    from tests.db import test_survey_reports as surveys  # noqa: PLC0415 - its seeding helpers

    world, storage = exporting
    a = world.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    four = await surveys._anonymous(world, a, ["portal"] * 4)  # noqa: SLF001
    named = await surveys._seed(world, a)  # noqa: SLF001 - not anonymous: one response

    async def exported(survey: uuid.UUID, content: str) -> int:
        requested = await _request(
            world, a, viewer, format="csv", content=content,
            definition={
                "entity": RESPONSE,
                "filter": {"field": "survey", "op": "eq", "value": str(survey)},
                "group_by": [{"field": "survey"}],
            },
        )  # fmt: skip
        assert requested.status_code == 202, requested.text
        await _build(migrated_db, storage, a, requested.json()["id"])
        listed = await world.call("GET", "/reports/exports", a, viewer)
        mine = next(e for e in listed.json() if e["id"] == requested.json()["id"])
        assert mine["status"] == "ready", mine
        return int(mine["row_count"])

    assert await exported(four, "records") == 0  # one row is one person's anonymous answer
    assert await exported(four, "summary") == 0  # the group of four is withheld
    assert await exported(named, "records") == 1  # not anonymous: listed as before
    # D-202: each file over anonymous results is audited when it is built, as its requester.
    files = await world.sql(
        "SELECT actor_id, details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'report.anonymous_survey_run' AND details->>'via' = 'file'",
        a.tenant,
    )
    assert len(files) == 2  # the two runs over the anonymous survey; the named one is free
    assert {r["actor_id"] for r in files} == {viewer}


async def test_d199_a_cut_top_n_shows_no_totals_on_screen_or_in_a_file(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    """The top-N leak (lane C found, lane B confirmed, 2026-12-06): with a limit of N and N + 1
    groups, the cut group holding fewer than the floor, the totals less the groups shown would
    give it away. On a protected source a cut result shows no totals, on screen and in a file,
    and a file never holds more than N groups. A source without the rule keeps its totals."""
    from tests.db import test_survey_reports as surveys  # noqa: PLC0415 - its seeding helpers

    world, storage = exporting
    a = world.a
    viewer = await surveys._viewer(world, a, "all")  # noqa: SLF001 - the survey tests' helpers
    survey = await surveys._anonymous(  # noqa: SLF001
        world, a, ["portal"] * 6 + ["mail"] * 5 + ["link"] * 2
    )
    definition = {
        "entity": RESPONSE,
        "filter": {"field": "survey", "op": "eq", "value": str(survey)},
        "group_by": [{"field": "channel"}],
        "order": "value_desc",
        "limit": 2,
    }
    ran = await world.call("POST", "/reports/run", a, viewer, json={"definition": definition})
    assert ran.status_code == 200, ran.text
    result = ran.json()
    assert result["truncated"]
    assert [r["values"] for r in result["rows"]] == [[6], [5]]
    assert result["totals"] == [None]  # 13 less 11 would name the two by link
    assert result["totals_withheld"]

    requested = await _request(
        world, a, viewer, format="csv", content="summary", definition=definition
    )
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    mine = next(
        e
        for e in (await world.call("GET", "/reports/exports", a, viewer)).json()
        if e["id"] == requested.json()["id"]
    )
    assert mine["status"] == "ready", mine
    assert mine["row_count"] == 2  # the top two, never three
    file = await world.call("GET", f"/reports/exports/{mine['id']}/file", a, viewer)
    rows = [r for r in csv.reader(io.StringIO(file.content.decode("utf-8-sig"))) if r]
    assert rows[-1][-1] == ""  # the totals row holds no number
    assert "13" not in rows[-1]

    # The same shape without the rule (incidents): the totals stand.
    await world.create(a, a.admin, group_id=str(a.ga))
    await world.create(a, a.admin, group_id=str(a.ga))
    await world.create(a, a.admin, group_id=str(a.gb))
    await world.create(a, a.admin)
    open_cut = await test_reports_api.ran(
        world, a, a.admin, group_by=[{"field": "group_id"}], order="value_desc", limit=2
    )
    whole = await test_reports_api.ran(world, a, a.admin, group_by=[{"field": "group_id"}])
    assert open_cut["truncated"]
    assert open_cut["totals"] == whole["totals"]  # every incident, the survey's one included
    assert not open_cut["totals_withheld"]


async def test_d201_a_read_only_tenant_s_export_still_completes(
    exporting: tuple[World, MemoryStorage],
    migrated_db: ThrowawayDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read-only users "can view and export their data" (architecture.md §13; the coordinator,
    D-201): an export asked for while the licence is read-only is built as ever."""
    from app.shared import tenants  # noqa: PLC0415 - patched for this test only

    world, storage = exporting
    a = world.a

    async def read_only(tenant: uuid.UUID, _session: object) -> tenants.WriteState:
        del tenant
        return tenants.WriteState(writable=False, state="read_only", reason="suspended")

    monkeypatch.setattr(tenants, "_write_state", [read_only])
    monkeypatch.setattr(tenants, "_last_seen", {})
    requested = await _request(world, a, a.tech_a, format="csv")
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    listed = await world.call("GET", "/reports/exports", a, a.tech_a)
    mine = next(e for e in listed.json() if e["id"] == requested.json()["id"])
    assert mine["status"] == "ready", mine


# --- REQ-RPT-005: labels, never codes, in every result ------------------------------------------


async def _file(world: World, org: Org, user: uuid.UUID, export_id: str) -> bytes:
    response = await world.call("GET", f"/reports/exports/{export_id}/file", org, user)
    return bytes(response.content)


def _summary_cells(data: bytes) -> set[Any]:
    summary = load_workbook(io.BytesIO(data)).worksheets[0]
    return {c.value for row in summary.iter_rows() for c in row}


async def test_req_rpt_005_ac1_a_status_grouping_names_statuses_in_xlsx_and_pdf(
    exporting: tuple[World, MemoryStorage],
    migrated_db: ThrowawayDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ "New", never `new`, in the XLSX and in what the PDF is drawn from (the CSV and the screen
    have their own tests: test_req_rpt_058_records_csv_holds_exactly_what_the_user_may_list,
    the reports e2e)."""
    world, storage = exporting
    a = world.a
    await test_reports_api.seed(world)
    by_status = {"entity": "incident", "group_by": [{"field": "status"}]}
    xlsx = await _request(world, a, a.lead, format="xlsx", definition=by_status)
    assert xlsx.status_code == 202, xlsx.text
    await _build(migrated_db, storage, a, xlsx.json()["id"])
    cells = _summary_cells(await _file(world, a, a.lead, xlsx.json()["id"]))
    assert "New" in cells
    assert "new" not in cells

    async def with_pdf(settings: object) -> list[str]:
        del settings
        return ["xlsx", "csv", "pdf"]

    monkeypatch.setattr(capabilities, "export_formats", with_pdf)
    drawn: list[ReportDocument] = []

    def capture(made: ReportDocument) -> bytes:
        drawn.append(made)
        return b"%PDF-1.7 test"

    pdf = await _request(world, a, a.lead, format="pdf", definition=by_status)
    assert pdf.status_code == 202, pdf.text
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            await build_export(
                session,
                uuid.UUID(pdf.json()["id"]),
                Worker(
                    reporting=database,
                    storage=storage,
                    load_subject=subject_for,
                    render_pdf=capture,
                    timeout_seconds=30,
                    max_rows=1000,
                    link_days=7,
                ),
            )
    finally:
        await database.dispose()
    (made,) = drawn
    groups = {row[0].text for row in made.table.rows}
    assert "New" in groups
    assert "new" not in groups
    assert made.chart is None or "new" not in {s.label for s in made.chart.slices}


async def test_vmqa_55_open_by_priority_pdf_reads_p1_first_in_the_app_s_colours(
    exporting: tuple[World, MemoryStorage],
    migrated_db: ThrowawayDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """VMQA-55 (Haider 12-25): the shipped "open by priority" orders by count on screen
    (value_desc); its PDF reads P1 to P4 by the tenant's rank, each in the app's colour, with the
    tenant on the header, the run's details, tiles, "% of total" and the age measures."""
    world, storage = exporting
    a = world.a
    for priority, how_many in (("p4", 3), ("p2", 2), ("p1", 1)):
        for _ in range(how_many):
            made = await world.create(a, a.admin, priority=priority, priority_reason="Test")
            assert made["priority"] == priority

    async def with_pdf(settings: object) -> list[str]:
        del settings
        return ["xlsx", "csv", "pdf"]

    monkeypatch.setattr(capabilities, "export_formats", with_pdf)
    drawn: list[ReportDocument] = []

    def capture(made: ReportDocument) -> bytes:
        drawn.append(made)
        return b"%PDF-1.7 test"

    definition = {
        "entity": "incident",
        "filter": {"field": "status_category", "op": "in", "value": ["open", "paused"]},
        "group_by": [{"field": "priority"}],
        "measures": ["count", "overdue_count", "oldest_open_age", "average_open_age"],
        "order": "value_desc",
        "chart": "doughnut",
    }
    pdf = await _request(world, a, a.lead, format="pdf", definition=definition)
    assert pdf.status_code == 202, pdf.text
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            await build_export(
                session,
                uuid.UUID(pdf.json()["id"]),
                Worker(
                    reporting=database,
                    storage=storage,
                    load_subject=subject_for,
                    render_pdf=capture,
                    timeout_seconds=30,
                    max_rows=1000,
                    link_days=7,
                ),
            )
    finally:
        await database.dispose()
    (page,) = drawn
    names = [row[0].text for row in page.table.rows]
    codes = [n.split(" ")[0] for n in names]
    assert codes == sorted(codes)  # P1 first, never by count
    assert codes[0] == "P1"
    assert page.table.rows[0][0].chip == "#cf1322"  # the app's P1 red (tenant default)
    assert page.chart is not None
    assert page.chart.kind == "bars"  # ordered categories: bars, never a pie
    assert page.table.headers[2] == "% of total"
    assert page.brand.name  # the tenant on the header band
    labels = [label for label, _ in page.details]
    assert labels[:2] == ["Date range", "Filters"]
    assert "Run" in labels
    assert page.tiles[0].label == "Total"
    assert page.tiles[1].colour == "#cf1322"
    oldest = page.table.headers.index("Oldest open")
    assert page.table.rows[0][oldest].text  # an age, written in hours or days


async def test_req_rpt_005_ac2_an_admin_value_without_arabic_falls_back_to_english(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    world, storage = exporting
    a = world.a
    await add_field(
        world, a, field_type="choice", labels={"en": "Wing"}, choices=choices("East", "West")
    )
    await world.create(a, a.admin, custom={"wing": "east"})
    requested = await _request(
        world,
        a,
        a.admin,
        format="xlsx",
        language="ar",
        definition={"entity": "incident", "group_by": [{"field": "custom.wing"}]},
    )
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    cells = _summary_cells(await _file(world, a, a.admin, requested.json()["id"]))
    assert "Wing" in cells  # no Arabic name: the English one, never the code or "unknown"
    assert "East" in cells
    assert "east" not in cells
    assert label("reports.unknown_value", "ar") not in cells


async def test_req_rpt_005_ac3_an_empty_value_is_grouped_as_not_set_in_the_users_language(
    exporting: tuple[World, MemoryStorage], migrated_db: ThrowawayDatabase
) -> None:
    """The spec's example is priority; an incident's priority is never empty here (a type's
    default applies), so the same rule is shown on a field that can be: the category."""
    world, storage = exporting
    a = world.a
    await world.create(a, a.admin)  # no category chosen
    requested = await _request(
        world,
        a,
        a.admin,
        format="xlsx",
        language="ar",
        definition={"entity": "incident", "group_by": [{"field": "category_id"}]},
    )
    assert requested.status_code == 202, requested.text
    await _build(migrated_db, storage, a, requested.json()["id"])
    cells = _summary_cells(await _file(world, a, a.admin, requested.json()["id"]))
    assert label("reports.not_set", "ar") in cells  # "غير محدد"


async def test_vmqa_55_the_report_footer_is_a_tenant_setting(reports: World) -> None:
    """VMQA-55 PR B (0289): an admin writes the PDF page's footer line; empty puts the shipped
    line back; it stays one line of at most 200 characters (the page writes it as a CSS string)."""
    world = reports
    a = world.a

    async def patch(body: dict[str, object]) -> Any:  # noqa: ANN401 - the test client's response
        version = (await world.call("GET", "/reports/settings", a, a.admin)).json()["version"]
        return await world.call(
            "PATCH",
            "/reports/settings",
            a,
            a.admin,
            json=body,
            headers={**CONSOLE, "If-Match": f'"{version}"'},
        )

    assert (await world.call("GET", "/reports/settings", a, a.tech_a)).json()["footer_text"] is None
    saved = await patch({"footer_text": "  Internal use only, Finance  "})
    assert saved.status_code == 200, saved.text
    assert saved.json()["footer_text"] == "Internal use only, Finance"  # trimmed
    two_lines = await patch({"footer_text": "Line one\nline two"})
    assert problem(two_lines)[0] == 422
    assert two_lines.json()["errors"][0]["code"] == "report_footer_one_line"
    # A bidi override could reverse the printed line; C1 controls are refused too (lane A).
    for sneaky in ("Internal \u202eesu", "Internal \u2066use\u2069", "Internal\x85use"):
        refused = await patch({"footer_text": sneaky})
        assert refused.json()["errors"][0]["code"] == "report_footer_one_line", sneaky
    long = await patch({"footer_text": "x" * 201})
    assert long.json()["errors"][0]["code"] == "report_footer_too_long"
    cleared = await patch({"footer_text": "   "})
    assert cleared.json()["footer_text"] is None  # the shipped line again
