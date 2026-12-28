"""The showcase's history: months of past work for the dashboards (coordinator, 2026-12-24).

The Executive board showed two months of history; a demo needs a year. This step makes
incidents, service requests and changes through the public API (P2), as the seed's people,
then the seed's date step places each one in its month.

- **Its own records only.** Every record has a stable seed key (`history/<yyyy-mm>/<kind>/<n>`
  as its Idempotency-Key), so a re-run makes nothing and moves nothing. Records it did not make
  in this run (a person's, the base seed's, an earlier run's) are never selected: the API
  helper's own list of what it made now (201, not a replay) is the only thing the date step
  moves. A run that stops half way leaves its half-done records as they are.
- **Distinct subjects.** None is a subject the base seed defines, so step 7 (freshen), which
  picks the base seed's records by subject, never moves a history record.
- **Real durations, real SLA outcomes.** An incident is made and worked now; the date step
  ages it by its planned duration and sets its clocks right from their (moved) start
  (`sla.rebase`), so a duration past its target breaches; it is resolved after that, through
  the API, and then placed in its month. About 7% of the plan runs past its target.
- **The spread** (coordinator): ~5% P1 and ~15% P2 with a few declared major incidents; every
  site and the tenant's incident categories; groups with leads and their technicians; about 30
  service requests a month through approval; about 8 changes a month, a few failed or backed
  out.

`plan()` is pure (unit-tested); `ensure_history()` makes what the plan says.
"""

import random
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from tooling import showcase_lane_a as lane_a
from tooling.showcase_lane_a import Api, Rules

CHANGES = "/api/v1/changes"
MONTHS_DEFAULT = 12
MONTHS_MAX = 24
INCIDENTS_PER_MONTH = 90  # the newest month; older months taper to 60% of it (~880 a year)
REQUESTS_PER_MONTH = 30
CHANGES_PER_MONTH = 8
MAJOR_EVERY = 3  # one declared major incident every third month (a P1 of that month)
BREACH_SHARE = 0.07
CLOSED_SHARE = 0.7
PERSONA_SHARE = 0.25  # raised by a requester who can sign in (CSAT answers come from them)

