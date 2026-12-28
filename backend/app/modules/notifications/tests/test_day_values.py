"""Calendar days and day counts in notifications (lane B's 12-24 notes). Pure: no database.

- A `date` variable is a calendar day: never moved by the reader's zone, written out in their
  language in e-mail (D-155), in their own numeric form in their in-app text when they picked one.
- A count-aware `LabelRef` picks the plural form ("1 day", "3 أيام", "11 يومًا").
- Older values (an ISO string, a count as text) still render: nothing stored or queued breaks.
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.modules.identity_access import NotifiablePerson
from app.modules.notifications.service.engine import Message, compose, localise
from app.shared.labels import FSI, PDI
from app.shared.labels.dates import day_text
from app.shared.mail import Language
from app.shared.notifications.ports import (
    DAYS_LABEL,
    TODAY_LABEL,
    LabelRef,
    RecordAccess,
    RecordContext,
    VariableValue,
    days_value,
)

UTC_ZONE = ZoneInfo("UTC")
DAY = date(2026, 12, 31)
RECORD = uuid.uuid4()
MISSING = "⁤"  # the preview's mark (preview.MISSING)


def _plain(text: str | None) -> str:
    """Without directional isolates: the words, as the reader sees them."""
    return (text or "").replace(FSI, "").replace(PDI, "")


# --- the day itself ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "written"),
    [("en", "31 Dec 2026"), ("ar", "31 ديسمبر 2026"), ("ur", "31 دسمبر 2026")],
)
def test_a_day_is_written_out_in_each_language_by_default(language: Language, written: str) -> None:
    assert day_text(DAY, language) == written
    assert localise(DAY, language, UTC_ZONE) == written


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
@pytest.mark.parametrize(
    ("date_format", "numeric"),
    [
        ("dd/mm/yyyy", "31/12/2026"),
        ("mm/dd/yyyy", "12/31/2026"),
        ("yyyy-mm-dd", "2026-12-31"),
        ("dd.mm.yyyy", "31.12.2026"),
    ],
)
def test_a_picked_numeric_form_is_followed_in_every_language(
    language: Language, date_format: str, numeric: str
) -> None:
    assert localise(DAY, language, UTC_ZONE, date_format) == numeric


def test_an_unknown_form_falls_back_to_the_written_out_day() -> None:
    assert localise(DAY, "en", UTC_ZONE, "yy/m/d") == "31 Dec 2026"


@pytest.mark.parametrize("zone", ["Asia/Karachi", "America/New_York", "Pacific/Kiritimati"])
def test_a_day_never_moves_with_the_readers_zone(zone: str) -> None:
    assert localise(DAY, "en", ZoneInfo(zone)) == "31 Dec 2026"


def test_an_instant_still_moves_with_the_readers_zone() -> None:
    late = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)
    assert localise(late, "en", ZoneInfo("Asia/Karachi")) == "2027-01-01 04:30"


# --- day counts -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("language", "count", "words"),
    [
        ("en", 0, "today"),
        ("en", 1, "in 1 day"),
        ("en", 2, "in 2 days"),
        ("en", 3, "in 3 days"),
        ("en", 11, "in 11 days"),
        ("ar", 0, "اليوم"),
        ("ar", 1, "بعد يوم واحد"),
        ("ar", 2, "بعد يومين"),
        ("ar", 3, "بعد 3 أيام"),
        ("ar", 10, "بعد 10 أيام"),
        ("ar", 11, "بعد 11 يومًا"),
        ("ar", 100, "بعد 100 يوم"),
        ("ur", 0, "آج"),
        ("ur", 1, "1 دن میں"),
        ("ur", 2, "2 دن میں"),
        ("ur", 3, "3 دن میں"),
        ("ur", 11, "11 دن میں"),
    ],
)
def test_a_count_picks_the_plural_form(language: Language, count: int, words: str) -> None:
    assert _plain(localise(days_value(count), language, UTC_ZONE)) == words


def test_a_label_with_no_count_reads_as_before() -> None:
    assert LabelRef("notification.open").count is None
    assert localise(LabelRef("notification.table_rows", count=1), "en", UTC_ZONE) == "1 row"


@pytest.mark.parametrize(
    ("days", "value"),
    [
        (7, LabelRef(DAYS_LABEL, count=7)),
        ("7", LabelRef(DAYS_LABEL, count=7)),  # an older payload's count as text
        (0, LabelRef(TODAY_LABEL)),  # due today (or a late sweep): "today", never "in 0 days"
        ("0", LabelRef(TODAY_LABEL)),
        (None, None),
        ("", None),
        ("soon", "soon"),
        ("--3", "--3"),  # not a number: shown as it is, never a crash
    ],
)
def test_days_value_reads_older_payloads_too(days: object, value: VariableValue) -> None:
    assert days_value(days) == value


# --- the shipped templates, end to end ----------------------------------------------------------


def _message(
    code: str,
    variables: Mapping[str, VariableValue],
    *,
    language: Language = "en",
    zone: str = "UTC",
    date_format: str | None = None,
    templates: Mapping[str, str] | None = None,
    missing: str | None = None,
) -> Message:
    return compose(
        code,
        context=RecordContext(
            record_id=RECORD,
            display_id="CON-3",
            link=f"/assets/contracts/{RECORD}",
            variables={"record.display_id": "CON-3", "record.title": "Printers", **variables},
            public_variables={},
            relatives={},
            conditions={},
        ),
        access=RecordAccess.FULL,
        person=NotifiablePerson("Sam", "sam@acme.example", language, zone, date_format),
        language=language,
        zone=ZoneInfo(zone),
        origin=lambda _access: "https://acme.example/",
        offered=frozenset(variables),
        templates=templates,
        missing=missing,
    )


RENEWAL = "contract.renewal_due"
INVOICE = "purchase_order.invoice_due"


def test_the_contract_reminder_says_one_day_and_the_written_out_end_date() -> None:
    message = _message(
        RENEWAL,
        {
            "contract.vendor": "Acme",
            "contract.ends_on": DAY,
            "contract.days_left_text": days_value(1),
        },
        zone="America/New_York",
    )
    assert message.email.subject == "Renewal due in 1 day: CON-3 Printers"
    assert "ends on 31 Dec 2026, in 1 day." in message.email.body
    assert message.in_app == "Renewal due in 1 day: Printers"


@pytest.mark.parametrize(
    ("language", "count", "words"),
    [("ar", 3, "بعد 3 أيام"), ("ar", 11, "بعد 11 يومًا"), ("ar", 2, "بعد يومين")],
)
def test_the_contract_reminder_agrees_with_the_number_in_arabic(
    language: Language, count: int, words: str
) -> None:
    message = _message(
        RENEWAL,
        {"contract.ends_on": DAY, "contract.days_left_text": days_value(count)},
        language=language,
    )
    assert words in _plain(message.email.subject)
    assert "31 ديسمبر 2026" in _plain(message.email.body)
    assert "يومًا يومًا" not in _plain(message.email.body)


@pytest.mark.parametrize(
    ("language", "days", "in_app"),
    [
        ("en", 0, "Renewal due today: Printers"),
        ("en", 7, "Renewal due in 7 days: Printers"),
        ("en", 30, "Renewal due in 30 days: Printers"),
        ("ar", 0, "التجديد اليوم: Printers"),
        ("ar", 7, "التجديد بعد 7 أيام: Printers"),
        ("ar", 30, "التجديد بعد 30 يومًا: Printers"),
        ("ur", 0, "تجدید آج: Printers"),
        ("ur", 7, "تجدید 7 دن میں: Printers"),
        ("ur", 30, "تجدید 30 دن میں: Printers"),
    ],
)
def test_the_contract_reminder_reads_right_in_every_language(
    language: Language, days: int, in_app: str
) -> None:
    message = _message(
        RENEWAL,
        {"contract.ends_on": DAY, "contract.days_left_text": days_value(days)},
        language=language,
    )
    assert _plain(message.in_app) == in_app


def test_the_contract_reminder_in_urdu() -> None:
    message = _message(
        RENEWAL, {"contract.ends_on": DAY, "contract.days_left_text": days_value(1)}, language="ur"
    )
    assert _plain(message.in_app).startswith("تجدید 1 دن میں:")
    assert "31 دسمبر 2026" in _plain(message.email.body)
    assert "دن دن" not in _plain(message.email.body)


@pytest.mark.parametrize(
    ("language", "days", "in_app"),
    [
        ("en", 0, "Invoice 77 due today"),
        ("en", 1, "Invoice 77 due in 1 day"),
        ("en", 2, "Invoice 77 due in 2 days"),
        ("en", 3, "Invoice 77 due in 3 days"),
        ("en", 11, "Invoice 77 due in 11 days"),
        ("ar", 0, "الفاتورة 77 مستحقة اليوم"),
        ("ar", 1, "الفاتورة 77 مستحقة بعد يوم واحد"),
        ("ar", 2, "الفاتورة 77 مستحقة بعد يومين"),
        ("ar", 3, "الفاتورة 77 مستحقة بعد 3 أيام"),
        ("ar", 11, "الفاتورة 77 مستحقة بعد 11 يومًا"),
        ("ur", 0, "انوائس 77 کی ادائیگی آج"),
        ("ur", 1, "انوائس 77 کی ادائیگی 1 دن میں"),
        ("ur", 2, "انوائس 77 کی ادائیگی 2 دن میں"),
        ("ur", 3, "انوائس 77 کی ادائیگی 3 دن میں"),
        ("ur", 11, "انوائس 77 کی ادائیگی 11 دن میں"),
    ],
)
def test_the_invoice_reminder_says_the_days_and_the_due_day(
    language: Language, days: int, in_app: str
) -> None:
    message = _message(
        INVOICE,
        {
            "invoice.number": "77",
            "invoice.due_on": DAY,
            "invoice.days_left": str(days),
            "invoice.days_left_text": days_value(days),
        },
        language=language,
        zone="Asia/Karachi",
    )
    assert _plain(message.in_app) == in_app
    assert day_text(DAY, language) in _plain(message.email.body)


def test_e_mail_stays_written_out_and_in_app_follows_the_readers_own_form() -> None:
    """D-155: a numeric form only on the reader's own screens; e-mail is shared."""
    values: dict[str, VariableValue] = {
        "invoice.number": "77",
        "invoice.due_on": DAY,
        "invoice.days_left_text": days_value(3),
    }
    own = {"in_app": "Due {{ invoice.due_on }}", "subject": "Due {{ invoice.due_on }}"}
    numeric = _message(INVOICE, values, date_format="mm/dd/yyyy", templates=own)
    assert numeric.in_app == "Due 12/31/2026"
    assert numeric.email.subject == "Due 31 Dec 2026"
    written = _message(INVOICE, values, templates=own)
    assert written.in_app == "Due 31 Dec 2026"


