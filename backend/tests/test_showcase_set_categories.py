"""The one-off category step for the showcase's incidents (VMQA-56; Haider 12-25): no DB needed.

It takes only the approved list, changes an incident only while its category is still unset, acts
through the API with the record's version, and logs every outcome.
"""

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tooling import showcase_set_categories as step
from tooling.showcase_seed import SeedError


class _FakeApi:
    """The incident list, the category tree and the PATCH the step makes, in memory."""

    def __init__(self) -> None:
        self.incidents: list[dict[str, Any]] = [
            {"id": "i1", "display_id": "INC-1", "category_id": None, "version": 4},
            {"id": "i2", "display_id": "INC-2", "category_id": "c-vpn", "version": 2},  # set since
            {"id": "i3", "display_id": "INC-3", "category_id": None, "version": 7},
            {"id": "i9", "display_id": "INC-9", "category_id": None, "version": 1},  # not listed
        ]
        self.nodes = [
            {"id": "c-wifi", "code": "wifi"},
            {"id": "c-vpn", "code": "vpn"},
            {"id": "c-old", "code": "printer", "disabled": True},
        ]
        self.patched: list[tuple[str, Any, int | None]] = []
        self.moves_group = False  # a tenant rule that re-routes on a category change
        self.refuse: set[str] = set()  # record ids whose PATCH the API refuses
        self.unreadable = False  # the re-read after a change fails
        self.crash: set[str] = set()  # record ids whose PATCH raises out of the app

    async def call(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,  # noqa: ANN401 - request bodies
        params: Mapping[str, Any] | None = None,
        idempotency: str | None = None,
        version: int | None = None,
    ) -> Any:  # noqa: ANN401 - the endpoint's JSON
        del params, idempotency
        if method == "GET" and path.endswith("/categories"):
            return self.nodes
        if method == "PATCH":
            if any(path.endswith(r) for r in self.crash):
                broken = "the app raised"
                raise RuntimeError(broken)
            if any(path.endswith(r) for r in self.refuse):
                refused = (
                    f'PATCH {path} was refused: 409 {{"code":"version_conflict","status":409}}'
                )
                raise SeedError(refused)
            self.patched.append((path, json, version))
            if self.moves_group:
                record = next(i for i in self.incidents if path.endswith(i["id"]))
                record["group_id"] = "g-elsewhere"
            return {}
        if method == "GET" and path.startswith("/api/v1/incidents/") and self.unreadable:
            gone = f"GET {path} was refused: 503 {{}}"
            raise SeedError(gone)
        if method == "GET" and path.startswith("/api/v1/incidents/"):
            found = next(i for i in self.incidents if path.endswith(i["id"]))
            return dict(found)
        unexpected = f"unexpected {method} {path}"
        raise AssertionError(unexpected)

    async def all_pages(self, path: str, params: Mapping[str, Any] | None = None) -> list[Any]:
        del path, params
        return [dict(i) for i in self.incidents]  # copies, as a real response is


APPROVED = [
    step.Approved("INC-1", "wifi"),  # unset: set
    step.Approved("INC-2", "wifi"),  # someone set it since: left alone
    step.Approved("INC-3", "printer"),  # a disabled category: refused
    step.Approved("INC-404", "vpn"),  # gone: reported
]


def test_a_dry_run_changes_nothing_and_says_what_it_would_do() -> None:
    api = _FakeApi()
    done = asyncio.run(step.set_categories(api, APPROVED, apply=False))  # type: ignore[arg-type]
    assert [(o.display_id, o.outcome) for o in done] == [
        ("INC-1", "would_set"),
        ("INC-2", "already_set"),
        ("INC-3", "unknown_category"),
        ("INC-404", "not_found"),
    ]
    assert api.patched == []


def test_apply_sets_only_the_listed_unset_ones_with_their_version() -> None:
    api = _FakeApi()
    done = asyncio.run(step.set_categories(api, APPROVED, apply=True))  # type: ignore[arg-type]
    assert done[0].outcome == "set"
    # INC-9 is unset too but not on the list: never touched. INC-2 keeps the category set since.
    assert api.patched == [
        ("/api/v1/incidents/i1", {"category_id": "c-wifi", "edit_reason": step.REASON}, 4)
    ]
    already = next(o for o in done if o.display_id == "INC-2")
    assert (already.before, already.outcome) == ("vpn", "already_set")


def test_the_approved_list_is_read_strictly(tmp_path: Path) -> None:
    good = tmp_path / "approved.csv"
    good.write_text("display_id,category_code\nINC-1,wifi\nINC-3,vpn\n", encoding="utf-8")
    assert step.read_approved(good) == [
        step.Approved("INC-1", "wifi"),
        step.Approved("INC-3", "vpn"),
    ]
    twice = tmp_path / "twice.csv"
    twice.write_text("INC-1,wifi\nINC-1,vpn\n", encoding="utf-8")
    with pytest.raises(SeedError, match="listed twice"):
        step.read_approved(twice)
    broken = tmp_path / "broken.csv"
    broken.write_text("INC-1\n", encoding="utf-8")
    with pytest.raises(SeedError, match="display_id,category_code"):
        step.read_approved(broken)