# (subject, group): none is a base-seed subject (step 7 picks the base seed's by subject).
INCIDENT_SUBJECTS: tuple[tuple[str, str], ...] = (
    ("Outlook keeps asking for the password", "Service desk"),
    ("Shared drive mapping lost after restart", "Service desk"),
    ("Teams calls drop after ten minutes", "Network and access"),
    ("Branch printer shows paper jam with no paper inside", "Service desk"),
    ("Cannot open the expense claims form", "Business applications"),
    ("Second monitor not detected on the docking station", "Service desk"),
    ("Wi-Fi in the meeting room keeps disconnecting", "Network and access"),
    ("Account locked after the password change", "Network and access"),
    ("Core banking screen slow at the branch counter", "Business applications"),
    ("Laptop battery drains within an hour", "Service desk"),
    ("Cannot reach the intranet from the branch", "Network and access"),
    ("New starter cannot sign in to the HR portal", "Business applications"),
    ("Scanner sends empty PDFs to mail", "Service desk"),
    ("VPN certificate expired on a field laptop", "Network and access"),
    ("Mailbox full warning on a shared mailbox", "Service desk"),
    ("Excel crashes when opening the month-end workbook", "Business applications"),
)
REQUEST_SUBJECTS: tuple[str, ...] = (
    "Laptop for a new joiner in operations",
    "Access to the treasury reporting folder",
    "Replacement headset for the contact centre",
    "Second monitor for the credit team",
    "Shared mailbox for the audit committee",
    "Software licence for the analytics tool",
    "VPN access for a remote auditor",
    "Mobile phone for a branch manager",
)
# VMQA-56: the group each change belongs to ("Success rate by group"), by its subject.
CHANGE_GROUPS: Mapping[str, str] = {
    "Monthly operating system patching": "Service desk",
    "Firewall rule update for the payments gateway": "Network and access",
    "Antivirus definitions rollout": "Service desk",
    "Branch router firmware upgrade": "Network and access",
    "Certificate renewal on the web gateway": "Network and access",
    "Database index maintenance on reporting": "Business applications",
}
CHANGE_SUBJECTS: tuple[str, ...] = (
    "Monthly operating system patching",
    "Firewall rule update for the payments gateway",
    "Antivirus definitions rollout",
    "Branch router firmware upgrade",
    "Certificate renewal on the web gateway",
    "Database index maintenance on reporting",
)
# (urgency, impact) per priority, as the matrix gives it (classification._ROWS).
PRIORITY_INPUTS: Mapping[str, tuple[tuple[str, str], ...]] = {
    "p1": (("critical", "department_or_site"), ("high", "organisation")),
    "p2": (("critical", "team"), ("high", "department_or_site"), ("medium", "organisation")),
    "p3": (("high", "one_person"), ("medium", "team"), ("low", "department_or_site")),
    "p4": (("low", "one_person"), ("medium", "one_person"), ("low", "team")),
}
PRIORITY_SHARES: tuple[tuple[str, float], ...] = (
    ("p1", 0.05),
    ("p2", 0.15),
    ("p3", 0.50),
    ("p4", 0.30),
)
# Planned working time to resolve, in hours, within the target, per priority (the showcase's
# policies: P1/P2 resolve in 4 h, network faults in 8 h, the default policy for the rest).
WITHIN_HOURS: Mapping[str, tuple[float, float]] = {
    "p1": (0.5, 3.0),
    "p2": (1.0, 3.5),
    "p3": (1.0, 6.0),
    "p4": (1.0, 7.0),
}
# A breach: elapsed hours past the priority's resolution target in WORKING time, whichever
# working week the sites keep (the default Mon-Fri 09-18, or Sun-Thu 08-17) and from the worst
# start (a working day's last hour before the weekend). The targets: 4 hours for P1 and P2 (the
# showcase's named policy), 3 and 5 business days for P3 and P4 (the default policy). Elapsed
# 26-72 hours missed most P3 and P4 targets: 39 breaches of 79 planned in the 12-month dry run
# (tested against both weeks in tests/test_showcase_history.py).
PAST_HOURS: Mapping[str, tuple[float, float]] = {
    "p1": (80.0, 130.0),
    "p2": (80.0, 130.0),
    "p3": (165.0, 220.0),
    "p4": (225.0, 285.0),
}
CHANGE_OUTCOMES: tuple[tuple[str, float], ...] = (
    ("successful", 0.9),
    ("successful_with_issues", 0.06),
    ("failed", 0.02),
    ("backed_out", 0.02),
)


@dataclass(frozen=True)
class Planned:
    """One history record: what it is, when it starts and how long it takes."""

    kind: str  # incident | request | change
    month: str  # yyyy-mm
    n: int  # its number in the month and kind
    start: datetime  # where its creation lands
    hours: float  # planned time to resolve (incidents and requests)
    subject: str
    group: str = ""
    priority: str = "p4"
    urgency: str = "low"
    impact: str = "one_person"
    breach: bool = False
    closed: bool = False
    major: bool = False
    persona: bool = False  # raised by a requester who can sign in
    pick: int = 0  # picks a requester, site, category, technician (deterministic)
    outcome: str = "successful"  # a change's implementation outcome

    @property
    def key(self) -> tuple[str, ...]:
        """The parts of its Idempotency-Key."""
        return ("history", self.month, self.kind, str(self.n))


def _months(now: datetime, months: int) -> list[datetime]:
    """The first day of each of the `months` whole months before `now`'s, oldest first."""
    first = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    found: list[datetime] = []
    for back in range(months, 0, -1):
        year, month = first.year, first.month - back
        while month < 1:
            year, month = year - 1, month + 12
        found.append(first.replace(year=year, month=month))
    return found


def _weighted(rng: random.Random, choices: Sequence[tuple[str, float]]) -> str:
    roll, total = rng.random(), 0.0
    for code, share in choices:
        total += share
        if roll < total:
            return code
    return choices[-1][0]


# The trend: the busiest month is TAPER_FULL and each month before it a twelfth quieter, down to
# 60% (a fixed calendar, so the same month always plans the same records).
TAPER_FULL = (2026, 11)


