"""Set the category on an approved list of the showcase seed's incidents, once (VMQA-56).

Haider, 12-25: the showcase's open incidents showed "Not set" on the Executive dashboard's "Open
by category". The seed now gives new incidents a category (SEED-HIST, #1086); the ones a stack
already holds are changed only here, and only as Haider approved them:

- **An explicit list, never a match.** The input is the approved list itself, one line each:
  `display_id,category_code` (the read-only listing he approved, plans/lanea/
  vmqa56-category-listing-2.sql). Nothing else is chosen, looked up by subject or re-matched.
- **Only while still as approved.** A listed incident is changed only while its category is still
  unset; one someone has set since is left as it is and reported.
- **Through the API, as the seed's admin**, with the incident's version check (If-Match), so the
  change is in the record's history like any other.
- **Every outcome logged**, appended to the log file: when, the display ID, the record's id, the
  category before and after, and what was done (`set`, or why not).
- **A dry run unless `--apply`**: it lists what it would do and changes nothing.

Run: `uv run python -m tooling.showcase_set_categories [--log FILE] [--apply]`; the input is the
approved list committed beside it (`showcase_vmqa56_approved.csv`, 60 incidents). It acts on the
showcase tenant only (its id is the seed's, fixed in the code), and never in production.
"""

import argparse
import asyncio
import csv
import sys
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import asyncpg

from app.core.config import Settings
from app.core.tenancy import TenantContext
from tooling import showcase_seed as seed

INCIDENTS = "/api/v1/incidents"
# Haider's approved list (12-25), committed with the step: the only input it ever acts on.
APPROVED_FILE = Path(__file__).with_name("showcase_vmqa56_approved.csv")
# In the record's history and its audit entry (every save of a work item is audited, WP-064).
REASON = "VMQA-56: the category from Haider's approved list (showcase seed step)"
# What setting a category must never change; any that moves is logged as `changed_other`.
UNTOUCHED = ("status_category", "status", "group_id", "technician_id", "priority")
LOG_DEFAULT = "showcase-category-changes.tsv"
LOG_HEADER = "at\tdisplay_id\tid\tbefore\tafter\toutcome"


@dataclass(frozen=True)
class Approved:
    """One line of the approved list."""

    display_id: str
    category_code: str


def read_approved(path: Path) -> list[Approved]:
    """The approved list: `display_id,category_code`, a header line allowed, each ID once."""
    found: list[Approved] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.reader(handle):
            if not row or row[0].startswith("#") or row[0].strip().lower() == "display_id":
                continue
            if len(row) != 2 or not row[0].strip() or not row[1].strip():  # noqa: PLR2004 - two columns
                msg = f"each line must be display_id,category_code: {row!r}"
                raise seed.SeedError(msg)
            display_id = row[0].strip()
            if display_id in seen:
                msg = f"{display_id} is listed twice"
                raise seed.SeedError(msg)
            seen.add(display_id)
            found.append(Approved(display_id, row[1].strip()))
    return found


@dataclass(frozen=True)
class Outcome:
    """What happened to one listed incident."""

    display_id: str
    record_id: str
    before: str
    after: str
    # set | would_set | not_found | already_set | unknown_category | changed_other:<fields>
    outcome: str


async def set_categories(
    api: seed.Api, approved: Sequence[Approved], *, apply: bool
) -> list[Outcome]:
    """Each approved incident's category, set only while still unset (a dry run without apply)."""
    incidents = {i["display_id"]: i for i in await api.all_pages(INCIDENTS)}
    nodes = await api.call("GET", f"{INCIDENTS}/categories")
    by_code: Mapping[str, str] = {
        str(n["code"]): str(n["id"]) for n in nodes if n.get("code") and not n.get("disabled")
    }
    by_id = {value: code for code, value in by_code.items()}
    done: list[Outcome] = []
    for item in approved:
        record = incidents.get(item.display_id)
        if record is None:
            done.append(Outcome(item.display_id, "", "", item.category_code, "not_found"))
            continue
        current = record.get("category_id")
        before = by_id.get(str(current), str(current)) if current else ""
        if current:
            # Someone set it since the list was approved: theirs stands.
            done.append(
                Outcome(item.display_id, record["id"], before, item.category_code, "already_set")
            )
            continue
        target = by_code.get(item.category_code)
        if target is None:
            done.append(
                Outcome(item.display_id, record["id"], "", item.category_code, "unknown_category")
            )
            continue
        result = "would_set"
        if apply:
            await api.call(
                "PATCH",
                f"{INCIDENTS}/{record['id']}",
                json={"category_id": target, "edit_reason": REASON},
                version=record["version"],
            )
            # Only the category may move (Haider): anything else that did is said, not hidden.
            after = await api.call("GET", f"{INCIDENTS}/{record['id']}")
            moved = [f for f in UNTOUCHED if after.get(f) != record.get(f)]
            result = "set" if not moved else "changed_other:" + "+".join(moved)
        done.append(Outcome(item.display_id, record["id"], "", item.category_code, result))
    return done


