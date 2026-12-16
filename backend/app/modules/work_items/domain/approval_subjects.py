"""Approvals for other records (ADR-060): the subject, its stages and its kind's policy.

Pure domain code, no I/O. The owning module (procurement, assets) says who must approve; the
engine runs the stages with the shared rules (any, all, majority; the tie chair) and enforces
the kind's policy, never the caller (ADR-060 §5).
"""

import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.modules.work_items.domain.approvals import LevelRule

WORK_ITEM = "work_item"  # the engine's own kind: every work-item path stays as it was
KIND_PATTERN = r"^[a-z][a-z_]{1,39}$"
TITLE_MAX = 300
DISPLAY_ID_MAX = 40
STAGES_MAX = 10
APPROVERS_MAX = 50


@dataclass(frozen=True, slots=True)
class ApprovalSubject:
    """What an approval is about (ADR-060 §1).

    The own side (D-216, §5): who raised it and, where the kind has one, whom it is for. Both are
    stored on every row, as the engine enforces the policy with them. `title` and `display_id`
    are what the inbox shows without the owning module (§8), as at request time.
    """

    kind: str
    id: uuid.UUID
    title: str
    display_id: str
    requester_id: uuid.UUID
    for_id: uuid.UUID | None = None

    def own_side(self) -> frozenset[uuid.UUID]:
        """The people who may never approve a money kind's subject."""
        return frozenset(p for p in (self.requester_id, self.for_id) if p is not None)


@dataclass(frozen=True, slots=True)
class StageSpec:
    """One stage: its approvers (people, already resolved from any role or group) and rule."""

    approvers: tuple[uuid.UUID, ...]
    rule: LevelRule = LevelRule.ANY

    def as_json(self) -> dict[str, Any]:
        """As kept in `subject_plan` until the stage opens."""
        return {"approvers": [str(a) for a in self.approvers], "rule": self.rule.value}

    @classmethod
    def of_json(cls, value: Mapping[str, Any]) -> "StageSpec":
        """From `subject_plan`."""
        return cls(
            approvers=tuple(uuid.UUID(str(a)) for a in value.get("approvers", [])),
            rule=LevelRule(str(value.get("rule", LevelRule.ANY))),
        )


@dataclass(frozen=True, slots=True)
class SubjectPolicy:
    """A kind's policy (ADR-060 §5).

    `money`: the requester, or anyone deciding for them, never approves, directly or through an
    approver group, whatever a row's `self_approval` says; nothing is approved automatically; no
    bulk decisions (§7). `audit_action`: the kind's refusal audit action.
    """

    money: bool
    audit_action: str


def subject_problems(subject: ApprovalSubject, stages: Sequence[StageSpec]) -> list[str]:
    """Why a request cannot open (codes; empty when it can). The caller's mistakes, not users'."""
    problems: list[str] = []
    if subject.kind == WORK_ITEM or not re.fullmatch(KIND_PATTERN, subject.kind):
        problems.append("approval_subject_kind")
    if not subject.title.strip() or len(subject.title) > TITLE_MAX:
        problems.append("approval_subject_title")
    if not subject.display_id.strip() or len(subject.display_id) > DISPLAY_ID_MAX:
        problems.append("approval_subject_display_id")
    if not stages or len(stages) > STAGES_MAX:
        problems.append("approval_stages")
    elif any(len(s.approvers) > APPROVERS_MAX for s in stages):
        problems.append("approval_stage_approvers")
    return problems


def stage_approvers(
    stage: StageSpec, subject: ApprovalSubject, policy: SubjectPolicy
) -> tuple[list[uuid.UUID], bool]:
    """The people a stage opens for, and whether it must go to the administrators instead.

    A money kind's own side never holds a row, even as a group's member (§5, at opening): they
    are dropped. A stage left with nobody (its only approver was the requester, or it named
    nobody) goes to the administrators, never approved automatically.
    """
    people = list(dict.fromkeys(stage.approvers))
    if policy.money:
        people = [p for p in people if p not in subject.own_side()]
    return people, not people


def own_side_decides(
    decider: uuid.UUID,
    on_behalf_of: uuid.UUID | None,
    own_side: Iterable[uuid.UUID],
) -> bool:
    """Whether a decision comes from the subject's own side (§5).

    The actual decider, or the person they decide for as a delegate.
    """
    side = set(own_side)
    return decider in side or (on_behalf_of is not None and on_behalf_of in side)