def _taper(month_start: datetime) -> float:
    behind = (TAPER_FULL[0] - month_start.year) * 12 + TAPER_FULL[1] - month_start.month
    return 0.6 + 0.4 * min(1.0, max(0.0, (12 - behind) / 12))


def _working_moment(rng: random.Random, month_start: datetime) -> datetime:
    """A weekday in the month (Sunday to Thursday, the bank's week) between 08:00 and 16:00."""
    while True:
        day = month_start + timedelta(days=rng.randrange(28), hours=8 + rng.random() * 8)
        if day.weekday() not in (4, 5):  # Friday and Saturday off
            return day


def plan(now: datetime, months: int = MONTHS_DEFAULT) -> list[Planned]:
    """Every history record for the `months` before `now`'s month, oldest month first. Pure.

    The same `now` month and `months` give the same plan, so its keys are stable across runs.
    """
    if not 1 <= months <= MONTHS_MAX:
        msg = f"history months must be within 1..{MONTHS_MAX}"
        raise ValueError(msg)
    starts = _months(now, months)
    out: list[Planned] = []
    for month_start in starts:
        tag = month_start.strftime("%Y-%m")
        # Stable across runs on different days (lane B's #1086 review): pass 2 finds the last
        # run's records by their planned starts, so a month's plan never depends on where the
        # month sits in the window. One stream per kind (a month's incident count never moves its
        # requests), and the trend fixed by the calendar month, not by the window.
        rng = random.Random(f"showcase-history-{tag}-incident")  # noqa: S311 - demo data
        taper = _taper(month_start)
        major_month = (month_start.year * 12 + month_start.month) % MAJOR_EVERY == 0
        major_given = False
        for n in range(round(INCIDENTS_PER_MONTH * taper)):
            subject, group = INCIDENT_SUBJECTS[rng.randrange(len(INCIDENT_SUBJECTS))]
            priority = _weighted(rng, PRIORITY_SHARES)
            urgency, impact = rng.choice(PRIORITY_INPUTS[priority])
            breach = rng.random() < BREACH_SHARE
            start = _working_moment(rng, month_start)
            # A breach still resolved before now (a run early in a month would otherwise resolve
            # last month's late breaches in the future): too late in its month, it meets instead.
            breach = breach and start + timedelta(hours=PAST_HOURS[priority][1] + 1) < now
            low, high = PAST_HOURS[priority] if breach else WITHIN_HOURS[priority]
            major = major_month and not major_given and priority == "p1"
            major_given = major_given or major
            out.append(
                Planned(
                    "incident",
                    tag,
                    n,
                    start,
                    round(rng.uniform(low, high), 2),
                    subject,
                    group,
                    priority,
                    urgency,
                    impact,
                    breach=breach,
                    closed=rng.random() < CLOSED_SHARE,
                    major=major,
                    persona=rng.random() < PERSONA_SHARE,
                    pick=rng.randrange(1 << 30),
                )
            )
        rng = random.Random(f"showcase-history-{tag}-request")  # noqa: S311 - demo data
        for n in range(round(REQUESTS_PER_MONTH * taper)):
            out.append(  # noqa: PERF401 - draws from one generator in order
                Planned(
                    "request",
                    tag,
                    n,
                    _working_moment(rng, month_start),
                    round(rng.uniform(4.0, 40.0), 2),
                    REQUEST_SUBJECTS[rng.randrange(len(REQUEST_SUBJECTS))],
                    closed=rng.random() < CLOSED_SHARE,
                    pick=rng.randrange(1 << 30),
                )
            )
        rng = random.Random(f"showcase-history-{tag}-change")  # noqa: S311 - demo data
        for n in range(CHANGES_PER_MONTH):
            out.append(  # noqa: PERF401 - draws from one generator in order
                Planned(
                    "change",
                    tag,
                    n,
                    _working_moment(rng, month_start),
                    round(rng.uniform(1.0, 6.0), 2),
                    CHANGE_SUBJECTS[rng.randrange(len(CHANGE_SUBJECTS))],
                    outcome=_weighted(rng, CHANGE_OUTCOMES),
                    pick=rng.randrange(1 << 30),
                )
            )
    return out


