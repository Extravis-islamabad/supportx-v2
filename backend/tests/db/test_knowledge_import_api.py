"""Knowledge article imports over HTTP (WP-060 S7; REQ-KB-088; migration 0220).

The R1 trim: CSV or XLSX with HTML bodies through the shared sheets reader, a dry run that saves
nothing (AC1), sanitised bodies (AC2), missing topics made and listed (AC3), and a history that
keeps each job's file, who ran it and its results (AC4). The file is a stored file of the shared
files service on real S3-compatible storage (a fresh bucket), with scanning not required here
(NoScanner), so the job opens it at once.

The incident world of test_incidents_api.py: org A's admin holds every permission (knowledge
import and approve at `all` among them); technicians hold neither; org B is for isolation.
"""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import text

from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules.knowledge.service import imports
from app.modules.system.service import files as system_files
from app.shared.files.infra.scanner import NoScanner
from app.shared.files.service.core import FileServices
from app.shared.storage import S3Storage
from tests.db import test_incidents_api
from tests.db.test_audit_exports import storage
from tests.db.test_files_api import KEYRING  # one installation key for the whole DB suite
from tests.db.test_incidents_api import CONSOLE, Org, World, problem, role
from tests.db.test_knowledge_api import _match, _topic

__all__ = ["storage"]  # the fixture, re-used

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/knowledge/imports"
HEAD = "title,topic_path,body_html"


@pytest.fixture
async def files(world: World, storage: S3Storage) -> AsyncIterator[FileServices]:
    """The world's API and the import job use real storage and the key ring; no scan needed."""
    services = FileServices(
        storage=storage, keyring=KEYRING, scanner=NoScanner(), scan_required=False
    )
    setattr(world.app.state, system_files.FILES_STATE, services)
    system_files.use_services(services)
    imports.use_services(services)
    yield services
    imports.use_services(None)
    system_files.use_services(None)


def _new() -> dict[str, str]:
    return {**CONSOLE, "Idempotency-Key": str(uuid.uuid4()), "Content-Type": "text/csv"}


async def _upload(
    world: World,
    org: Org,
    content: bytes,
    *,
    user: uuid.UUID | None = None,
    name: str = "articles.csv",
    **params: Any,  # noqa: ANN401 - query parameters
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST", BASE, org, user or org.admin,
        params={"name": name, **params}, content=content, headers=_new(),
    )  # fmt: skip


async def _run_jobs(world: World) -> None:
    """The consumers worker's schedule, as the application role (RLS applies)."""
    database = Database(
        create_engine(world.db.app_url, application_name="test", use_null_pool=True)
    )
    try:
        await imports.run_kb_imports(database, world.app.state.settings)
    finally:
        await database.dispose()


async def _job(
    world: World, org: Org, job_id: str, user: uuid.UUID | None = None
) -> dict[str, Any]:
    found = await world.call("GET", f"{BASE}/{job_id}", org, user or org.admin)
    assert found.status_code == 200, found.text
    return dict(found.json())


async def _checked(world: World, org: Org, content: bytes, **params: Any) -> dict[str, Any]:  # noqa: ANN401 - query parameters
    started = await _upload(world, org, content, **params)
    assert started.status_code == 201, started.text
    await _run_jobs(world)
    return await _job(world, org, started.json()["id"])


async def _run_for_real(world: World, org: Org, job: dict[str, Any]) -> dict[str, Any]:
    ran = await world.call(
        "POST", f"{BASE}/{job['id']}/run", org, org.admin, headers=_match(job["version"])
    )
    assert ran.status_code == 200, ran.text
    await _run_jobs(world)
    return await _job(world, org, job["id"])


async def _counts(world: World, org: Org) -> tuple[int, int, int]:
    rows = await world.sql(
        "SELECT (SELECT count(*) FROM kb_articles WHERE tenant_id = $1) AS articles,"
        " (SELECT count(*) FROM kb_article_versions WHERE tenant_id = $1) AS versions,"
        " (SELECT count(*) FROM kb_topics WHERE tenant_id = $1) AS topics",
        org.tenant,
    )
    return rows[0]["articles"], rows[0]["versions"], rows[0]["topics"]


