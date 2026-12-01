"""A request's answers in its notices (WP-047b S2b; REQ-CAT-010 AC2; lane B's condition 6).

`service_request.answers` reaches the requester and the approval's approver only, never anyone
else a rule adds; only the requester's own questions (default deny); a repeating-rows answer
is a table inside its cell; files are left out.
"""

import uuid
from typing import Any

from tests.db.test_incidents_api import CONSOLE, World, world  # noqa: F401 - fixture
from tests.db.test_service_requests_api import an_item, raise_request

TABLE_Q = {
    "key": "people",
    "label": {"en": "People", "ar": "الأشخاص"},
    "kind": "table",
    "max_rows": 5,
    "columns": [
        {"key": "name", "label": {"en": "Name"}, "kind": "text", "required": True},
        {
            "key": "level",
            "label": {"en": "Access"},
            "kind": "choice",
            "options": ["read", "write"],
            "option_labels": {"read": {"en": "Read only"}, "write": {"en": "Read and write"}},
        },
    ],
}
STAFF_Q = {
    "key": "cost_code",
    "label": {"en": "Cost code"},
    "kind": "text",
    "shown_to": ["technician"],
}


async def test_answers_reach_the_requester_as_a_table_and_nobody_else(
    world: World,  # noqa: F811
    app_db: Any,  # noqa: ANN401 - the app's Database fixture
) -> None:
    from app.core.tenancy import TenantContext  # noqa: PLC0415
    from app.modules.work_items.service.answer_table import ANSWERS  # noqa: PLC0415
    from app.modules.work_items.service.request_notifications import (  # noqa: PLC0415
        RECEIVED,
        REJECTED,
        ServiceRequestNotifications,
    )
    from app.shared.notifications.ports import (  # noqa: PLC0415
        LabelRef,
        Localised,
        RecordContext,
        TableValue,
    )

    a = world.a
    item = await an_item(world, a, questions=[TABLE_Q, STAFF_Q])
    made = await raise_request(
        world,
        a,
        a.admin,
        catalog_item_id=item["id"],
        answers={"people": [{"name": "Sara", "level": "write"}, {"name": "<b>Ali</b>"}]},
        on_behalf_of_id=str(a.requester),
        group_id=str(a.ga),
    )
    assert made.status_code == 201, made.text
    record_id = uuid.UUID(made.json()["id"])
    # The technician's answer, as staff would add it later (never in the requester's notice).
    await world.sql(
        'UPDATE work_items SET answers = answers || \'{"cost_code": "CC-9"}\'::jsonb'
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        record_id,
    )
    source = ServiceRequestNotifications()

    async def heard(user: uuid.UUID, event: str) -> object:
        context = RecordContext(
            record_id=record_id,
            display_id=made.json()["display_id"],
            link="/",
            variables={},
            public_variables={},
            relatives={},
            conditions={},
            event_code=event,
        )
        async with app_db.tenant_session(TenantContext(a.tenant)) as session:
            access = await source.access(session, user, record_id)
            own = await source.recipient_variables(session, context, user, access)
        return own.get(ANSWERS)

    table = await heard(a.requester, RECEIVED)
    assert isinstance(table, TableValue)
    assert table.columns == (
        LabelRef("notification.answers.question"),
        LabelRef("notification.answers.answer"),
    )
    assert len(table.rows) == 1  # the staff question is never there
    label, inner = table.rows[0]
    assert label == Localised({"en": "People", "ar": "الأشخاص"})
    assert isinstance(inner, TableValue)
    assert inner.rows == (
        ("Sara", Localised({"en": "Read and write"})),
        ("<b>Ali</b>", None),  # escaped when laid out, never here
    )
    assert "CC-9" not in repr(table)
    # Anyone else on the notice (a technician a rule adds) gets nothing.
    assert await heard(a.tech_a, RECEIVED) is None
    # A notice that does not offer the variable gives it to nobody, the requester included.
    assert await heard(a.requester, REJECTED) is None
