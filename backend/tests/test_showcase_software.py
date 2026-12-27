"""The showcase's software catalogue reuses what a person already made (VMQA-85).

A maker or category already there by name, in any case, is reused and never added twice (the
coordinator typed "Microsoft" by hand on the VM showcase); titles go in once; a second run sends
nothing.
"""

import asyncio
from collections.abc import Mapping
from typing import Any

from tooling import showcase_software as software


class FakeApi:
    """The software catalogue as the API holds it, and every write the seed sends."""

    def __init__(self, makers: list[str], categories: list[str], titles: list[str]) -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {
            "manufacturers": [{"id": f"m-{n}", "name": n} for n in makers],
            "categories": [{"id": f"c-{n}", "name": n} for n in categories],
            "titles": [{"id": f"t-{n}", "name": n} for n in titles],
        }
        self.posts: list[tuple[str, Any]] = []

    async def all_pages(self, path: str, params: Mapping[str, Any] | None = None) -> list[Any]:
        del params
        return list(self.rows[path.rsplit("/", 1)[1]])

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
        del params, idempotency, version
        kind = path.rsplit("/", 1)[1]
        if method == "GET":
            return list(self.rows[kind])
        row = {"id": f"new-{json['name']}", **json}
        self.rows[kind].append(row)
        self.posts.append((kind, json))
        return row


def _key(*parts: str) -> str:
    return "/".join(parts)


def test_a_maker_and_a_category_typed_by_a_person_are_reused_in_any_case() -> None:
    api = FakeApi(makers=["microsoft"], categories=["PRODUCTIVITY"], titles=[])
    made = asyncio.run(software.ensure_software(api, _key))
    kinds = [kind for kind, _ in api.posts]
    assert kinds.count("manufacturers") == 0  # "microsoft" is "Microsoft": never a second one
    assert kinds.count("categories") == len(software.CATEGORIES) - 1  # Productivity reused
    titles = [body for kind, body in api.posts if kind == "titles"]
    assert len(titles) == len(software.TITLES)
    assert {t["manufacturer_id"] for t in titles} == {"m-microsoft"}
    office = next(t for t in titles if t["name"].startswith("Microsoft 365"))
    assert office["category_id"] == "c-PRODUCTIVITY"
    assert len(made) == len(api.posts)


def test_a_second_run_sends_nothing_and_a_title_already_there_is_left_alone() -> None:
    api = FakeApi(makers=[], categories=[], titles=[software.TITLES[0].name.upper()])
    asyncio.run(software.ensure_software(api, _key))
    titled = [body["name"] for kind, body in api.posts if kind == "titles"]
    assert software.TITLES[0].name not in titled  # there already (any case): never changed
    assert [kind for kind, _ in api.posts].count("manufacturers") == 1
    api.posts.clear()
    assert asyncio.run(software.ensure_software(api, _key)) == []
    assert api.posts == []
