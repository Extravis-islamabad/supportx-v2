"""Northwind Islamic Bank's seed data (D-242): invented, demo-ready, and never the demo's own.

Haider 12-21: an invented bank (nothing resembling a real bank or real people), no "QA-" or
random-word test text, people with their job on their profile, realistic PKR amounts, and the
demo's first order and receipt (PO-2027-0001, RCV-1) left to the demo.
"""

import inspect
import re
from datetime import date, timedelta
from pathlib import Path

from app.modules.procurement.domain import contracts as rules
from tooling import showcase_bank as bank
from tooling import showcase_seed as seed

TOOLING = Path(__file__).resolve().parents[1] / "tooling"
# Real banks and places a viewer could read as one (Haider 12-21), checked as whole words.
REAL = (
    "DIB",
    "DIBPL",
    "Dubai",
    "Noor",
    "Meezan",
    "Alfalah",
    "Zitouna",
    "Habib",
    "Faysal",
    "Askari",
    "Emirates",
    "Al Rajhi",
    "Islami",
)


def _bank_text() -> str:
    """Every string the bank's profile and data module put on screen."""
    texts: list[str] = [bank.HEAD_OFFICE, bank.STORE, bank.DOMAIN]
    texts += [name for name, _ in bank.SITES] + [name for name, _ in bank.GROUPS]
    texts += [r.name + " " + r.description for r in bank.BANK_ROLES]
    texts += [" ".join(c) for c in bank.COST_CENTRES]
    texts += [bank.LAPTOP.name, bank.OFFICE.name] + [c.name for c in bank.CONTRACTS]
    profile = seed.BANK
    texts += [profile.org_description, *list(profile.sign_in_titles.values())]
    texts += [f"{p.first_name} {p.last_name} {p.email}" for p in profile.sign_ins]
    texts += [d for d, _, _ in profile.departments]
    return "\n".join(texts)


def test_the_bank_is_invented_and_has_no_test_text() -> None:
    text = _bank_text()
    for word in REAL:
        assert not re.search(rf"\b{re.escape(word)}\b", text), word
    assert "QA-" not in text
    assert "lorem" not in text.lower()
    # The e2e suite's random-word subjects end in a long run of hex or digits.
    assert not re.search(r"\b[0-9a-f]{8,}\b", text)
    # The one bank name in its text is its own invented one.
    assert seed.BANK.name == "Northwind Islamic Bank"


def test_every_person_has_their_job_on_their_profile_never_as_a_name() -> None:
    profile = seed.BANK
    roles = ("buyer", "approver", "storekeeper", "manager", "finance", "admin")
    for person in profile.sign_ins:
        assert profile.sign_in_titles.get(person.email), person.email
        assert person.first_name.lower() not in roles
        assert person.last_name.lower() not in roles
        assert person.email.endswith("@northwind-bank.test")
    assert {p.email for p in profile.sign_ins} == set(profile.sign_in_places)


def test_the_bank_has_its_own_ids_and_keys() -> None:
    assert seed.BANK.tenant_id != seed.SHOWCASE.tenant_id
    assert seed.BANK.keys != seed.SHOWCASE.keys
    assert seed.BANK.key("site", bank.HEAD_OFFICE) != seed.SHOWCASE.key("site", bank.HEAD_OFFICE)
    assert seed.BANK.password_env != seed.SHOWCASE.password_env
    assert seed.BANK.totp_key_env != seed.SHOWCASE.totp_key_env


def test_the_seed_never_makes_the_demos_order_or_receipt() -> None:
    """PO-2027-0001 and RCV-1 belong to the live demo: no purchase order or receipt is made."""
    source = inspect.getsource(bank)
    assert "/purchase-orders" not in source
    assert "/receipts" not in source
    # PURCHASING would add the showcase's contracts; the bank's run only its own steps.
    assert seed.Step.PURCHASING not in seed.BANK.steps
    assert seed.BANK.steps == frozenset({seed.Step.PO_NUMBERING, seed.Step.BANK})


def test_the_storekeeper_receives_but_never_approves() -> None:
    """Lane B 12-21: view + receive only; approvers come from the limit bands, never this role."""
    assert set(bank.STOREKEEPER.rights) == {"purchase_orders.view", "purchase_orders.receive"}
    assert not any("approve" in right for role in bank.BANK_ROLES for right in role.rights)


def test_amounts_are_pkr_and_realistic() -> None:
    assert 100_000 <= float(bank.LAPTOP.price) <= 1_000_000  # a business laptop in PKR
    assert 10_000 <= float(bank.OFFICE.cost) <= 200_000  # one Office seat in PKR
    for contract in bank.CONTRACTS:
        assert 1_000_000 <= float(contract.cost) <= 100_000_000, contract.name


def test_the_dell_reminder_is_sent_once_on_3_jan_and_nothing_else_before_the_demo() -> None:
    """The coordinator 12-21: the contract manager's ONE notification on 8 Jan is the Dell renewal
    reminder, seen in the rehearsal (3-5 Jan) and sent before the 6 Jan freeze. The hourly sweep
    applies `due_reminders`; checked here day by day from the earliest seed day to the demo."""
    dell_ends = bank.DELL_TERM[1]
    sent: dict[date, int] = {}
    already: frozenset[int] = frozenset()
    day = date(2026, 12, 21)  # the earliest the seed can run on the stack
    while day <= date(2027, 1, 8):
        due = rules.due_reminders(list(bank.DELL_REMINDER_DAYS), dell_ends, day, already)
        if due.send is not None:
            sent[day] = due.send
            already |= {due.send, *due.passed}
        day += timedelta(days=1)
    assert sent == {date(2027, 1, 3): 30}
    # The Microsoft agreement (default lead times, renewing ~165 days after a 21-27 Dec seed)
    # sends nothing before the demo either.
    microsoft = next(c for c in bank.CONTRACTS if c.vendor == "Microsoft")
    for seeded in (date(2026, 12, 21), date(2026, 12, 27)):
        ends = seeded + timedelta(days=microsoft.ends_in_days)
        assert rules.due_reminders(None, ends, date(2027, 1, 8), frozenset()).send is None
