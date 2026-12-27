"""Email a report now (REQ-RPT-057). Test names cite parity file 09.

- AC1: emailing a report to a group sends each member their own result (their scope, their
  language), as a scheduled run does (REQ-RPT-053).
- AC2: each sent mail is in the mail log (`mail_messages`, REQ-NTF-028's log).
- The same rights as scheduling (`reports.schedule`) and outgoing mail; recipients are checked.

The incident world of test_reports_api.py; mail goes through the real mail foundation into
`mail_messages` and never reaches a server. The worker's half is called as the consumer does.
"""

import csv
import io
import json
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.config import Settings
from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.analytics.service.exports import Worker
from app.modules.analytics.service.schedules import send_email
from app.modules.identity_access import subject_for
from tests.db import test_report_schedules, test_reports_api
from tests.db.test_incidents_api import CONSOLE, Org, World
from tooling.db_testing import ThrowawayDatabase

pytestmark = test_report_schedules.pytestmark
world = test_reports_api.world
reports = test_reports_api.reports
mailing = test_report_schedules.mailing

OPEN = test_report_schedules.OPEN


def _body(org: Org, **extra: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    return {
        "report_ref": "builtin:incidents_open_by_priority",
        "time_zone": "Asia/Riyadh",
        "recipient_users": [str(org.tech_a)],
        "recipient_groups": [str(org.gb)],
        "format": "csv",
        "message": "For Monday's review",
        **extra,
    }


async def _send(world: World, migrated_db: ThrowawayDatabase, org: Org, settings: Settings) -> None:
    """What the consumers worker does with each requested email."""
    database = Database(
        create_engine(migrated_db.app_url, application_name="t", use_null_pool=True)
    )
    try:
        requested = await world.sql(
            "SELECT envelope->'payload' AS payload FROM outbox_events"
            " WHERE tenant_id = $1 AND event_type = 'analytics.report_email.requested'",
            org.tenant,
        )
        for row in requested:
            payload = json.loads(row["payload"])
            async with database.tenant_session(TenantContext(org.tenant)) as session:
                await send_email(
                    session,
                    org.tenant,
                    payload,
                    Worker(
                        reporting=database,
                        storage=None,
                        load_subject=subject_for,
                        render_pdf=None,
                        timeout_seconds=30,
                        max_rows=1000,
                        link_days=7,
                    ),
                    settings,
                )
    finally:
        await database.dispose()


async def test_req_rpt_057_without_the_right_or_with_unknown_recipients_it_is_refused(
    mailing: tuple[World, Settings],
) -> None:
    world, _settings = mailing
    a = world.a
    tech = await world.call("POST", "/reports/email", a, a.tech_a, json=_body(a), headers=CONSOLE)
    assert tech.status_code == 403  # reports.schedule is for administrators by default
    unknown = await world.call(
        "POST",
        "/reports/email",
        a,
        a.admin,
        json=_body(a, recipient_users=[str(uuid.uuid4())], recipient_groups=[]),
        headers=CONSOLE,
    )
    assert unknown.status_code == 422, unknown.text
    assert {e["code"] for e in unknown.json()["errors"]} == {"unknown_recipient"}


async def test_req_rpt_057_ac1_each_group_member_gets_their_own_result_and_ac2_it_is_logged(
    mailing: tuple[World, Settings], migrated_db: ThrowawayDatabase
) -> None:
    world, settings = mailing
    a = world.a
    await test_reports_api.seed(world)
    await world.sql("UPDATE users SET locale = 'ar' WHERE id = $1", a.tech_b)
    sent = await world.call("POST", "/reports/email", a, a.admin, json=_body(a), headers=CONSOLE)
    assert sent.status_code == 202, sent.text

    await _send(world, migrated_db, a, settings)

    mails = await world.sql(
        "SELECT m.recipients, m.language, m.text_body, a.content FROM mail_messages m"
        " JOIN mail_attachments a ON a.message_id = m.id"
        " WHERE m.tenant_id = $1 AND m.kind = 'report'",
        a.tenant,
    )
    by_person = {m["recipients"][0]: m for m in mails}
    emails = {
        r["id"]: r["email"]
        for r in await world.sql(
            "SELECT id, email FROM users WHERE id = ANY($1::uuid[])", [a.tech_a, a.tech_b, a.tech_c]
        )
    }
    # AC2: every mail is in the mail log, one per person (the user once, even if also in GB).
    assert set(by_person) == {emails[a.tech_a], emails[a.tech_b], emails[a.tech_c]}
    assert len(mails) == 3
    assert by_person[emails[a.tech_b]]["language"] == "ar"
    assert "For Monday's review" in by_person[emails[a.tech_a]]["text_body"]

    def total(content: bytes) -> str:
        rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"))))
        return rows[-1][1]  # the total row's count: the first measure after the grouping

    # AC1: each member's own result, built with their scope.
    for person in (a.tech_a, a.tech_b):
        visible = await test_reports_api.listed(world, a, person, OPEN)
        assert total(by_person[emails[person]]["content"]) == str(len(visible))


async def test_d201_a_read_only_tenant_sends_nothing_queued_before_the_switch(
    mailing: tuple[World, Settings],
    migrated_db: ThrowawayDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D-201 (ADR-055): an email requested while writable is refused once read-only, unsent."""
    world, settings = mailing
    a = world.a
    sent = await world.call("POST", "/reports/email", a, a.admin, json=_body(a), headers=CONSOLE)
    assert sent.status_code == 202, sent.text

    async def read_only(_tenant: uuid.UUID) -> SimpleNamespace:
        return SimpleNamespace(allows_writes=False)

    monkeypatch.setattr(licensing, "current_state", read_only)
    await _send(world, migrated_db, a, settings)
    mails = await world.sql(
        "SELECT count(*) AS n FROM mail_messages WHERE tenant_id = $1 AND kind = 'report'",
        a.tenant,
    )
    assert mails[0]["n"] == 0
