"""Dashboards shared by role, group and user, with view or edit rights (REQ-DSH-027, 0223).

`dashboard_shares` is the source of truth for who sees and edits a user-made dashboard:
- **everyone** in the tenant (view only), a **role**, a support **group** or one **user**,
  each with `view` or `edit` (lane B's conditions 1 and 2);
- a share gives the layout, never data: every widget still runs as its viewer, with their own
  scope and rights (REQ-DSH-028, DSH-040; lane B's condition 5).

Who may change the shares (lane B's condition 3): the owner (holding `dashboards.create`) for
user and group shares, `dashboards.share` for everyone and roles, and
`dashboards.manage_defaults` for all. An edit share lets someone change the layout, never the
shares.

Until the contract migration, `dashboards.shared` and `group_id` are kept in step after every
change (lane B's condition 8): shared = an everyone share exists; group_id = the one group share
when it is the only group share and nothing is shared with everyone, else NULL (so
ck_dashboards_group_or_shared holds).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, PermissionDenied, ValidationFailed
from app.modules.analytics.infra.models import Dashboard, DashboardShare
from app.modules.identity_access import Subject, active_staff_user_ids, existing_role_ids
from app.modules.organization import existing_unit_ids

EVERYONE = "everyone"
ROLE = "role"
GROUP = "group"
USER = "user"
KINDS = (EVERYONE, ROLE, GROUP, USER)
VIEW = "view"
EDIT = "edit"
MAX_SHARES = 200  # lane B's condition 6

CREATE = "dashboards.create"
SHARE = "dashboards.share"
MANAGE_DEFAULTS = "dashboards.manage_defaults"


@dataclass(frozen=True)
class ShareSpec:
    """One share as asked for: a principal and a right."""

    kind: str
    principal_id: uuid.UUID | None
    access: str

    @property
    def key(self) -> tuple[str, uuid.UUID | None]:
        """The principal, which a dashboard shares with at most once."""
        return (self.kind, self.principal_id)


def _role_ids(subject: Subject) -> frozenset[uuid.UUID]:
    # Lane B's Subject.role_ids (custom roles have no key); empty for a support session.
    return frozenset(subject.role_ids)


def matches(subject: Subject) -> Any:  # noqa: ANN401 - SQLAlchemy condition
    """The share rows that name `subject`: everyone, them, one of their groups or roles."""
    named = [
        DashboardShare.principal_kind == EVERYONE,
        and_(DashboardShare.principal_kind == USER, DashboardShare.principal_id == subject.user_id),
    ]
    if subject.group_ids:
        named.append(
            and_(
                DashboardShare.principal_kind == GROUP,
                DashboardShare.principal_id.in_(sorted(subject.group_ids)),
            )
        )
    roles = _role_ids(subject)
    if roles:
        named.append(
            and_(
                DashboardShare.principal_kind == ROLE,
                DashboardShare.principal_id.in_(sorted(roles)),
            )
        )
    return or_(*named)


def shared_with(subject: Subject) -> Any:  # noqa: ANN401 - SQLAlchemy condition
    """Dashboards shared with `subject` (one EXISTS, never a round trip per dashboard)."""
    return exists().where(
        DashboardShare.dashboard_id == Dashboard.id,
        DashboardShare.deleted_at.is_(None),
        matches(subject),
    )


def any_group_share() -> Any:  # noqa: ANN401 - SQLAlchemy condition
    """Dashboards shared with any group (D-152: `manage_defaults` sees them all)."""
    return exists().where(
        DashboardShare.dashboard_id == Dashboard.id,
        DashboardShare.deleted_at.is_(None),
        DashboardShare.principal_kind == GROUP,
    )


async def shares_of(
    session: AsyncSession, dashboard_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[DashboardShare]]:
    """The live shares of each dashboard, in a stable order."""
    out: dict[uuid.UUID, list[DashboardShare]] = {i: [] for i in dashboard_ids}
    if not dashboard_ids:
        return out
    rows = await session.scalars(
        select(DashboardShare)
        .where(
            DashboardShare.dashboard_id.in_(list(dashboard_ids)),
            DashboardShare.deleted_at.is_(None),
        )
        .order_by(DashboardShare.principal_kind, DashboardShare.principal_id)
    )
    for row in rows:
        out[row.dashboard_id].append(row)
    return out


def names_subject(subject: Subject, share: DashboardShare) -> bool:
    """Whether this share is to `subject` (as `matches`, in Python)."""
    if share.principal_kind == EVERYONE:
        return True
    if share.principal_kind == USER:
        return share.principal_id == subject.user_id
    if share.principal_kind == GROUP:
        return share.principal_id in subject.group_ids
    return share.principal_kind == ROLE and share.principal_id in _role_ids(subject)


def may_edit_by_share(subject: Subject, shares: Sequence[DashboardShare]) -> bool:
    """An edit share names `subject` (REQ-DSH-027 AC2; never "everyone", which only views)."""
    return any(s.access == EDIT and names_subject(subject, s) for s in shares)


def legacy_columns(shares: Sequence[ShareSpec] | Sequence[DashboardShare]) -> dict[str, Any]:
    """`shared` and `group_id` as the old code path reads them (in step, lane B's condition 8)."""
    kinds = [(s.kind if isinstance(s, ShareSpec) else s.principal_kind) for s in shares]
    ids = [s.principal_id for s in shares]
    everyone = EVERYONE in kinds
    groups = [i for k, i in zip(kinds, ids, strict=True) if k == GROUP]
    return {
        "shared": everyone,
        "group_id": groups[0] if len(groups) == 1 and not everyone else None,
    }


def _problem(field: str, code: str, **params: Any) -> FieldError:  # noqa: ANN401 - label params
    return FieldError(field=field, code=code, message_key=f"errors.field.{code}", params=params)


def _shape(specs: Sequence[ShareSpec]) -> list[FieldError]:
    """Each share well formed, each principal once, everyone views only, at most 200."""
    problems: list[FieldError] = []
    if len(specs) > MAX_SHARES:
        problems.append(_problem("body.shares", "too_many_shares", max=MAX_SHARES))
    seen: set[tuple[str, uuid.UUID | None]] = set()
    for i, spec in enumerate(specs):
        at = f"body.shares.{i}"
        if spec.kind not in KINDS:
            problems.append(_problem(f"{at}.kind", "invalid_choice"))
        elif (spec.kind == EVERYONE) != (spec.principal_id is None):
            problems.append(_problem(f"{at}.principal_id", "share_principal_mismatch"))
        if spec.access not in (VIEW, EDIT):
            problems.append(_problem(f"{at}.access", "invalid_choice"))
        elif spec.kind == EVERYONE and spec.access == EDIT:
            problems.append(_problem(f"{at}.access", "share_everyone_view_only"))
        if spec.key in seen:
            problems.append(_problem(f"{at}.principal_id", "share_duplicate"))
        seen.add(spec.key)
    return problems


async def _unknown(
    session: AsyncSession, specs: Sequence[ShareSpec], everything: Sequence[ShareSpec]
) -> list[FieldError]:
    """Principals that are not live roles, groups or console users of this tenant (condition 4).

    `specs` are checked; `everything` gives each one's place in the list for the field name.
    """
    wanted: dict[str, list[uuid.UUID]] = {ROLE: [], GROUP: [], USER: []}
    for spec in specs:
        if spec.kind in wanted and spec.principal_id is not None:
            wanted[spec.kind].append(spec.principal_id)
    found = {
        ROLE: await existing_role_ids(session, wanted[ROLE]),
        GROUP: await existing_unit_ids(session, "group", wanted[GROUP]),
        USER: await active_staff_user_ids(session, wanted[USER]),
    }
    checked = set(specs)
    return [
        _problem(f"body.shares.{i}.principal_id", "share_principal_unknown")
        for i, spec in enumerate(everything)
        if spec in checked and spec.kind in found and spec.principal_id not in found[spec.kind]
    ]


def check_may_share(
    subject: Subject,
    record: Dashboard,
    before: Sequence[DashboardShare],
    after: Sequence[ShareSpec],
) -> None:
    """403 unless the subject may make every change asked for (lane B's condition 3).

    Everyone and roles: `dashboards.share`. Users and groups: the owner (with
    `dashboards.create`) or `dashboards.share`. `dashboards.manage_defaults`: all. An edit share
    alone never lets anyone change the shares. Unchanged shares need nothing.
    """
    if subject.holds(MANAGE_DEFAULTS):
        return
    owner = record.owner_id == subject.user_id and subject.holds(CREATE)
    old = {(s.principal_kind, s.principal_id): s.access for s in before}
    new = {s.key: s.access for s in after}
    for key in old.keys() | new.keys():
        if old.get(key) == new.get(key):
            continue
        wide = key[0] in (EVERYONE, ROLE)
        if not (subject.holds(SHARE) or (owner and not wide)):
            raise PermissionDenied(code="dashboard_not_shareable")


async def validate(
    session: AsyncSession, specs: Sequence[ShareSpec], before: Sequence[DashboardShare] = ()
) -> None:
    """422 with every problem at once: shape first, then principals that do not exist.

    Only new or changed shares are checked against the directory: a kept share whose person was
    deactivated (or role or group deleted) since is inert, matching nobody, and keeping it is no
    error; the dialog shows it as no longer available (lane C's note).
    """
    problems = _shape(specs)
    if not problems:
        kept = {(s.principal_kind, s.principal_id, s.access) for s in before}
        fresh = [s for s in specs if (s.kind, s.principal_id, s.access) not in kept]
        problems = await _unknown(session, fresh, specs)
    if problems:
        raise ValidationFailed(errors=problems)


async def replace(
    session: AsyncSession,
    record: Dashboard,
    before: Sequence[DashboardShare],
    after: Sequence[ShareSpec],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Write `after` as the dashboard's shares; returns the old and new lists for history.

    Removed ones are soft-deleted, changed rights updated, new ones added (codes and IDs only).
    """
    old = {(s.principal_kind, s.principal_id): s for s in before}
    new = {s.key: s for s in after}
    for key, row in old.items():
        if key not in new:
            await session.execute(
                update(DashboardShare)
                .where(DashboardShare.id == row.id)
                .values(deleted_at=datetime.now(UTC), version=DashboardShare.version + 1)
            )
        elif new[key].access != row.access:
            await session.execute(
                update(DashboardShare)
                .where(DashboardShare.id == row.id)
                .values(access=new[key].access, version=DashboardShare.version + 1)
            )
    for key, spec in new.items():
        if key not in old:
            session.add(
                DashboardShare(
                    tenant_id=record.tenant_id,
                    dashboard_id=record.id,
                    principal_kind=spec.kind,
                    principal_id=spec.principal_id,
                    access=spec.access,
                )
            )
    await session.flush()
    return _listed(old.values()), _listed(new.values())


def _listed(shares: Any) -> list[dict[str, Any]]:  # noqa: ANN401 - rows or specs
    out = []
    for s in shares:
        kind = s.kind if isinstance(s, ShareSpec) else s.principal_kind
        out.append(
            {
                "kind": kind,
                "principal_id": str(s.principal_id) if s.principal_id else None,
                "access": s.access,
            }
        )
    return sorted(out, key=lambda x: (x["kind"], x["principal_id"] or ""))


async def sync_from_legacy(
    session: AsyncSession, record: Dashboard, shares: Sequence[DashboardShare]
) -> None:
    """The old fields changed (create, or `shared`/`group_id` in a PATCH): their shares follow.

    Everyone and group shares are rewritten from `shared` and `group_id`; role and user shares
    are left as they are.
    """
    wanted: list[ShareSpec] = [
        ShareSpec(s.principal_kind, s.principal_id, s.access)
        for s in shares
        if s.principal_kind in (ROLE, USER)
    ]
    if record.shared:
        wanted.append(ShareSpec(EVERYONE, None, VIEW))
    if record.group_id is not None:
        wanted.append(ShareSpec(GROUP, record.group_id, VIEW))
    await replace(session, record, shares, wanted)


def spec_from(values: Mapping[str, Any]) -> ShareSpec:
    """A share as the API sends it."""
    raw = values.get("principal_id")
    return ShareSpec(
        kind=str(values["kind"]),
        principal_id=uuid.UUID(str(raw)) if raw is not None else None,
        access=str(values["access"]),
    )