def write_log(path: Path, outcomes: Sequence[Outcome], at: datetime) -> None:
    """Append every outcome to the log (never rewritten)."""
    fresh = not path.exists()
    with path.open("a", encoding="utf-8") as log:
        if fresh:
            log.write(LOG_HEADER + "\n")
        stamp = at.isoformat(timespec="seconds")
        log.writelines(
            f"{stamp}\t{o.display_id}\t{o.record_id}\t{o.before or 'not set'}\t{o.after}\t"
            f"{o.outcome}\n"
            for o in outcomes
        )


async def _admin_id(migrator_url: str, profile: seed.Profile) -> uuid.UUID:
    """The seed's admin, read (never written) to act as them in the seed's own app."""
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.tenant_id', $1, true)", str(profile.tenant_id)
            )
            found = await conn.fetchval(
                "SELECT id FROM users WHERE tenant_id = $1 AND email = $2",
                profile.tenant_id,
                profile.admin.email,
            )
    finally:
        await conn.close()
    if found is None:
        msg = f"{profile.admin.email} is not on the {profile.slug} tenant: seed it first"
        raise seed.SeedError(msg)
    return uuid.UUID(str(found))


async def run(settings: Settings, approved: Sequence[Approved], *, apply: bool) -> list[Outcome]:
    """The approved list on the showcase tenant, through its API as the seed's admin."""
    profile = seed.SHOWCASE
    migrator = settings.migration_database_url
    if migrator is None:
        msg = "SUPPORTX_MIGRATION_DATABASE_URL must be set"
        raise seed.SeedError(msg)
    admin = await _admin_id(migrator.get_secret_value(), profile)
    contexts = {
        admin: TenantContext(profile.tenant_id, admin, roles=frozenset(profile.admin.roles))
    }
    async with seed.console_api(settings, contexts) as client:
        return await set_categories(seed.Api(client, admin), approved, apply=apply)


def main(argv: Sequence[str]) -> int:  # pragma: no cover - thin CLI over the tested steps
    """The CLI: a dry run unless --apply; every outcome appended to the log."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "--approved",
        type=Path,
        default=APPROVED_FILE,
        help="the approved list (default: Haider's 12-25 list committed with this step)",
    )
    parser.add_argument("--log", type=Path, default=Path(LOG_DEFAULT))
    parser.add_argument("--apply", action="store_true", help="change them (default: a dry run)")
    args = parser.parse_args(argv)
    settings = Settings.load(service_name="supportx-showcase-categories")
    why = seed.refuse(seed.SHOWCASE.slug, settings)
    if why is not None:
        sys.stderr.write(f"showcase categories: {why}\n")
        return 1
    try:
        approved = read_approved(args.approved)
        outcomes = asyncio.run(run(settings, approved, apply=args.apply))
    except seed.SeedError as refused:
        sys.stderr.write(f"showcase categories: {refused}\n")
        return 1
    write_log(args.log, outcomes, datetime.now(UTC))
    counts: dict[str, int] = {}
    for o in outcomes:
        counts[o.outcome] = counts.get(o.outcome, 0) + 1
    summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    sys.stdout.write(f"showcase categories ({'applied' if args.apply else 'dry run'}): {summary}\n")
    sys.stdout.write(f"  every outcome logged: {args.log.resolve()}\n")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main(sys.argv[1:]))
