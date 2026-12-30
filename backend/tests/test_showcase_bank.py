"""Northwind Islamic Bank's seed data (D-242): invented, demo-ready, and never the demo's own.

Haider 12-21: an invented bank (nothing resembling a real bank or real people), no "QA-" or
random-word test text, people with their job on their profile, realistic PKR amounts, and the
demo's first order and receipt (PO-2027-0001, RCV-1) left to the demo.
"""

import asyncio
import inspect
import itertools
import re
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.modules.procurement.domain import contracts as rules
from tooling import showcase_bank as bank
from tooling import showcase_branding as branding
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
    # Haider 12-25: the brand's texts too (the logo's words, the product and portal names).
    texts += [branding.LOGO_TEXT, *branding.NAMES.values()]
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
    assert seed.BANK.steps == frozenset(
        {seed.Step.PO_NUMBERING, seed.Step.BANK, seed.Step.BRANDING}
    )


def test_the_storekeeper_receives_but_never_approves() -> None:
    """Lane B 12-21: view + receive; approvers come from the limit bands, never this role.

    Haider 12-27: with no technician role, the sites, assets and licences a receipt shows come
    from this role too; nothing to approve and no money. Haider 12-30 (D1): the order's contract
    named (read only, never its costs).
    """
    assert set(bank.STOREKEEPER.rights) == {
        "purchase_orders.view",
        "purchase_orders.receive",
        "sites.view",
        "assets.view",
        "software.view",
        "contracts.view",
    }
    assert not {
        "purchase_orders.view_costs",
        "assets.view_financials",
        "contracts.view_costs",
    } & set(bank.STOREKEEPER.rights)


def test_finance_sees_the_orders_site_and_contract() -> None:
    """Haider 12-30 (D1): stage 2 names the order's delivery site and contract, read only."""
    assert set(bank.FINANCE_EXTRA) == {"sites.view", "contracts.view"}
    assert not any("approve" in right for role in bank.BANK_ROLES for right in role.rights)


def test_the_approver_can_open_what_she_approves() -> None:
    """Lane B 12-22: her inbox card opens the order (view), with its line prices (view_costs)."""
    assert set(bank.PURCHASE_APPROVER.rights) == {
        "purchase_orders.view",
        "purchase_orders.view_costs",
    }
    assert seed.BANK.purchasing_people[bank.PURCHASE_APPROVER.name] == seed.BANK_APPROVER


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


def test_the_approval_bands_cover_every_pkr_total_once() -> None:
    """Demo step 2: from 0 with no gap or overlap, and open at the top (WP-065 B2)."""
    bands = bank.APPROVAL_BANDS
    assert bands[0].min_total == "0.00"
    assert bands[-1].max_total is None
    for lower, upper in itertools.pairwise(bands):
        assert lower.max_total == upper.min_total
    # Only the Head of IT and finance approve: never the buyer or the storekeeper.
    assert {job for band in bands for job in band.stages} == {"approver", "finance"}
    # A small order needs the Head of IT; the demo's (several laptops) needs finance too.
    assert bands[0].stages == ("approver",)
    assert bands[-1].stages == ("approver", "finance")
    assert 3 * Decimal(bank.LAPTOP.price) >= Decimal(bands[-1].min_total)


class _FakeAdmin:
    """The seed's Api helper, answering the approval-limit list and recording the POSTs."""

    def __init__(self, existing: list[dict[str, Any]]) -> None:
        self.existing = existing
        self.posts: list[tuple[object, str | None]] = []

    async def call(
        self, method: str, path: str, *, json: object = None, idempotency: str | None = None
    ) -> dict[str, Any]:
        assert path == "/api/v1/procurement/approval-limits"
        if method == "GET":
            return {"items": self.existing, "people": {}}
        assert method == "POST"
        self.posts.append((json, idempotency))
        return {"id": str(uuid.uuid4())}


