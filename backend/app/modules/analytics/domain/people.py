"""Measures about one named person are protected (REQ-DSH-040). Pure, no I/O.

A report is "per person" when a person field (every `reference="user"` dimension unless its
source opts it out, `Dimension.is_person`) meets a protected figure: a protected measure, or a
filter or grouping on a protected field. The protected figures are performance (D-204, Haider
2026-12-04): SLA breaches and compliance, response and resolution times, reopens, a change's or
release's outcome and timeliness, survey scores. Plain workload ("open incidents by technician")
is not protected.

Fields are protected as well as measures (lane B's review): "count where resolution_breached"
grouped by technician gives the breach count back without naming the measure.

Who may see a per-person report (`reports.view_people_measures`):
- at "all": everyone's figures;
- at "group": the records of their own support groups (`group_id IN` their groups). The rule
  reads the record's group, not the person's: a manager sees an outside technician's figures on
  their own groups' records, and nothing of other groups' records (lane C's note);
  A source with no `group_id` (releases, CIs) cannot be narrowed that way, so "group" is
  refused there like no right at all (safe; lane C's note);
- otherwise: only their own figures, a report pinned to themselves by an AND-ed
  `<person field> eq <their id>` (never an OR, `in`, `ne` or empty test).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any

VIEW_PEOPLE_MEASURES = "reports.view_people_measures"
NOT_PERMITTED = "people_measures_not_permitted"


@dataclass(frozen=True)
class Protected:
    """An entity's figures that say how one person performed."""

    measures: frozenset[str] = frozenset()
    fields: frozenset[str] = frozenset()
    # Every figure of the entity is about how someone performed (survey scores): any person
    # field meeting it is per person, whatever the measure.
    everything: bool = False


_SLA_FIELDS = frozenset(
    {
        "first_response_sla_state",
        "resolution_sla_state",
        "first_response_breached",
        "resolution_breached",
        "first_response_due_at",
        "resolution_due_at",
        "reopen_count",
    }
)
_WORK_ITEM = Protected(fields=_SLA_FIELDS)

PROTECTED: Mapping[str, Protected] = MappingProxyType(
    {
        "incident": Protected(
            measures=frozenset(
                {
                    "overdue_count",
                    "reopened_count",
                    "mean_time_to_assign",
                    "mean_time_to_respond",
                    "mean_time_to_resolve",
                    "p90_time_to_resolve",  # as the mean (REQ-RPT-031 AC2)
                    "reopen_rate",
                    "resolution_compliance",
                    "resolution_breached_count",
                    "first_response_compliance",
                    "first_response_breached_count",
                }
            ),
            fields=_SLA_FIELDS,
        ),
        "service_request": _WORK_ITEM,
        "problem": _WORK_ITEM,
        "change": Protected(
            measures=frozenset({"success_rate", "failed_count", "average_implementation_time"}),
            fields=frozenset({"implementation_outcome", "implementation_seconds"}),
        ),
        # Survey scores (the coordinator): their sources name nobody today (D-199/0218 grant no
        # record or requester), so this is the guard for a person field added later.
        "survey_invite": Protected(everything=True),
        "survey_response": Protected(everything=True),
        "survey_answer": Protected(everything=True),
        "release": Protected(
            measures=frozenset(
                {"on_time_rate", "failed_count", "overdue_count", "average_approval_turnaround"}
            ),
            fields=frozenset({"deployed_on_time", "stage_overdue", "approval_turnaround_seconds"}),
        ),
        # Worklogs (REQ-RPT-017, lane B under D-204): hours, billable hours and technician cost
        # per named person are effort and pay figures, not a plain workload count. Per-person
        # needs view_people_measures (own figures without it); by group stays open. Haider to
        # confirm through the coordinator.
        **{
            f"{code}_worklog": Protected(everything=True)
            for code in ("incident", "service_request", "problem", "change", "release")
        },
    }
)


