"""The showcase's software catalogue (VMQA-85; WP-065 L1; BID-002, BID-045).

Called by showcase_seed.fill as the showcase admin, through the public API (P2), add-only like
the rest of the seed. The Software categories and titles were empty on the showcase:
- **Four categories** (Productivity, Security, Database, Operating system), each found by name
  (any case) and reused, else added.
- **Four titles**, each with its maker and its category, added only when no title of that name
  exists. A title already there is left exactly as it is, filled in or not (rule 5h).
- **The maker** is found by name (any case) and reused, never added twice: a stack may already
  have "Microsoft" typed in by a person (the coordinator's VM showcase has).

No licences: the licence pages are the demo tenant's (showcase_bank) and the person's own.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

BASE = "/api/v1/software"
CATEGORIES = ("Productivity", "Security", "Database", "Operating system")


@dataclass(frozen=True, slots=True)
class Title:
    """A software title the showcase shows, with its maker and category (by name)."""

    name: str
    version_label: str
    manufacturer: str
    category: str


TITLES = (
    Title("Microsoft 365 Apps for enterprise", "2024", "Microsoft", "Productivity"),
    Title("Microsoft Defender for Endpoint", "Plan 2", "Microsoft", "Security"),
    Title("SQL Server 2022 Standard", "2022", "Microsoft", "Database"),
    Title("Windows 11 Enterprise", "23H2", "Microsoft", "Operating system"),
)


async def ensure_manufacturer(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    key: Callable[..., str],
    name: str,
) -> tuple[str, list[str]]:
    """The software maker's ID, added once; one already there by name (any case) is reused."""
    for row in await admin.call("GET", f"{BASE}/manufacturers"):
        if row["name"].casefold() == name.casefold():
            return str(row["id"]), []
    row = await admin.call(
        "POST",
        f"{BASE}/manufacturers",
        json={"name": name},
        idempotency=key("software", "manufacturer", name),
    )
    return str(row["id"]), [f"software manufacturer {name} {row['id']}"]


async def ensure_categories(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    key: Callable[..., str],
    names: tuple[str, ...] = CATEGORIES,
) -> tuple[dict[str, str], list[str]]:
    """Each category's ID by the seed's name; one already there by name (any case) is reused."""
    rows = await admin.call("GET", f"{BASE}/categories")
    have = {r["name"].casefold(): str(r["id"]) for r in rows}
    ids: dict[str, str] = {}
    made: list[str] = []
    for name in names:
        found = have.get(name.casefold())
        if found is None:
            row = await admin.call(
                "POST",
                f"{BASE}/categories",
                json={"name": name},
                idempotency=key("software", "category", name),
            )
            found = str(row["id"])
            have[name.casefold()] = found
            made.append(f"software category {name} {found}")
        ids[name] = found
    return ids, made


async def ensure_software(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    key: Callable[..., str],
    titles: tuple[Title, ...] = TITLES,
) -> list[str]:
    """The categories, the makers and the titles, once; what exists is reused, never changed."""
    categories, made = await ensure_categories(admin, key)
    makers: dict[str, str] = {}
    have = {t["name"].casefold() for t in await admin.all_pages(f"{BASE}/titles")}
    for title in titles:
        if title.name.casefold() in have:
            continue
        if title.manufacturer not in makers:
            makers[title.manufacturer], maker_made = await ensure_manufacturer(
                admin, key, title.manufacturer
            )
            made += maker_made
        row = await admin.call(
            "POST",
            f"{BASE}/titles",
            json={
                "name": title.name,
                "version_label": title.version_label,
                "manufacturer_id": makers[title.manufacturer],
                "category_id": categories[title.category],
            },
            idempotency=key("software", "title", title.name),
        )
        made.append(f"software title {title.name} {row['id']}")
    return made
