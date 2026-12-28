"""The software licence expiry reminder as readers get it (WP-065 L6; lane A's three conditions).

Pure: the shipped templates through compose(), as the engine sends them. The event and its key
are unchanged (`software_licence.expiry_due`), so preferences and digests carry on; only the
variables' form changed: the expiry is a calendar day, the days left words with their plural.
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.modules.identity_access import NotifiablePerson
from app.modules.notifications.service.engine import Message, compose
from app.shared.labels import FSI, PDI
from app.shared.mail import Language
from app.shared.notifications.ports import (
    LabelRef,
    RecordAccess,
    RecordContext,
    VariableValue,
    days_value,
)

EXPIRY_DUE = "software_licence.expiry_due"  # the same notification type and key as before
RECORD = uuid.uuid4()
# A licence ending on 1 Feb 2027, written in the database as that day. Read as an instant (its
# midnight UTC, give or take), it is the evening of 31 Jan in New York and the morning of 1 Feb
# in Karachi: a day that went through a zone would read differently for each.
EXPIRES = date(2027, 2, 1)
NEAR_MIDNIGHT_UTC = datetime(2027, 2, 1, 0, 15, tzinfo=UTC)


def _plain(text: str) -> str:
    return text.replace(FSI, "").replace(PDI, "")


def _message(
    variables: Mapping[str, VariableValue],
    *,
    language: Language = "en",
    zone: str = "UTC",
    templates: Mapping[str, str] | None = None,
) -> Message:
    return compose(
        EXPIRY_DUE,
        context=RecordContext(
            record_id=RECORD,
            display_id="SWL-4",
            link=f"/software?tab=licences&licence={RECORD}",
            variables={"record.display_id": "SWL-4", "record.title": "Office", **variables},
            public_variables={},
            relatives={},
            conditions={},
        ),
        access=RecordAccess.FULL,
        person=NotifiablePerson("Sam", "sam@acme.example", language, zone),
        language=language,
        zone=ZoneInfo(zone),
        origin=lambda _access: "https://acme.example/",
        offered=frozenset(
            {
                "software_licence.expires_on",
                "software_licence.days_left",
                "software_licence.days_left_text",
            }
        ),
        templates=templates,
    )


@pytest.mark.parametrize("zone", ["Asia/Karachi", "America/New_York"])
@pytest.mark.parametrize(
    ("language", "day"),
    [("en", "1 Feb 2027"), ("ar", "1 فبراير 2027"), ("ur", "1 فروری 2027")],
)
def test_the_expiry_day_is_the_same_calendar_day_in_every_zone(
    zone: str, language: Language, day: str
) -> None:
    # The two zones read the instant near midnight UTC on different days...
    assert NEAR_MIDNIGHT_UTC.astimezone(ZoneInfo("Asia/Karachi")).date() == date(2027, 2, 1)
    assert NEAR_MIDNIGHT_UTC.astimezone(ZoneInfo("America/New_York")).date() == date(2027, 1, 31)
    # ...yet the licence's day reads the same for both: it is never moved by a zone.
    message = _message(
        {"software_licence.expires_on": EXPIRES, "software_licence.days_left_text": days_value(7)},
        language=language,
        zone=zone,
    )
    assert day in _plain(message.email.body)


@pytest.mark.parametrize(
    ("language", "count", "in_app"),
    [
        ("en", 1, "Licence expires in 1 day: Office"),
        ("en", 30, "Licence expires in 30 days: Office"),
        ("ar", 1, "ينتهي الترخيص بعد يوم واحد: Office"),
        ("ar", 7, "ينتهي الترخيص بعد 7 أيام: Office"),
        ("ar", 30, "ينتهي الترخيص بعد 30 يومًا: Office"),
        ("ur", 1, "لائسنس 1 دن میں ختم: Office"),
        ("ur", 60, "لائسنس 60 دن میں ختم: Office"),
    ],
)
def test_the_days_left_agree_with_the_number(language: Language, count: int, in_app: str) -> None:
    message = _message(
        {
            "software_licence.expires_on": EXPIRES,
            "software_licence.days_left_text": days_value(count),
        },
        language=language,
    )
    assert _plain(message.in_app) == in_app


def test_a_tenants_template_on_days_left_reads_as_before() -> None:
    """`days_left` keeps its per-lead-time words; a template written on it is unchanged."""
    values: dict[str, VariableValue] = {  # as the licence source builds them
        "software_licence.expires_on": EXPIRES,
        "software_licence.days_left": LabelRef("notice.software_licence.days_7"),
        "software_licence.days_left_text": days_value(7),
    }
    own = {"in_app": "Ends in {{ software_licence.days_left }}"}
    assert _message(values, templates=own).in_app == "Ends in 7 days"
    assert _plain(_message(values, language="ar", templates=own).in_app) == "Ends in 7 أيام"


def test_a_day_in_the_old_string_shape_still_renders() -> None:
    """A value written as ISO text (the form before the switch) is shown, never a failed send."""
    message = _message(
        {
            "software_licence.expires_on": "2027-02-01",
            "software_licence.days_left_text": days_value(7),
        }
    )
    assert "expires on 2027-02-01, in 7 days." in message.email.body
    assert message.fallback_parts == ()