# Entities with no figure about how someone performed: their person fields (an asset's user, a
# CI's owner) give holdings, not scorecards. Every reportable entity is in PROTECTED or here, and
# a test fails for a new one in neither (lane B), so none is open by accident.
NOT_ABOUT_PEOPLE: Mapping[str, str] = MappingProxyType(
    {
        "asset": "holdings per person, not performance",
        "cmdb_ci": "CIs per owner, not performance",
        "cmdb_relationship": "no person field",
        "consumable_stock": "no person field",  # VMQA-87: stock by product and site
        "software_licence": "holdings per person, not performance",  # BID-058: licence owners
    }
)


class Verdict(StrEnum):
    """What a per-person check decides."""

    ALLOWED = "allowed"  # not per person, or the viewer may see everyone's
    OWN_GROUPS = "own_groups"  # run with the records narrowed to the viewer's groups
    REFUSED = "refused"


def _filter_nodes(tree: Any) -> list[dict[str, Any]]:  # noqa: ANN401 - filter DSL JSON tree
    """Every condition in the tree, at any depth."""
    if isinstance(tree, dict):
        if "field" in tree:
            return [tree]
        nodes = tree.get("and") or tree.get("or") or []
        return [found for node in nodes for found in _filter_nodes(node)]
    if isinstance(tree, list):
        return [found for node in tree for found in _filter_nodes(node)]
    return []


def _pinned(tree: Any, fields: frozenset[str], viewer: uuid.UUID) -> frozenset[str]:  # noqa: ANN401 - filter DSL JSON tree
    """The person fields an AND-ed `eq <viewer>` pins to the viewer (top level only)."""
    if not isinstance(tree, dict):
        return frozenset()
    nodes = [tree] if "field" in tree else (tree.get("and") or [])
    return frozenset(
        str(node["field"])
        for node in nodes
        if isinstance(node, dict)
        and node.get("field") in fields
        and node.get("op") == "eq"
        and str(node.get("value")) == str(viewer)
    )


def is_per_person(
    *,
    entity: str,
    persons: frozenset[str],
    measures: Sequence[str],
    group_fields: Sequence[str],
    filter_tree: Any,  # noqa: ANN401 - filter DSL JSON tree
) -> tuple[bool, frozenset[str]]:
    """Whether the definition gives figures about people, and which person fields it uses."""
    protected = PROTECTED.get(entity)
    if protected is None:
        return False, frozenset()
    conditions = _filter_nodes(filter_tree)
    used = {g for g in group_fields if g in persons} | {
        str(c["field"]) for c in conditions if c.get("field") in persons
    }
    if not used:
        return False, frozenset()
    figures = (
        protected.everything
        or any(m in protected.measures for m in measures)
        or any(g in protected.fields for g in group_fields)
        or any(c.get("field") in protected.fields for c in conditions)
    )
    return figures, frozenset(used)


def verdict(  # noqa: PLR0913 - the definition's parts and the viewer, explicit
    *,
    entity: str,
    persons: frozenset[str],
    measures: Sequence[str],
    group_fields: Sequence[str],
    filter_tree: Any,  # noqa: ANN401 - filter DSL JSON tree
    viewer: uuid.UUID | None,
    scope: str | None,
) -> Verdict:
    """May this viewer run this definition, as it is, narrowed to their groups, or not at all."""
    per_person, used = is_per_person(
        entity=entity,
        persons=persons,
        measures=measures,
        group_fields=group_fields,
        filter_tree=filter_tree,
    )
    if not per_person:
        return Verdict.ALLOWED
    if scope == "all":
        return Verdict.ALLOWED
    if scope == "group":
        return Verdict.OWN_GROUPS
    # Their own figures only: every person field it uses is grouped by nobody else and pinned
    # to them (a grouping by a person field pinned to one value shows just that value).
    if viewer is not None and used <= _pinned(filter_tree, persons, viewer):
        return Verdict.ALLOWED
    return Verdict.REFUSED