def test_a_preview_renders_the_day_as_a_send_does() -> None:
    """The admin preview is compose() with the missing mark: the same words for the day."""
    values: dict[str, VariableValue] = {"contract.ends_on": DAY, "contract.days_left_text": None}
    preview = _message(RENEWAL, values, missing=MISSING)
    sent = _message(RENEWAL, values)
    assert "31 Dec 2026" in preview.email.body
    assert "31 Dec 2026" in sent.email.body
    assert f"{MISSING}contract.days_left_text{MISSING}" in preview.email.body


def test_older_string_values_still_render() -> None:
    """A stored or queued value in the old shape (ISO day, count as text) never fails a send."""
    message = _message(
        RENEWAL,
        {"contract.ends_on": "2026-12-31", "contract.days_left_text": days_value("30")},
    )
    assert "ends on 2026-12-31, in 30 days." in message.email.body


@pytest.mark.parametrize(("days", "words"), [(1, "in 1 day"), (30, "in 30 days")])
def test_a_tenants_template_keeps_the_bare_number_and_the_shipped_one_the_words(
    days: int, words: str
) -> None:
    """`days_left` stays the bare number (as on main): a tenant's "{{ … }} days" never doubles."""
    values: dict[str, VariableValue] = {  # as the contract source builds them
        "contract.ends_on": DAY,
        "contract.days_left": str(days),
        "contract.days_left_text": days_value(days),
    }
    old = _message(RENEWAL, values, templates={"in_app": "in {{ contract.days_left }} days"})
    assert old.in_app == f"in {days} days"
    assert old.fallback_parts == ()
    shipped = _message(RENEWAL, values)
    assert f"{words}." in shipped.email.body
    assert "days days" not in shipped.email.body