@dataclass
class HistoryMade:
    """What this run made: each record's id with its plan (only records made now)."""

    incidents: list[tuple[uuid.UUID, Planned]] = field(default_factory=list)
    requests: list[tuple[uuid.UUID, Planned]] = field(default_factory=list)
    changes: list[tuple[uuid.UUID, Planned]] = field(default_factory=list)
    majors: int = 0

    @property
    def all(self) -> list[tuple[uuid.UUID, Planned]]:
        """Every record made now."""
        return [*self.incidents, *self.requests, *self.changes]


@dataclass(frozen=True)
class Cast:
    """Who the history's records are for and by: ids as the API answers them."""

    requesters: Sequence[str]  # everyone who raises (people of every site)
    personas: Sequence[str]  # requesters who can sign in (they answer surveys)
    technicians: Mapping[str, Sequence[str]]  # group name -> its technicians
    groups: Mapping[str, str]  # group name -> id
    signed_in: frozenset[str]  # technicians who can sign in (they work their own records)
    approver: str  # decides requests waiting for a manager's or an administrator's approval


def _pick(options: Sequence[str], pick: int) -> str:
    return options[pick % len(options)]


# VMQA-56: each record's category from what it is about (the default tree's leaf codes,
# work_items.domain.types.DEFAULT_CATEGORIES), else from its group: "Open by category" shows real
# categories, never one "Not set". Words in the seed's English and Arabic subjects.
CATEGORY_WORDS: tuple[tuple[str, str], ...] = (
    ("wi-fi", "wifi"),
    ("wifi", "wifi"),
    ("vpn", "vpn"),
    ("internet", "internet"),
    ("الشبكة", "wired_network"),
    ("network", "wired_network"),
    ("phone extension", "wired_network"),
    ("printer", "printer"),
    ("الطابعة", "printer"),
    ("password", "password"),
    ("two-factor", "account"),
    ("account", "account"),
    ("access", "permissions"),
    ("صلاحية", "permissions"),
    ("outlook", "email"),
    ("e-mail", "email"),
    ("mailbox", "email"),
    ("البريد", "email"),
    ("teams", "office_apps"),
    ("calendar", "office_apps"),
    ("laptop", "laptop_or_desktop"),
    ("desktop", "laptop_or_desktop"),
    ("monitor", "peripheral"),
    ("keyboard", "peripheral"),
    ("headset", "peripheral"),
    ("hdmi", "peripheral"),
    ("phone", "phone_or_mobile"),
    ("antivirus", "operating_system"),
    ("update", "operating_system"),
    ("erp", "business_app"),
    ("crm", "business_app"),
    ("dashboard", "business_app"),
    ("expense", "business_app"),
    ("payroll", "business_app"),
)
GROUP_CATEGORY: Mapping[str, str] = {
    "Network and access": "wired_network",
    "Business applications": "business_app",
    "Service desk": "office_apps",
}


def known_id(field_name: str, known: Mapping[str, str], key: str | None) -> dict[str, str]:
    """`{field_name: id}` when the tenant has the thing `key` names, else nothing sent."""
    found = None if key is None else known.get(key)
    return {} if found is None else {field_name: found}


def category_code(subject: str, group: str) -> str | None:
    """The default tree's leaf code a record is about: its words first, else its group's."""
    text = subject.casefold()
    for word, code in CATEGORY_WORDS:
        if word in text:
            return code
    return GROUP_CATEGORY.get(group)


async def category_ids(api: Api) -> dict[str, str]:
    """The tenant's enabled incident categories by code (only the seeded nodes have one)."""
    found = await api.call("GET", "/api/v1/incidents/categories")
    nodes = found if isinstance(found, list) else found.get("items", [])
    return {str(n["code"]): str(n["id"]) for n in nodes if n.get("code") and not n.get("disabled")}