PEOPLE = {"approver": uuid.uuid4(), "finance": uuid.uuid4()}


def test_the_bands_are_made_once_with_named_people() -> None:
    admin = _FakeAdmin([])
    made = asyncio.run(bank.ensure_approval_limits(admin, seed.BANK.key, PEOPLE))
    assert len(made) == len(admin.posts) == 2
    (small, key_small), (large, key_large) = admin.posts
    approver = {"kind": "person", "id": str(PEOPLE["approver"])}
    finance = {"kind": "person", "id": str(PEOPLE["finance"])}
    assert small == {
        "currency": "PKR",
        "min_total": "0.00",
        "max_total": "500000.00",
        "stages": [{"approvers": [approver], "rule": "any"}],
    }
    assert isinstance(large, dict)
    assert large["max_total"] is None
    assert large["stages"] == [
        {"approvers": [approver], "rule": "any"},
        {"approvers": [finance], "rule": "any"},
    ]
    assert key_small is not None
    assert key_large is not None
    assert key_small != key_large


def test_a_run_that_stopped_half_way_adds_the_rest() -> None:
    """Lane B: the first band made, the second POST failed; the next run adds only the second."""
    admin = _FakeAdmin([{"currency": "PKR", "min_total": "0", "max_total": "500000"}])
    made = asyncio.run(bank.ensure_approval_limits(admin, seed.BANK.key, PEOPLE))
    assert len(made) == len(admin.posts) == 1
    body = admin.posts[0][0]
    assert isinstance(body, dict)
    assert (body["min_total"], body["max_total"]) == ("500000.00", None)
    # Both there: nothing more.
    both = _FakeAdmin(
        [
            {"currency": "PKR", "min_total": "0.00", "max_total": "500000.00"},
            {"currency": "PKR", "min_total": "500000.00", "max_total": None},
        ]
    )
    assert asyncio.run(bank.ensure_approval_limits(both, seed.BANK.key, PEOPLE)) == []
    assert both.posts == []


def test_a_tenant_with_its_own_pkr_bands_keeps_them() -> None:
    """Never added beside a band of other bounds (it could overlap), never changed (rule 5h)."""
    admin = _FakeAdmin([{"currency": "PKR", "min_total": "0.00", "max_total": None}])
    assert asyncio.run(bank.ensure_approval_limits(admin, seed.BANK.key, PEOPLE)) == []
    assert admin.posts == []
    # A band in another currency doesn't stop the PKR ones.
    other = _FakeAdmin([{"currency": "USD", "min_total": "0.00", "max_total": None}])
    assert len(asyncio.run(bank.ensure_approval_limits(other, seed.BANK.key, PEOPLE))) == 2


def test_the_brand_is_an_invented_png_that_passes_contrast_and_the_pdf_logo_rules() -> None:
    """Haider 12-25 and lane B's note: a PNG the brand images and the PDF reports both take."""
    import io  # noqa: PLC0415 - this test only

    from PIL import Image  # noqa: PLC0415

    from app.modules.organization.domain.branding import contrast, parse_hex  # noqa: PLC0415
    from app.modules.organization.infra import brand_images  # noqa: PLC0415

    logo = branding.logo_png()
    brand_images.check_image(logo)  # the server's own check on save
    # The PDF reports' inline-logo rules (lane C's #1090): PNG by its magic bytes, at most 2 MiB
    # and 4096 x 4096. Checked here directly until app.shared.pdf.inline_image is on main.
    assert logo.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(logo) <= 2 * 1024 * 1024
    with Image.open(io.BytesIO(logo)) as image:
        assert image.format == "PNG"
        assert image.size == branding.LOGO_SIZE
        assert max(image.size) <= 4096
    # White header text on the brand colour: WCAG AA's 4.5:1, by the server's own formula.
    assert contrast(parse_hex(branding.COLOUR), (255, 255, 255)) >= 4.5
    assert seed.BANK.name == branding.LOGO_TEXT
