"""The showcase seed gives its own products a useful life only where they have none (VMQA-81)."""

import asyncio
from collections.abc import Mapping
from typing import Any

from tooling import showcase_assets as assets


class FakeApi:
    """The products list and the PATCHes the seed sends."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.sent: list[tuple[str, str, Any, int | None]] = []

    async def all_pages(self, path: str, params: Mapping[str, Any] | None = None) -> list[Any]:
        del params
        assert path.endswith("/products")
        return self.rows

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
        self.sent.append((method, path, json, version))
        return {}


def test_only_the_seeds_products_with_no_life_are_given_one() -> None:
    laptop, phone = assets.PRODUCTS[0], assets.PRODUCTS[4]
    api = FakeApi(
        [
            {
                "id": "1",
                "name": laptop.name,
                "price": "1450.00",
                "useful_life_years": None,
                "version": 3,
            },
            {
                "id": "2",
                "name": phone.name,
                "price": "450.00",
                "useful_life_years": 7,
                "version": 1,
            },  # set by hand
            {
                "id": "3",
                "name": "Other product",
                "price": "9.00",
                "useful_life_years": None,
                "version": 1,
            },
        ]
    )
    assert asyncio.run(assets.product_lives(api)) == 1  # type: ignore[arg-type] # the fake Api
    assert api.sent == [
        ("PATCH", f"{assets.BASE}/products/1", {"useful_life_years": laptop.life_years}, 3)
    ]


def test_a_second_run_sends_nothing() -> None:
    api = FakeApi(
        [
            {"id": "1", "name": p.name, "useful_life_years": p.life_years, "version": 2}
            for p in assets.PRODUCTS
        ]
    )
    assert asyncio.run(assets.product_lives(api)) == 0  # type: ignore[arg-type] # the fake Api
    assert api.sent == []


def test_a_reader_without_the_money_right_changes_nothing() -> None:
    """Without assets.view_financials the price and life read as null: never taken as empty."""
    api = FakeApi(
        [
            {"id": str(i), "name": p.name, "price": None, "useful_life_years": None, "version": 1}
            for i, p in enumerate(assets.PRODUCTS)
        ]
    )
    assert asyncio.run(assets.product_lives(api)) == 0  # type: ignore[arg-type] # the fake Api
    assert api.sent == []
