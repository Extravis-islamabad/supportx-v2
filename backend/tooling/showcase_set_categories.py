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

Run: `uv run python -m tooling.showcase_set_categories [--log FILE] [--apply]`; the only input is
the approved list committed beside it (`showcase_vmqa56_approved.csv`, 60 incidents), refused
unless its SHA-256 is the approved one. It acts on the
showcase tenant only (its id is the seed's, fixed in the code), and never in production.
"""

import argparse
import asyncio
import csv
import hashlib
import re
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg

from app.core.config import Settings
from app.core.tenancy import TenantContext
from tooling import showcase_seed as seed

INCIDENTS = "/api/v1/incidents"
# Haider's approved list (12-25), committed with the step: the only input it ever acts on.
APPROVED_FILE = Path(__file__).with_name("showcase_vmqa56_approved.csv")
# Its exact content (lane B's #1093 review): any other list, or an edited one, is refused.
APPROVED_SHA256 = "a45219adaa928c8d50a7b01bd1b46f27e969155b9c0979ef083c9f7669ff8391"
# In the record's history and its audit entry (every save of a work item is audited, WP-064).
REASON = "VMQA-56: the category from Haider's approved list (showcase seed step)"
# What setting a category must never change; any that moves is logged as `changed_other`. The
# showcase seed makes no rule that reacts to a category; a rule an admin added by hand could, and
# this can only report it after the fact (the dry run cannot know), never prevent it.
UNTOUCHED = ("status_category", "status", "group_id", "technician_id", "priority")
LOG_DEFAULT = "showcase-category-changes.tsv"
LOG_HEADER = "at\tdisplay_id\tid\tbefore\tafter\toutcome"


@dataclass(frozen=True)
class Approved:
    """One line of the approved list."""

    display_id: str
    category_code: str


def approved_list(path: Path = APPROVED_FILE) -> list[Approved]:
    """Haider's committed list, refused unless it is byte for byte what he approved."""
    found = hashlib.sha256(path.read_bytes()).hexdigest()
    if found != APPROVED_SHA256:
        msg = f"{path.name} is not the approved list (sha256 {found}); nothing was changed"
        raise seed.SeedError(msg)
    return read_approved(path)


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
    # | refused:<code> (the API said no, e.g. the record changed since it was read)
    # | set:reread_failed (changed, but the check after it could not read the record)
    outcome: str


def _refusal(error: seed.SeedError) -> str:
    """The API's problem code from a refused call, for the log (never its full text)."""
    found = re.search(r'"code":\s*"([a-z_]+)"', str(error))
    return found.group(1) if found else "error"


async def set_categories(
    api: seed.Api,
    approved: Sequence[Approved],
    *,
    apply: bool,
    logged: Callable[[Outcome], None] | None = None,
) -> list[Outcome]:
    """Each approved incident's category, set only while still unset (a dry run without apply).

    `logged` is called with each outcome as it happens (lane B's #1093 review): a run stopped
    half way still has a log line for every incident it changed. A refused change is an
    outcome, not the end of the run.
    """
    incidents = {i["display_id"]: i for i in await api.all_pages(INCIDENTS)}
    nodes = await api.call("GET", f"{INCIDENTS}/categories")
    by_code: Mapping[str, str] = {
        str(n["code"]): str(n["id"]) for n in nodes if n.get("code") and not n.get("disabled")
    }
    by_id = {value: code for code, value in by_code.items()}
    done: list[Outcome] = []

    def note(outcome: Outcome) -> None:
        done.append(outcome)
        if logged is not None:
            logged(outcome)

    for item in approved:
        record = incidents.get(item.display_id)
        if record is None:
            note(Outcome(item.display_id, "", "", item.category_code, "not_found"))
            continue
        current = record.get("category_id")
        before = by_id.get(str(current), str(current)) if current else ""
        if current:
            # Someone set it since the list was approved: theirs stands.
            note(Outcome(item.display_id, record["id"], before, item.category_code, "already_set"))
            continue
        target = by_code.get(item.category_code)
        if target is None:
            note(Outcome(item.display_id, record["id"], "", item.category_code, "unknown_category"))
            continue
        result = await _apply(api, record, target) if apply else "would_set"
        note(Outcome(item.display_id, record["id"], "", item.category_code, result))
    return done


async def _apply(api: seed.Api, record: Mapping[str, Any], target: str) -> str:
    """Set one category; the outcome, never an exception (each one is logged as it happens).

    Only the category may move (Haider): the record is read again after, and anything else that
    moved is said. A refusal, or a re-read that fails after the change, is its own outcome (lane
    B's #1093 review).
    """
    try:
        await api.call(
            "PATCH",
            f"{INCIDENTS}/{record['id']}",
            json={"category_id": target, "edit_reason": REASON},
            version=record["version"],
        )
    except seed.SeedError as refused:
        return f"refused:{_refusal(refused)}"
    # The seed's client is the app in process: a transport error or the app's own exception is
    # not wrapped (lane B's #1093 note). Either is an outcome too, so every row is logged.
    except Exception as failed:  # noqa: BLE001 - logged as this row's outcome; the run goes on
        return f"failed:{type(failed).__name__}"
    try:
        after = await api.call("GET", f"{INCIDENTS}/{record['id']}")
    except Exception:  # noqa: BLE001 - the change above happened; it is logged as such
        return "set:reread_failed"
    moved = [f for f in UNTOUCHED if after.get(f) != record.get(f)]
    return "set" if not moved else "changed_other:" + "+".join(moved)


def log_line(path: Path, outcome: Outcome, at: datetime) -> None:
    """Append one outcome to the log as it happens (never rewritten)."""
    write_log(path, [outcome], at)


def write_log(path: Path, outcomes: Sequence[Outcome], at: datetime) -> None:
    """Append outcomes to the log (never rewritten)."""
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


async def run(
    settings: Settings,
    approved: Sequence[Approved],
    *,
    apply: bool,
    logged: Callable[[Outcome], None] | None = None,
) -> list[Outcome]:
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
        return await set_categories(seed.Api(client, admin), approved, apply=apply, logged=logged)


def main(argv: Sequence[str]) -> int:  # pragma: no cover - thin CLI over the tested steps
    """The CLI: a dry run unless --apply; every outcome appended to the log."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--log", type=Path, default=Path(LOG_DEFAULT))
    parser.add_argument("--apply", action="store_true", help="change them (default: a dry run)")
    args = parser.parse_args(argv)
    settings = Settings.load(service_name="supportx-showcase-categories")
    why = seed.refuse(seed.SHOWCASE.slug, settings)
    if why is not None:
        sys.stderr.write(f"showcase categories: {why}\n")
        return 1
    log: Path = args.log
    try:
        # Only Haider's committed list, checked byte for byte; each outcome logged as it happens.
        approved = approved_list()
        outcomes = asyncio.run(
            run(
                settings,
                approved,
                apply=args.apply,
                logged=lambda o: log_line(log, o, datetime.now(UTC)),
            )
        )
    except seed.SeedError as refused:
        sys.stderr.write(f"showcase categories: {refused}\n")
        return 1
    counts: dict[str, int] = {}
    for o in outcomes:
        counts[o.outcome] = counts.get(o.outcome, 0) + 1
    summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    sys.stdout.write(f"showcase categories ({'applied' if args.apply else 'dry run'}): {summary}\n")
    sys.stdout.write(f"  every outcome logged: {args.log.resolve()}\n")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main(sys.argv[1:]))
