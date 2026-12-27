"""The seed's one definition of its own incidents (QA 2026-11-09, INC-62): no DB needed."""

import asyncio
import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from app.modules.assets.domain.catalogue import SEED_TYPES, AssetTypeKind
from tooling import showcase_assets as assets
from tooling import showcase_seed as seed


def _people() -> dict[str, str]:
    return {p.email: f"id-{p.email}" for p in seed.PEOPLE}


def test_every_defined_incident_is_the_seeds_and_a_hand_made_one_is_not() -> None:
    people = _people()
    defined = seed.defined_incidents(people)
    requesters = {people[p.email] for p in seed.PEOPLE if p.user_type == "requester"}
    assert defined  # the sixty incidents, by their (subject, requester) key
    assert {subject for subject, _ in defined} == {s[0] for s in seed.SUBJECTS}
    assert {requester for _, requester in defined} <= requesters
    subject, requester = next(iter(defined))
    assert seed.is_seed_incident({"subject": subject, "requester_id": requester}, people)
    # INC-62's shape: someone's own subject, or a seed subject from another requester.
    assert not seed.is_seed_incident(
        {"subject": "QA-2026-11-09 made by hand", "requester_id": requester}, people
    )
    assert not seed.is_seed_incident({"subject": subject, "requester_id": "someone-else"}, people)


def test_showcase_consumables_are_consumable_have_stable_keys_and_one_runs_low() -> None:
    """WP-049b s1: of consumable types, a key per write, and one at or below its minimum."""
    consumable_types = {
        t.api_name
        for top in SEED_TYPES
        if top.kind == AssetTypeKind.CONSUMABLE
        for t in (top, *top.children)
    }
    sites = {name for name, _ in seed.SITES}
    keys: list[str] = []
    low: list[str] = []
    for spec in assets.CONSUMABLES:
        name = spec.product.name
        assert spec.product.type_api_name in consumable_types
        keys += [seed.key("asset", "product", name), seed.key("asset", "consumable", name)]
        keys += [seed.key("asset", "receipt", name, r.site) for r in spec.receipts]
        keys += [seed.key("asset", "issue", name, i.site) for i in spec.issues]
        held: dict[str, Decimal] = {}
        for receipt in spec.receipts:
            assert receipt.site in sites
            assert (receipt.lot is not None) == spec.batch_tracked
            held[receipt.site] = held.get(receipt.site, Decimal(0)) + Decimal(receipt.quantity)
        for issue in spec.issues:
            assert issue.to in {"user", "department"}
            held[issue.site] -= Decimal(issue.quantity)
            assert held[issue.site] >= 0  # never more than there is
        if spec.minimum is not None:
            site, minimum = spec.minimum
            keys.append(seed.key("asset", "stock-rule", name))
            if held[site] <= Decimal(minimum):
                low.append(name)
    keys.append(seed.key("asset", "booking", assets.BOOKED))
    assert len(set(keys)) == len(keys)  # one key per write, the same every run
    assert keys[0] == seed.key("asset", "product", assets.CONSUMABLES[0].product.name)
    assert low == [assets.TONER]  # the "low" state to show
    assert any(r.expires_in_days for c in assets.CONSUMABLES for r in c.receipts)
    assert assets.BOOKED in {a.ref for a in assets.ASSETS if a.holder == "loan"}  # loanable
    assert assets.BOOKING_IN_DAYS > assets.LOAN_DAYS  # booked after the loan is due back


def test_showcase_audit_and_scans_have_stable_keys_and_show_each_result() -> None:
    """WP-049b s3: a key per write; the marks cover found, damaged and the wrong place."""
    keys = [seed.key("asset", "audit", assets.AUDIT)]
    keys += [seed.key("asset", "audit-scan", assets.AUDIT, tag) for tag, _, _ in assets.AUDIT_MARKS]
    assert len(set(keys)) == len(keys)
    tags = {a.ref: a for a in assets.ASSETS}
    sites = {name for name, _ in seed.SITES}
    assert assets.AUDIT_SITE in sites
    for tag, site, _ in assets.AUDIT_MARKS:
        assert tags[tag].site == assets.AUDIT_SITE  # expected at the audited site
        assert site in sites
    # One seen at another site: the wrong place; one damaged; one simply found.
    assert {(site != assets.AUDIT_SITE, result) for _, site, result in assets.AUDIT_MARKS} == {
        (False, "found"),
        (False, "damaged"),
        (True, "found"),
    }
    assert assets.SCANNED in tags


class _FakeAssets:
    """The asset endpoints `showcase_assets.seen` and `_patterns` read, held in memory."""

    def __init__(self, seeder: str) -> None:
        laptop, phone = assets.ASSETS[0], assets.ASSETS[5]
        self.rows = [
            {"id": "a1", "serial_number": laptop.serial, "tag": "SX-LAP-1"},  # the seed's
            {"id": "a2", "serial_number": phone.serial.lower(), "tag": "AST-9"},  # by hand
        ]
        self.made_by = {"a1": seeder, "a2": "someone-else"}
        self.types = [
            {"id": "t1", "api_name": "laptop", "tag_pattern": None, "version": 1},
            {"id": "t2", "api_name": "phone", "tag_pattern": "MOB-{n}", "version": 4},  # admin's
            {"id": "t3", "api_name": "server", "tag_pattern": None, "version": 1},  # not ours
        ]
        self.patched: list[tuple[str, Any, int | None]] = []

    async def call(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,  # noqa: ANN401 - request bodies of every endpoint
        params: Mapping[str, Any] | None = None,
        idempotency: str | None = None,
        version: int | None = None,
    ) -> Any:  # noqa: ANN401 - the endpoint's JSON
        del idempotency
        if path.endswith("/product-types") and method == "GET":
            return self.types
        if "/product-types/" in path and method == "PATCH":
            self.patched.append((path.rsplit("/", 1)[1], json, version))
            return {}
        if path.endswith("/history"):
            asset_id = path.split("/")[-2]
            actor = (params or {}).get("actor_id")
            mine = self.made_by[asset_id] == actor
            return {"items": [{"kind": "created"}] if mine else [], "next_cursor": None}
        unexpected = f"unexpected {method} {path}"
        raise AssertionError(unexpected)

    async def all_pages(self, path: str, params: Mapping[str, Any] | None = None) -> list[Any]:
        del params
        return [] if path.endswith("/trash") else self.rows

    def as_user(self, user: uuid.UUID) -> "_FakeAssets":
        del user
        return self


def test_vmqa_33_a_hand_made_asset_with_a_seed_serial_is_never_taken_over() -> None:
    """Lane B, 12-25: matched by serial, the seed's only if its own person made it."""
    seeder = uuid.uuid4()
    fake = _FakeAssets(str(seeder))
    found = asyncio.run(assets.seen(fake, seeder))
    assert set(found.rows) == {assets.ASSETS[0].ref}  # the seed's laptop, found by serial
    assert found.clashes == (assets.ASSETS[5].ref,)  # the phone's serial is someone else's
    assert found.trashed == frozenset()


def test_vmqa_33_patterns_only_where_a_type_has_none() -> None:
    """An admin's own pattern is kept; a type the showcase doesn't use is left alone."""
    fake = _FakeAssets(str(uuid.uuid4()))
    assert asyncio.run(assets._patterns(fake)) == 1  # noqa: SLF001 - the step under test
    assert fake.patched == [("t1", {"tag_pattern": "SX-LAP-{n}"}, 1)]
