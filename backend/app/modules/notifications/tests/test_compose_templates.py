"""A tenant's own texts in compose() (WP-056 S1; REQ-NTF-011; lane B's rule 8 answer). Pure.

With no tenant texts the message is exactly what it was (every older test pins the shipped
path); with them, each part replaces its label, and the shared header and footer surround every
e-mail body (AC4). The texts reach only `values`: what this reader may see.
"""

import uuid
from collections.abc import Mapping
from zoneinfo import ZoneInfo

from app.modules.identity_access import NotifiablePerson
from app.modules.notifications.service.engine import Message, compose
from app.shared.notifications.ports import RecordAccess, RecordContext

RECORD = uuid.uuid4()
OFFERED = frozenset(
    {
        "record.link",
        "record.title",
        "record.status",
        "record.priority",
        "requester.name",
        "assignee.name",
        "actor.name",
        "change.from_status",
        "recipient.name",
    }
)


def _message(
    access: RecordAccess = RecordAccess.FULL, templates: Mapping[str, str] | None = None
) -> Message:
    return compose(
        "incident.status_changed",
        context=RecordContext(
            record_id=RECORD,
            display_id="INC-7",
            link=f"/incidents/{RECORD}",
            variables={"record.display_id": "INC-7", "record.title": "Mail is down"},
            public_variables={"record.display_id": "INC-7", "record.title": "Mail"},
            relatives={},
            conditions={},
        ),
        access=access,
        person=NotifiablePerson("Sam", "sam@acme.example", "en", None),
        language="en",
        zone=ZoneInfo("UTC"),
        origin=lambda _access: "https://acme.example/",
        offered=OFFERED,
        templates=templates,
    )


def test_no_tenant_texts_give_the_same_message_as_before() -> None:
    assert _message(templates=None) == _message(templates={})


def test_each_tenant_part_replaces_its_label_and_renders_the_readers_values() -> None:
    own = {
        "subject": "Update: {{ record.title }}",
        "body": "Hello {{ recipient.name }}, {{ record.title }} changed.",
        "in_app": "{{ record.title }} changed",
    }
    full = _message(templates=own)
    assert full.email.subject == "Update: Mail is down"
    assert full.email.body == "Hello Sam, Mail is down changed."
    assert full.in_app == "Mail is down changed"
    # A public reader gets the public value through the same template, never the full one.
    public = _message(RecordAccess.PUBLIC, templates=own)
    assert public.email.subject == "Update: Mail"
    assert "Mail is down" not in public.email.body


def test_a_part_left_out_keeps_the_shipped_label() -> None:
    shipped = _message()
    only_subject = _message(templates={"subject": "S: {{ record.title }}"})
    assert only_subject.email.body == shipped.email.body
    assert only_subject.in_app == shipped.in_app


def test_ac4_the_shared_header_and_footer_surround_every_e_mail_body() -> None:
    shipped = _message()
    framed = _message(templates={"header": "Acme IT", "footer": "Call 1234 for help."})
    assert framed.email.body == f"Acme IT\n\n{shipped.email.body}\n\nCall 1234 for help."
    assert framed.email.subject == shipped.email.subject
    assert framed.in_app == shipped.in_app  # the layout is the e-mail's only


def test_lane_b_a_tenant_text_that_fails_at_render_falls_back_to_the_shipped_one() -> None:
    """Never lose the notification: the shipped part goes, and compose says which fell back."""
    shipped = _message()
    broken = _message(
        templates={"in_app": "{{ 1 / 0 }}", "subject": "{{ record.title + 1 }}", "body": "x"}
    )
    assert broken.in_app == shipped.in_app
    assert broken.email == shipped.email
    assert broken.fallback_parts == ("in_app", "email")
    assert shipped.fallback_parts == ()