def _csv(rows: list[str]) -> bytes:
    return (HEAD + "\n" + "\n".join(rows) + "\n").encode()


# --- AC1: a dry run saves nothing ---------------------------------------------------------------


async def test_ac1_a_500_row_dry_run_reports_each_row_and_saves_nothing(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    tag = uuid.uuid4().hex[:6]
    rows = [f"Article {i},Dry {tag} / Part {i % 5},<p>Body {i}</p>" for i in range(499)]
    rows.append(f",Dry {tag},<p>no title</p>")  # row 501: refused
    before = await _counts(world, a)
    job = await _checked(world, a, _csv(rows))
    assert job["status"] == "checked"
    assert job["dry_run"] is True
    assert (job["total"], job["processed"]) == (500, 500)
    assert (job["created_count"], job["updated_count"], job["failed_count"]) == (499, 0, 1)
    assert job["problems"] == [{"row": 501, "field": "title", "code": "required"}]
    assert len(job["results"]) == 499
    assert job["results"][0] == {"row": 2, "outcome": "created", "new_topics": 2}
    assert job["topics_planned"] == 6  # "Dry …" once and its five parts, each counted once
    assert job["topics_created"] == []
    assert await _counts(world, a) == before  # AC1: nothing saved
    # The real run makes them.
    done = await _run_for_real(world, a, job)
    assert done["status"] == "done"
    assert (done["created_count"], done["failed_count"]) == (499, 1)
    after = await _counts(world, a)
    assert after[0] == before[0] + 499
    assert after[2] == before[2] + 6


# --- AC2: sanitising ------------------------------------------------------------------------------


async def test_ac2_a_script_never_reaches_storage(world: World, files: FileServices) -> None:
    a = world.a
    del files
    title = f"Scripted {uuid.uuid4().hex[:6]}"
    body = '"<p>Safe</p><script>alert(1)</script><img src=x onerror=alert(2)>"'
    job = await _checked(world, a, _csv([f"{title},Sanitised,{body}"]))
    done = await _run_for_real(world, a, job)
    assert done["created_count"] == 1, done
    stored = await world.sql(
        "SELECT v.body_html FROM kb_article_versions v WHERE v.tenant_id = $1 AND v.title = $2",
        a.tenant,
        title,
    )
    assert len(stored) == 1
    assert "<script" not in stored[0]["body_html"]
    assert "alert(1)" not in stored[0]["body_html"]
    assert "onerror" not in stored[0]["body_html"]
    assert "<p>Safe</p>" in stored[0]["body_html"]


# --- AC3: missing topics are made and listed ----------------------------------------------------


async def test_ac3_missing_topics_are_created_under_existing_ones_and_listed(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    root_name = f"Existing {uuid.uuid4().hex[:6]}"
    root = await _topic(world, a, root_name, tech_all=False, tech_groups=[str(a.ga)])
    content = _csv(
        [
            f"One,{root_name.upper()} / New child / Leaf,<p>1</p>",
            f"Two,{root_name} / new CHILD,<p>2</p>",  # the topic the first row made
        ]
    )
    job = await _checked(world, a, content)
    assert job["topics_planned"] == 2
    assert [r["new_topics"] for r in job["results"]] == [2, 0]
    done = await _run_for_real(world, a, job)
    assert done["created_count"] == 2
    assert len(done["topics_created"]) == 2  # listed in the result (AC3)
    made = await world.sql(
        "SELECT id, parent_id, depth, tech_all, tech_groups FROM kb_topics"
        " WHERE tenant_id = $1 AND id = ANY($2::uuid[]) ORDER BY depth",
        a.tenant,
        [uuid.UUID(t) for t in done["topics_created"]],
    )
    assert str(made[0]["parent_id"]) == root["id"]
    assert [m["depth"] for m in made] == [2, 3]
    # The parent's audience is inherited.
    assert all(m["tech_all"] is False and list(m["tech_groups"]) == [a.ga] for m in made)


# --- AC4: the history ---------------------------------------------------------------------------


async def test_ac4_history_keeps_the_file_who_ran_it_and_the_results(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    job = await _checked(world, a, _csv([f"Kept {uuid.uuid4().hex[:6]},History,<p>x</p>"]))
    done = await _run_for_real(world, a, job)
    listed = await world.call("GET", BASE, a, a.admin)
    assert listed.status_code == 200, listed.text
    entry = next(j for j in listed.json() if j["id"] == done["id"])
    assert entry["created_by"] == str(a.admin)
    assert entry["file_name"] == "articles.csv"
    assert entry["file_id"] is not None
    assert (entry["status"], entry["created_count"]) == ("done", 1)
    # The file is kept (not cleared once read) and downloads through the files API.
    link = await world.call(
        "POST", f"/files/{entry['file_id']}/link", a, a.admin,
        json={"disposition": "attachment"}, headers=CONSOLE,
    )  # fmt: skip
    assert link.status_code == 200, link.text
    stored = await world.sql(
        "SELECT owner_type, owner_id FROM file_links WHERE tenant_id = $1 AND file_id = $2",
        a.tenant,
        uuid.UUID(entry["file_id"]),
    )
    assert (stored[0]["owner_type"], str(stored[0]["owner_id"])) == ("kb_import", done["id"])
    # A technician (no knowledge.import) can neither list nor download.
    assert problem(await world.call("GET", BASE, a, a.tech_a))[0] == 403
    refused = await world.call(
        "POST", f"/files/{entry['file_id']}/link", a, a.tech_a,
        json={"disposition": "attachment"}, headers=CONSOLE,
    )  # fmt: skip
    assert refused.status_code == 404


# --- publishing ---------------------------------------------------------------------------------


async def test_publishing_needs_approve_at_all_else_drafts(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    await world.call("GET", "/knowledge/settings", a, a.admin)  # made on first use
    await world.sql("UPDATE kb_settings SET self_approval = true WHERE tenant_id = $1", a.tenant)
    importer = await role(
        world, a, f"Importer {uuid.uuid4().hex[:4]}",
        [
            ("knowledge.import", "all"),
            ("knowledge.view", "all"),
            ("knowledge.create", "all"),
            ("knowledge.edit_own", "own"),
            ("knowledge.submit", "own"),
            ("knowledge.manage_topics", "all"),
            ("knowledge.approve", "group"),  # not `all`: imports stay drafts
        ],
    )  # fmt: skip
    granted = await world.call("PUT", f"/users/{a.tech_b}/roles/{importer}", a, a.admin)
    assert granted.status_code == 204, granted.text
    drafted = f"Drafted {uuid.uuid4().hex[:6]}"
    started = await _upload(
        world, a, _csv([f"{drafted},Publishing,<p>d</p>"]), user=a.tech_b, publish="true",
        dry_run="false",
    )  # fmt: skip
    assert started.status_code == 201, started.text
    assert started.json()["publish"] is False  # asked, not allowed
    await _run_jobs(world)
    assert (await _job(world, a, started.json()["id"], a.tech_b))["created_count"] == 1
    published = f"Published {uuid.uuid4().hex[:6]}"
    by_admin = await _upload(
        world, a, _csv([f"{published},Publishing,<p>p</p>"]), publish="true", dry_run="false"
    )
    assert by_admin.json()["publish"] is True
    await _run_jobs(world)
    statuses = await world.sql(
        "SELECT title, status FROM kb_article_versions WHERE tenant_id = $1"
        " AND title = ANY($2::text[])",
        a.tenant,
        [drafted, published],
    )
    assert {r["title"]: r["status"] for r in statuses} == {
        drafted: "draft",
        published: "published",
    }


async def test_an_update_by_display_id_changes_the_article_s_draft(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    title = f"Original {uuid.uuid4().hex[:6]}"
    first = await _upload(world, a, _csv([f"{title},Updates,<p>v1</p>"]), dry_run="false")
    await _run_jobs(world)
    assert (await _job(world, a, first.json()["id"]))["created_count"] == 1
    article = await world.sql(
        "SELECT a.display_id FROM kb_articles a JOIN kb_article_versions v ON v.article_id = a.id"
        " WHERE a.tenant_id = $1 AND v.title = $2",
        a.tenant,
        title,
    )
    display_id = article[0]["display_id"]
    content = (
        f"display_id,{HEAD}\n"
        f"{display_id},{title} v2,Updates,<p>v2</p>\n"
        "KB-999999,X,Updates,<p>x</p>\n"
    ).encode()
    update = await _upload(world, a, content, mode="create_update", dry_run="false")
    await _run_jobs(world)
    done = await _job(world, a, update.json()["id"])
    assert (done["updated_count"], done["failed_count"]) == (1, 1)
    assert done["problems"] == [{"row": 3, "field": "display_id", "code": "kb_import_no_match"}]
    # In create mode an ID is refused per row.
    refused = await _checked(world, a, content, mode="create")
    assert {p["code"] for p in refused["problems"]} == {"kb_import_update_not_allowed"}


# --- limits -------------------------------------------------------------------------------------


async def test_an_over_limit_file_or_row_count_is_refused(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    big = await _upload(world, a, b"x" * (5 * 1024 * 1024 + 1))
    assert problem(big) == (422, "kb_import_file_too_large")
    many = _csv([f"T{i},Rows,b" for i in range(10_001)])
    job = await _checked(world, a, many)
    assert (job["status"], job["failure"]) == ("failed", "too_many_rows")
    assert problem(await _upload(world, a, b"%PDF-1.4", name="a.pdf")) == (
        422,
        "kb_import_file_not_readable",
    )


async def test_an_oversized_cell_is_refused_but_100000_characters_pass(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    body = "x" * 99_993  # with <p></p>: 100,000 characters in the cell
    fits = await _checked(world, a, _csv([f"Long,Cells,<p>{body}</p>"]))
    assert (fits["status"], fits["created_count"]) == ("checked", 1)
    over = await _checked(world, a, _csv([f"Longer,Cells,<p>{body}x</p>"]))
    assert (over["status"], over["failure"], over["failure_detail"]) == (
        "failed",
        "cell_too_long",
        "2",
    )


# --- permission and isolation ---------------------------------------------------------------------


async def test_without_knowledge_import_every_route_is_403(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    assert problem(await _upload(world, a, _csv(["T,P,b"]), user=a.tech_a))[0] == 403
    assert problem(await world.call("GET", BASE, a, a.tech_a))[0] == 403
    job = await _checked(world, a, _csv(["T,Perm,b"]))
    assert problem(await world.call("GET", f"{BASE}/{job['id']}", a, a.tech_a))[0] == 403
    ran = await world.call(
        "POST", f"{BASE}/{job['id']}/run", a, a.tech_a, headers=_match(job["version"])
    )
    assert problem(ran)[0] == 403


async def test_kb_imports_are_isolated_by_rls_and_tenant_b_sees_nothing_of_a(
    world: World, files: FileServices
) -> None:
    a, b = world.a, world.b
    del files
    job = await _checked(world, a, _csv(["Isolated,Tenants,<p>a</p>"]))
    assert problem(await world.call("GET", f"{BASE}/{job['id']}", b, b.admin)) == (
        404,
        "kb_import_not_found",
    )
    assert all(j["id"] != job["id"] for j in (await world.call("GET", BASE, b, b.admin)).json())
    link = await world.call(
        "POST", f"/files/{job['file_id']}/link", b, b.admin,
        json={"disposition": "attachment"}, headers=CONSOLE,
    )  # fmt: skip
    assert link.status_code == 404
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM kb_imports")) == 0
        updated = await session.execute(text("UPDATE kb_imports SET status = 'failed'"))
        assert updated.rowcount == 0
        with pytest.raises(Exception, match="row-level security"):
            await session.execute(
                text(
                    "INSERT INTO kb_imports (id, tenant_id, mode, file_name, file_format)"
                    " VALUES (:id, :other, 'create', 'x.csv', 'csv')"
                ),
                {"id": uuid.uuid4(), "other": a.tenant},
            )
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert (
            await session.scalar(
                text("SELECT count(*) FROM file_links WHERE owner_type = 'kb_import'")
            )
            == 0
        )


# --- lane C's pre-review (2026-12-02): retention, the importer at run time, the dry run ---------


async def _importer(world: World, user: uuid.UUID) -> uuid.UUID:
    """Give `user` a role that may import (not approve); returns the role."""
    a = world.a
    made = await role(
        world, a, f"Importer {uuid.uuid4().hex[:4]}",
        [
            ("knowledge.import", "all"),
            ("knowledge.view", "all"),
            ("knowledge.create", "all"),
            ("knowledge.edit_own", "own"),
            ("knowledge.submit", "own"),
            ("knowledge.manage_topics", "all"),
        ],
    )  # fmt: skip
    granted = await world.call("PUT", f"/users/{user}/roles/{made}", a, a.admin)
    assert granted.status_code == 204, granted.text
    return made


async def test_a_deactivated_importer_is_refused_before_the_file_is_read(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    await _importer(world, a.tech_b)
    started = await _upload(world, a, _csv(["Inactive,Importer,<p>x</p>"]), user=a.tech_b)
    assert started.status_code == 201, started.text
    person = await world.call("GET", f"/users/{a.tech_b}", a, a.admin)
    left = await world.call(
        "POST", f"/users/{a.tech_b}/deactivate", a, a.admin,
        headers={"If-Match": person.headers["ETag"], **CONSOLE},
    )  # fmt: skip
    assert left.status_code == 200, left.text
    await _run_jobs(world)
    job = await _job(world, a, started.json()["id"])
    assert (job["status"], job["failure"]) == ("failed", "importer_inactive")
    assert (job["total"], job["processed"]) == (0, 0)  # refused before the file was read


async def test_an_importer_who_lost_the_right_is_refused_at_run_time(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    importer = await _importer(world, a.tech_c)
    title = f"Lost right {uuid.uuid4().hex[:6]}"
    started = await _upload(world, a, _csv([f"{title},Rights,<p>x</p>"]), user=a.tech_c)
    assert started.status_code == 201, started.text
    await _run_jobs(world)
    checked = await _job(world, a, started.json()["id"], a.tech_c)
    assert checked["status"] == "checked"
    ran = await world.call(
        "POST", f"{BASE}/{checked['id']}/run", a, a.tech_c, headers=_match(checked["version"])
    )
    assert ran.status_code == 200, ran.text
    # The right goes between the run being queued and the job reading the file.
    removed = await world.call("DELETE", f"/users/{a.tech_c}/roles/{importer}", a, a.admin)
    assert removed.status_code in {200, 204}, removed.text
    await _run_jobs(world)
    job = await _job(world, a, checked["id"])
    assert (job["status"], job["failure"]) == ("failed", "importer_not_allowed")
    made = await world.sql(
        "SELECT count(*) AS n FROM kb_article_versions WHERE tenant_id = $1 AND title = $2",
        a.tenant,
        title,
    )
    assert made[0]["n"] == 0


async def test_finished_imports_lose_their_file_after_90_days_and_keep_their_results(
    world: World, files: FileServices
) -> None:
    a = world.a
    old = await _checked(world, a, _csv([f"Old {uuid.uuid4().hex[:6]},Retention,<p>o</p>"]))
    recent = await _checked(world, a, _csv([f"New {uuid.uuid4().hex[:6]},Retention,<p>n</p>"]))
    assert old["status"] == recent["status"] == "checked"
    await world.sql(
        "UPDATE kb_imports SET checked_at = now() - interval '91 days'"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(old["id"]),
    )
    database = Database(
        create_engine(world.db.app_url, application_name="test", use_null_pool=True)
    )
    try:
        assert await imports.purge_old_files(database, files, a.tenant) == 1
        # Nothing else is due, and the next tick does nothing more.
        assert await imports.purge_old_files(database, files, a.tenant) == 0
    finally:
        await database.dispose()
    purged = await _job(world, a, old["id"])
    assert purged["file_id"] is None
    assert purged["file_purged_at"] is not None
    assert (purged["created_count"], purged["results"]) == (old["created_count"], old["results"])
    links = await world.sql(
        "SELECT count(*) AS n FROM file_links WHERE tenant_id = $1 AND file_id = $2",
        a.tenant,
        uuid.UUID(old["file_id"]),
    )
    assert links[0]["n"] == 0
    gone = await world.call(
        "POST", f"/files/{old['file_id']}/link", a, a.admin,
        json={"disposition": "attachment"}, headers=CONSOLE,
    )  # fmt: skip
    assert gone.status_code == 404
    assert problem(
        await world.call(
            "POST", f"{BASE}/{old['id']}/run", a, a.admin, headers=_match(purged["version"])
        )
    ) == (409, "kb_import_file_purged")
    kept = await _job(world, a, recent["id"])
    assert kept["file_id"] == recent["file_id"]
    assert kept["file_purged_at"] is None
    link = await world.call(
        "POST", f"/files/{recent['file_id']}/link", a, a.admin,
        json={"disposition": "attachment"}, headers=CONSOLE,
    )  # fmt: skip
    assert link.status_code == 200, link.text


async def test_a_dry_run_writes_no_article_events_and_problems_hold_no_values(
    world: World, files: FileServices
) -> None:
    a = world.a
    del files
    secret = f"value-{uuid.uuid4().hex}"
    events = (
        "SELECT count(*) AS n FROM outbox_events WHERE envelope->>'tenant_id' = $1"
        " AND envelope->>'event_type' IN"
        " ('knowledge.article.saved', 'knowledge.topic.saved', 'knowledge.article.workflow')"
    )
    before = await world.sql(events, str(a.tenant))
    content = (
        "title,topic_path,body_html,owner_email,review_on\n"
        f"Good {secret},Events {secret},<p>{secret}</p>,,\n"
        f"Bad,Events,<p>x</p>,{secret},\n"
        f"Bad date,Events,<p>x</p>,,{secret}\n"
    ).encode()
    job = await _checked(world, a, content)
    assert job["status"] == "checked"
    assert (job["created_count"], job["failed_count"]) == (1, 2)
    after = await world.sql(events, str(a.tenant))
    assert after[0]["n"] == before[0]["n"]  # rolled back with each row's savepoint
    assert {(p["field"], p["code"]) for p in job["problems"]} == {
        ("owner_email", "invalid_email"),
        ("review_on", "invalid_date"),
    }
    stored = await world.sql(
        "SELECT problems::text AS problems, results::text AS results FROM kb_imports"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(job["id"]),
    )
    assert secret not in stored[0]["problems"]
    assert secret not in stored[0]["results"]
    progress = await world.sql(
        "SELECT envelope::text AS envelope FROM outbox_events WHERE envelope->>'tenant_id' = $1"
        " AND envelope->>'event_type' = 'knowledge.import.progressed'",
        str(a.tenant),
    )
    assert progress
    assert all(secret not in row["envelope"] for row in progress)


async def test_a_read_only_tenant_s_queued_import_is_refused_and_another_tenant_s_runs(
    world: World, files: FileServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-201, ADR-055: queued jobs are refused while the licence is read-only (Refuse), with the
    labelled code; a writable tenant's import in the same run goes ahead."""
    from app.shared import tenants  # noqa: PLC0415 - patched for this test only

    del files
    a, b = world.a, world.b

    async def state(tenant: uuid.UUID, _session: object) -> tenants.WriteState:
        if tenant == a.tenant:
            return tenants.WriteState(writable=False, state="read_only", reason="suspended")
        return tenants.WriteState(writable=True, state="active")

    monkeypatch.setattr(tenants, "_write_state", [state])
    monkeypatch.setattr(tenants, "_last_seen", {})
    refused = await _upload(world, a, _csv([f"Paused {uuid.uuid4().hex[:6]},T,<p>x</p>"]))
    runs = await _upload(world, b, _csv([f"Runs {uuid.uuid4().hex[:6]},T,<p>x</p>"]))
    assert refused.status_code == 201, refused.text
    assert runs.status_code == 201, runs.text
    await _run_jobs(world)
    job = await _job(world, a, refused.json()["id"])
    assert (job["status"], job["failure"]) == ("failed", "read_only_mode")
    assert (await _job(world, b, runs.json()["id"]))["status"] == "checked"