def test_every_outcome_is_appended_to_the_log(tmp_path: Path) -> None:
    log = tmp_path / "changes.tsv"
    first = [step.Outcome("INC-1", "i1", "", "wifi", "set")]
    second = [step.Outcome("INC-2", "i2", "vpn", "wifi", "already_set")]
    step.write_log(log, first, datetime(2026, 12, 26, 9, 0, tzinfo=UTC))
    step.write_log(log, second, datetime(2026, 12, 26, 9, 5, tzinfo=UTC))
    assert log.read_text(encoding="utf-8").splitlines() == [
        step.LOG_HEADER,
        "2026-12-26T09:00:00+00:00\tINC-1\ti1\tnot set\twifi\tset",
        "2026-12-26T09:05:00+00:00\tINC-2\ti2\tvpn\twifi\talready_set",
    ]


def test_anything_else_that_moved_is_said_not_hidden() -> None:
    """Haider: only the category may change. If a tenant rule re-routes it, the log says so."""
    api = _FakeApi()
    api.incidents = [
        {"id": "i1", "display_id": "INC-1", "category_id": None, "version": 4, "group_id": "g1"}
    ]
    api.moves_group = True
    done = asyncio.run(
        step.set_categories(api, [step.Approved("INC-1", "wifi")], apply=True)  # type: ignore[arg-type]
    )
    assert done[0].outcome == "changed_other:group_id"


def test_the_committed_list_is_haiders_sixty() -> None:
    """The approved list itself, committed with the step: INC-1..INC-60, each once, real codes."""
    from app.modules.work_items.domain.types import DEFAULT_CATEGORIES  # noqa: PLC0415

    approved = step.read_approved(step.APPROVED_FILE)
    assert [a.display_id for a in approved] == [f"INC-{n}" for n in range(1, 61)]
    leaves = {leaf for children in DEFAULT_CATEGORIES.values() for leaf in children}
    assert {a.category_code for a in approved} <= leaves


def test_a_refused_change_is_logged_and_the_run_goes_on() -> None:
    """Lane B's #1093 review: one refusal (the record changed since it was read) never stops the
    run, and every outcome is handed to the log as it happens, so none goes unlogged."""
    api = _FakeApi()
    api.refuse = {"i3"}  # the second approved row
    logged: list[step.Outcome] = []
    approved = [step.Approved("INC-1", "wifi"), step.Approved("INC-3", "vpn")]
    api.incidents[2]["category_id"] = None
    done = asyncio.run(
        step.set_categories(api, approved, apply=True, logged=logged.append)  # type: ignore[arg-type]
    )
    assert [(o.display_id, o.outcome) for o in done] == [
        ("INC-1", "set"),
        ("INC-3", "refused:version_conflict"),
    ]
    assert logged == done  # each one, in order, as it happened


def test_only_the_list_haider_approved_is_ever_read(tmp_path: Path) -> None:
    """The committed list passes its SHA-256; an edited copy is refused before anything runs."""
    assert len(step.approved_list()) == 60
    edited = tmp_path / step.APPROVED_FILE.name
    edited.write_bytes(step.APPROVED_FILE.read_bytes().replace(b"INC-1,wifi", b"INC-1,vpn"))
    with pytest.raises(SeedError, match="not the approved list"):
        step.approved_list(edited)


def test_a_change_whose_reread_fails_is_still_logged() -> None:
    """Lane B's #1093 note: a re-read failing after a change never leaves that change unlogged."""
    api = _FakeApi()
    api.unreadable = True
    logged: list[step.Outcome] = []
    done = asyncio.run(
        step.set_categories(
            api,  # type: ignore[arg-type]
            [step.Approved("INC-1", "wifi")],
            apply=True,
            logged=logged.append,
        )
    )
    assert [o.outcome for o in done] == ["set:reread_failed"]
    assert logged == done


def test_an_unwrapped_error_is_logged_and_the_run_goes_on() -> None:
    """Lane B's #1093 note: the in-process app's own exception is an outcome, never the end."""
    api = _FakeApi()
    api.crash = {"i1"}
    api.incidents[2]["category_id"] = None
    logged: list[step.Outcome] = []
    approved = [step.Approved("INC-1", "wifi"), step.Approved("INC-3", "vpn")]
    done = asyncio.run(
        step.set_categories(
            api,  # type: ignore[arg-type]
            approved,
            apply=True,
            logged=logged.append,
        )
    )
    assert [o.outcome for o in done] == ["failed:RuntimeError", "set"]
    assert logged == done
