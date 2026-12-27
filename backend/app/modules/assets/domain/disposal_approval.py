"""Disposal approval's pure rules (WP-065 B9; D-232, REQ-AST-064). No I/O.

- **The setting:** `off` (today's one-step disposal, unchanged), `all` assets, or the assets of
  listed `product_types`. A listed type covers its whole subtree (the type tree, migration 0140),
  resolved when a request is raised or a disposal is tried, so a type added under a listed one
  later is covered too (lane A's review, item 2).
- **The stages:** each names people, groups or roles and a rule (any, all, majority), like
  purchase order limits without amounts; a stage naming nobody can't be saved. Who they are is
  resolved by the service when a request is raised (never here).
- **A request's life:** pending → approved or rejected (by the approvers), withdrawn (by an asset
  manager), or voided (the asset was disposed another way, or restored); approved → completed
  (disposed with the approved values) or withdrawn or voided. One open (pending or approved)
  request per asset.
"""

import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.modules.assets.domain.catalogue import Problem

STAGES_MAX = 5
APPROVERS_MAX = 20  # people, groups and roles named on one stage, together
PRODUCT_TYPES_MAX = 200


class DisposalApprovalMode(StrEnum):
    """Which assets need an approved request before they are disposed of."""

    OFF = "off"
    ALL = "all"
    PRODUCT_TYPES = "product_types"


class DisposalRequestStatus(StrEnum):
    """Where a disposal request stands (`asset_disposal_request_status.<code>`)."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"
    COMPLETED = "completed"
    VOIDED = "voided"


class DisposalStageRule(StrEnum):
    """How a stage decides (the approval engine's level rules)."""

    ANY = "any"
    ALL = "all"
    MAJORITY = "majority"


# One per asset at a time (the partial unique index of migration 0299).
OPEN_STATUSES = frozenset({DisposalRequestStatus.PENDING, DisposalRequestStatus.APPROVED})

_MOVES: Mapping[DisposalRequestStatus, frozenset[DisposalRequestStatus]] = {
    DisposalRequestStatus.PENDING: frozenset(
        {
            DisposalRequestStatus.APPROVED,
            DisposalRequestStatus.REJECTED,
            DisposalRequestStatus.WITHDRAWN,
            DisposalRequestStatus.VOIDED,
        }
    ),
    DisposalRequestStatus.APPROVED: frozenset(
        {
            DisposalRequestStatus.COMPLETED,
            DisposalRequestStatus.WITHDRAWN,
            DisposalRequestStatus.VOIDED,
        }
    ),
}


def can_move(current: DisposalRequestStatus, target: DisposalRequestStatus) -> bool:
    """Whether a request may go from `current` to `target` (closed ones never move again)."""
    return target in _MOVES.get(current, frozenset())


@dataclass(frozen=True, slots=True)
class DisposalStage:
    """One stage of the setting: who approves (as named, not yet resolved) and how."""

    people: tuple[uuid.UUID, ...] = ()
    groups: tuple[uuid.UUID, ...] = ()
    roles: tuple[uuid.UUID, ...] = ()
    rule: DisposalStageRule = DisposalStageRule.ANY

    def named(self) -> int:
        """How many people, groups and roles the stage names."""
        return len(self.people) + len(self.groups) + len(self.roles)


def _ids(value: object) -> tuple[uuid.UUID, ...]:
    if not isinstance(value, list | tuple):
        return ()
    return tuple(dict.fromkeys(uuid.UUID(str(v)) for v in value))


def stages_of(value: Sequence[Mapping[str, Any]] | None) -> tuple[DisposalStage, ...]:
    """Stages as stored (JSONB) or sent: [{people, groups, roles, rule}]."""
    return tuple(
        DisposalStage(
            people=_ids(stage.get("people")),
            groups=_ids(stage.get("groups")),
            roles=_ids(stage.get("roles")),
            rule=DisposalStageRule(str(stage.get("rule") or DisposalStageRule.ANY)),
        )
        for stage in value or ()
    )


def stages_json(stages: Sequence[DisposalStage]) -> list[dict[str, Any]]:
    """Stages as stored."""
    return [
        {
            "people": [str(p) for p in s.people],
            "groups": [str(g) for g in s.groups],
            "roles": [str(r) for r in s.roles],
            "rule": s.rule.value,
        }
        for s in stages
    ]


def settings_problems(
    mode: DisposalApprovalMode,
    stages: Sequence[DisposalStage],
    product_type_ids: Collection[uuid.UUID],
) -> list[Problem]:
    """Why the setting can't be saved, field by field (all at once).

    Switched on, it needs at least one stage, and every stage names someone (the engine would
    otherwise route an empty stage to the approval administrators: an admin's typo should not
    send every disposal there). Per product type, it needs at least one type.
    """
    problems: list[Problem] = []
    if len(stages) > STAGES_MAX:
        problems.append(Problem("stages", "out_of_range", (("min", 1), ("max", STAGES_MAX))))
    for index, stage in enumerate(stages):
        if stage.named() == 0:
            problems.append(Problem(f"stages.{index}", "asset_disposal_stage_no_approvers"))
        elif stage.named() > APPROVERS_MAX:
            problems.append(
                Problem(f"stages.{index}", "out_of_range", (("min", 1), ("max", APPROVERS_MAX)))
            )
    if mode is not DisposalApprovalMode.OFF and not stages:
        problems.append(Problem("stages", "asset_disposal_no_stages"))
    if mode is DisposalApprovalMode.PRODUCT_TYPES and not product_type_ids:
        problems.append(Problem("product_type_ids", "asset_disposal_no_product_types"))
    if len(product_type_ids) > PRODUCT_TYPES_MAX:
        problems.append(
            Problem("product_type_ids", "out_of_range", (("min", 1), ("max", PRODUCT_TYPES_MAX)))
        )
    return problems


def in_subtree(
    type_id: uuid.UUID,
    parents: Mapping[uuid.UUID, uuid.UUID | None],
    listed: Collection[uuid.UUID],
) -> bool:
    """Whether `type_id` is a listed type or sits anywhere under one (walks up the tree).

    `parents` maps each product type to its parent (None at a root). A loop in the data (never
    expected: the catalogue refuses one) ends the walk instead of hanging.
    """
    seen: set[uuid.UUID] = set()
    node: uuid.UUID | None = type_id
    while node is not None and node not in seen:
        if node in listed:
            return True
        seen.add(node)
        node = parents.get(node)
    return False


def covered_types(
    parents: Mapping[uuid.UUID, uuid.UUID | None], listed: Iterable[uuid.UUID]
) -> frozenset[uuid.UUID]:
    """Every type the listed ones cover: themselves and all their descendants."""
    wanted = frozenset(listed)
    return frozenset(t for t in parents if in_subtree(t, parents, wanted)) | wanted


def applies(
    mode: DisposalApprovalMode,
    type_id: uuid.UUID,
    parents: Mapping[uuid.UUID, uuid.UUID | None],
    listed: Collection[uuid.UUID],
) -> bool:
    """Whether disposing of an asset of `type_id` needs an approved request under the setting."""
    if mode is DisposalApprovalMode.ALL:
        return True
    if mode is DisposalApprovalMode.PRODUCT_TYPES:
        return in_subtree(type_id, parents, listed)
    return False