async def _incident(  # noqa: PLR0913 - the step's inputs, explicit
    api: Api,
    *,
    rules: Rules,
    cast: Cast,
    categories: Mapping[str, str],
    sites: Sequence[str],
    planned: Planned,
    key: str,
) -> uuid.UUID | None:
    """Made, assigned and worked now (resolved after the date step ages it); None if replayed."""
    requester = _pick(cast.personas if planned.persona else cast.requesters, planned.pick)
    made_before = len(api.made)  # type: ignore[attr-defined]  # the seed's Api keeps its list
    record = await api.call(
        "POST",
        "/api/v1/incidents",
        json={
            "subject": planned.subject,
            "requester_id": requester,
            "urgency": planned.urgency,
            "impact": planned.impact,
            # A client chooses only these two (REQ-INC-005 AC3); the rest are set by entry points.
            "channel": ("phone", "walk_up")[planned.pick % 2],
            "description": f"<p>{planned.subject}.</p>",
            **known_id("category_id", categories, category_code(planned.subject, planned.group)),
            **({"site_id": _pick(sites, planned.pick >> 7)} if sites else {}),
        },
        idempotency=key,
    )
    if len(api.made) == made_before:  # type: ignore[attr-defined]  # a replay: made before
        return None
    pool = cast.technicians[planned.group]
    technician = _pick(pool, planned.pick >> 5)
    record = await api.call(
        "POST",
        f"/api/v1/incidents/{record['id']}/assign",
        json={
            "group_id": cast.groups[planned.group],
            "technician_id": technician,
            **rules.reason("assign", record["status"]),
            **(
                _reassign(rules)
                if record.get("group_id") not in (None, cast.groups[planned.group])
                else {}
            ),
        },
        version=record["version"],
    )
    worker = api.as_user(uuid.UUID(technician)) if technician in cast.signed_in else api
    record = await _act(worker, rules, record, "start_work")
    await worker.call(
        "POST",
        f"/api/v1/incidents/{record['id']}/conversation",
        json={"kind": "reply", "body": "<p>Looking into it now.</p>"},
        idempotency=f"{key}/reply",
    )
    if planned.major:
        fresh = await api.call("GET", f"/api/v1/incidents/{record['id']}")
        await api.call(
            "POST",
            f"/api/v1/incidents/{record['id']}/major",
            json={"reason": "Several branches affected at once."},
            version=fresh["version"],
        )
    return uuid.UUID(str(record["id"]))


def _reassign(rules: Rules) -> dict[str, Any]:
    reassign = getattr(rules, "reassign_reason", None)
    return dict(reassign()) if callable(reassign) else {}


async def _act(
    worker: Api,
    rules: Rules,
    record: Mapping[str, Any],
    action: str,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    moved = await worker.call(
        "POST",
        f"/api/v1/incidents/{record['id']}/actions/{action}",
        json={**rules.reason(action, record["status"]), **(extra or {})},
        version=record["version"],
    )
    return dict(moved)


async def resolve_incidents(
    api: Api, rules: Rules, made: Sequence[tuple[uuid.UUID, Planned]]
) -> None:
    """After the date step aged them: each resolved, and most closed, through the API."""
    for record_id, planned in made:
        record = await api.call("GET", f"/api/v1/incidents/{record_id}")
        record = await _act(
            api,
            rules,
            record,
            "resolve",
            {
                "resolution": "<p>Fixed and confirmed working with the requester.</p>",
                "confirm_open_work": True,
            },
        )
        if planned.closed:
            await _act(
                api,
                rules,
                record,
                "close",
                {
                    "closure_code": rules.closure_codes[0] if rules.closure_codes else None,
                    "confirm_open_work": True,
                },
            )


# Questions the seed's plain answers can't fill: a person, a file, a table, a record or a site
# is someone's real choice (the leaver item asks who leaves). Items asking one are skipped.
UNANSWERABLE = frozenset({"person", "attachment", "table", "asset", "ci", "site"})


def _answerable(item: Mapping[str, Any]) -> bool:
    """Whether every required question of the item takes a plain answer (`lane_a._answers`)."""
    return not any(
        q.get("required") and q.get("kind") in UNANSWERABLE for q in item.get("questions") or []
    )


async def _request(  # noqa: PLR0913 - the step's inputs, explicit
    api: Api,
    *,
    approver: Api,
    rules: Rules,
    cast: Cast,
    items: Sequence[Mapping[str, Any]],
    planned: Planned,
    key: str,
) -> uuid.UUID | None:
    """A request through an approving item, approved and in progress; None if replayed."""
    item = items[planned.pick % len(items)]
    made_before = len(api.made)  # type: ignore[attr-defined]  # the seed's Api keeps its list
    record = await api.call(
        "POST",
        lane_a.SR,
        json={
            "subject": planned.subject,
            "requester_id": _pick(cast.requesters, planned.pick),
            "catalog_item_id": item["id"],
            "answers": lane_a._answers(item),  # noqa: SLF001 - the seed's own helper
        },
        idempotency=key,
    )
    if len(api.made) == made_before:  # type: ignore[attr-defined]  # a replay
        return None
    record_id = str(record["id"])
    await lane_a._decide((approver, api), record_id, "approve")  # noqa: SLF001 - as above
    fresh = await api.call("GET", f"{lane_a.SR}/{record_id}")
    if fresh.get("technician_id") is None:
        group = "Service desk"
        await api.call(
            "POST",
            f"{lane_a.SR}/{record_id}/assign",
            json={
                "group_id": cast.groups[group],
                "technician_id": _pick(cast.technicians[group], planned.pick >> 5),
                **rules.reason("assign", fresh["status"]),
            },
            version=fresh["version"],
        )
    await lane_a._move(api, rules, record_id, "start_work")  # noqa: SLF001 - as above
    return uuid.UUID(record_id)


async def resolve_requests(
    api: Api, rules: Rules, made: Sequence[tuple[uuid.UUID, Planned]]
) -> None:
    """After the date step aged them: each fulfilled, and most closed, through the API."""
    for record_id, planned in made:
        await lane_a._move(  # noqa: SLF001 - the seed's own helper
            api,
            rules,
            str(record_id),
            "resolve",
            {"resolution": "<p>Delivered and set up.</p>", "confirm_open_work": True},
        )
        if planned.closed:
            await lane_a._move(  # noqa: SLF001 - as above
                api,
                rules,
                str(record_id),
                "close",
                {
                    "closure_code": rules.closure_codes[0] if rules.closure_codes else None,
                    "confirm_open_work": True,
                },
            )


# The moves a standard change makes after it is accepted (REQ-CHG-006: approved at creation),
# by its implementation's outcome (REQ-CHG-032): failed and backed-out ones go to the review.
CHANGE_MOVES: Mapping[str, tuple[str, ...]] = {
    "successful": ("implementation_in_progress", "implementation_implemented", "closure_closed"),
    "successful_with_issues": (
        "implementation_in_progress",
        "implementation_implemented",
        "closure_closed",
    ),
    "failed": (
        "implementation_in_progress",
        "implementation_failed",
        "review_in_review",
        "review_complete",
        "closure_closed",
    ),
    "backed_out": (
        "implementation_in_progress",
        "implementation_backed_out",
        "review_in_review",
        "review_complete",
        "closure_closed",
    ),
}
REASONED = frozenset({"implementation_failed", "implementation_backed_out"})
# What went wrong, for every outcome but a clean success (a failed one must say).
ISSUES: Mapping[str, str] = {
    "successful_with_issues": "Two branch printers needed their drivers reinstalled afterwards.",
    "failed": "The post-change checks failed: the service did not start on the new version.",
    "backed_out": "Backed out within the window after the payment gateway timed out.",
}


async def _change(
    api: Api, *, cast: Cast, rules: Rules, planned: Planned, key: str
) -> uuid.UUID | None:
    """A standard change, implemented to its planned outcome and closed; None if replayed."""
    made_before = len(api.made)  # type: ignore[attr-defined]  # the seed's Api keeps its list
    record = await api.call(
        "POST",
        CHANGES,
        json={
            "subject": planned.subject,
            "requester_id": cast.approver,
            "change_type": "standard",
            "description": f"<p>{planned.subject}.</p>",
            **known_id("group_id", cast.groups, CHANGE_GROUPS.get(planned.subject)),
        },
        idempotency=key,
    )
    if len(api.made) == made_before:  # type: ignore[attr-defined]  # a replay
        return None
    record_id = str(record["id"])
    for target in CHANGE_MOVES[planned.outcome]:
        fresh = await api.call("GET", f"{CHANGES}/{record_id}")
        if fresh["status"] == target:
            continue  # a completing status already moved on to here
        if target == "closure_closed" and fresh["status"] == "review_in_review":
            # An outcome that needs a review (with issues, say) lands in it by itself: complete
            # the review before closing, as the life cycle asks (review -> complete -> closure).
            await api.call(
                "POST",
                f"{CHANGES}/{record_id}/moves",
                # Complete is a completing status: it moves on into closure, which asks for a code.
                json={
                    "to_status": "review_complete",
                    **({"closure_code": rules.closure_codes[0]} if rules.closure_codes else {}),
                },
                version=fresh["version"],
            )
            fresh = await api.call("GET", f"{CHANGES}/{record_id}")
            if fresh["status"] == target:
                continue
        if target == "implementation_implemented" or target in REASONED:
            # If-Match here is the stage row's own version (0 before anything is set), not the
            # change's.
            stages = await api.call("GET", f"{CHANGES}/{record_id}/schedule")
            stage = next((s for s in stages if s["stage"] == "implementation"), None)
            if stage is not None and stage.get("outcome") != planned.outcome:
                await api.call(
                    "PATCH",
                    f"{CHANGES}/{record_id}/schedule/implementation",
                    json={
                        "outcome": planned.outcome,
                        # REQ-REL-028 AC1: a failed outcome says what went wrong.
                        **(
                            {"issues": ISSUES[planned.outcome]} if planned.outcome in ISSUES else {}
                        ),
                    },
                    version=stage["version"],
                )
            fresh = await api.call("GET", f"{CHANGES}/{record_id}")
        await api.call(
            "POST",
            f"{CHANGES}/{record_id}/moves",
            json={
                "to_status": target,
                **(
                    {"reason_text": "Rolled back after the checks failed."}
                    if target in REASONED
                    else {}
                ),
                **(
                    {"closure_code": rules.closure_codes[0]}
                    if target in {"closure_closed", "review_complete"} and rules.closure_codes
                    else {}
                ),
            },
            version=fresh["version"],
        )
    return uuid.UUID(record_id)


async def ensure_history(  # noqa: PLR0913 - the step's inputs, explicit
    api: Api,
    *,
    approver: Api,
    rules: Rules,
    request_rules: Rules,
    change_rules: Rules,
    cast: Cast,
    plans: Sequence[Planned],
    key: Any,  # noqa: ANN401 - the profile's key function (str parts -> Idempotency-Key)
) -> HistoryMade:
    """Make every planned record not made before: incidents and requests worked, changes done."""
    made = HistoryMade()
    categories = await category_ids(api)
    # Every site the tenant has, whoever raises it (the coordinator: across all sites).
    sites = sorted(str(s["id"]) for s in await api.call("GET", "/api/v1/organization/sites"))
    items = [
        i
        for i in await api.call("GET", "/api/v1/catalog/items", params={"status": "published"})
        if i.get("approval") and _answerable(i)
    ]
    for planned in plans:
        if planned.kind == "incident":
            found = await _incident(
                api,
                rules=rules,
                cast=cast,
                categories=categories,
                sites=sites,
                planned=planned,
                key=key(*planned.key),
            )
            if found is not None:
                made.incidents.append((found, planned))
                made.majors += planned.major
        elif planned.kind == "request" and items:
            found = await _request(
                api,
                approver=approver,
                rules=request_rules,
                cast=cast,
                items=items,
                planned=planned,
                key=key(*planned.key),
            )
            if found is not None:
                made.requests.append((found, planned))
        elif planned.kind == "change":
            found = await _change(
                api, cast=cast, rules=change_rules, planned=planned, key=key(*planned.key)
            )
            if found is not None:
                made.changes.append((found, planned))
    return made


# --- satisfaction (coordinator, 12-25: two passes) ----------------------------------------------
# Pass 1 (this run): one published, enabled survey for incidents and requests, before the history
# closes, so the platform's own consumer sends an invite as each closes (mail goes to the stack's
# mail sink). Pass 2 (the next run of the same command): the sign-in requesters answer theirs
# through the portal, and each answer is placed just after its record was resolved. So the
# satisfaction tile fills only after the second run.

SURVEYS = "/api/v1/surveys/definitions"
PORTAL_SURVEYS = "/api/v1/portal/surveys"
CSAT_NAME = "Service satisfaction"
CSAT_QUESTION = "overall"
# Best first; codes stay, labels in the three languages.
CSAT_SCALE: tuple[tuple[str, dict[str, str]], ...] = (
    ("very_satisfied", {"en": "Very satisfied", "ar": "راضٍ جدًا", "ur": "بہت مطمئن"}),
    ("satisfied", {"en": "Satisfied", "ar": "راضٍ", "ur": "مطمئن"}),
    ("neutral", {"en": "Neither", "ar": "محايد", "ur": "نہ مطمئن نہ غیر مطمئن"}),
    ("dissatisfied", {"en": "Dissatisfied", "ar": "غير راضٍ", "ur": "غیر مطمئن"}),
    (
        "very_dissatisfied",
        {"en": "Very dissatisfied", "ar": "غير راضٍ إطلاقًا", "ur": "بالکل غیر مطمئن"},
    ),
)
# How answers spread, in percent per level (best first): a record that missed its target is
# rated lower, so the tile tells the same story as the SLA one.
CSAT_SHARES_MET = (45, 35, 12, 5, 3)
CSAT_SHARES_BREACHED = (10, 25, 30, 20, 15)
CSAT_EXPIRY_DAYS = 30  # long enough for the second run to come a few days later


def csat_definition() -> dict[str, Any]:
    """The survey the seed publishes (DefinitionIn's shape)."""
    return {
        "names": {"en": CSAT_NAME, "ar": "الرضا عن الخدمة", "ur": "خدمت سے اطمینان"},
        "record_types": ["incident", "service_request"],
        "scale": [{"code": code, "label": label} for code, label in CSAT_SCALE],
        "questions": [
            {
                "key": CSAT_QUESTION,
                "kind": "rating",
                "label": {
                    "en": "How satisfied are you with how this was handled?",
                    "ar": "ما مدى رضاك عن طريقة التعامل مع هذا الطلب؟",
                    "ur": "آپ اس معاملے کو نمٹانے کے طریقے سے کتنے مطمئن ہیں؟",
                },
                "required": True,
            }
        ],
        "rules": {"mode": "every", "cooldown_days": 0, "expiry_days": CSAT_EXPIRY_DAYS},
        "low_rating_level": "dissatisfied",
    }


async def ensure_csat(api: Api, key: str) -> int:
    """Publish and enable the survey once; one of that name found is left exactly as it is."""
    found = await api.call("GET", SURVEYS, params={"record_type": "incident"})
    if any((d.get("names") or {}).get("en") == CSAT_NAME for d in found):
        return 0
    made = await api.call("POST", SURVEYS, json=csat_definition(), idempotency=key)
    published = await api.call("POST", f"{SURVEYS}/{made['id']}/publish", version=made["version"])
    await api.call("POST", f"{SURVEYS}/{made['id']}/enable", version=published["version"])
    return 1


def rating_for(record_id: uuid.UUID, *, breached: bool) -> str:
    """The level a record's requester gives: fixed per record, lower when it breached."""
    shares = CSAT_SHARES_BREACHED if breached else CSAT_SHARES_MET
    point = record_id.int % 100
    for (code, _), share in zip(CSAT_SCALE, shares, strict=True):
        if point < share:
            return code
        point -= share
    return CSAT_SCALE[-1][0]


async def answer_csat(
    personas: Sequence[Api], history: Mapping[uuid.UUID, bool]
) -> list[uuid.UUID]:
    """Each sign-in requester answers their open invites on history records.

    `history`: record id -> whether it breached. Others' invites, and invites on any other
    record, are left alone. Returns the invites answered now (an answered one is no longer
    open, so a re-run answers none).
    """
    answered: list[uuid.UUID] = []
    for persona in personas:
        for invite in await persona.call("GET", PORTAL_SURVEYS):
            record = uuid.UUID(str(invite["work_item_id"]))
            if record not in history:
                continue
            level = rating_for(record, breached=history[record])
            await persona.call(
                "POST",
                f"{PORTAL_SURVEYS}/{invite['invite_id']}/answer",
                json={"answers": {CSAT_QUESTION: level}},
            )
            answered.append(uuid.UUID(str(invite["invite_id"])))
    return answered
