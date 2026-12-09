"""Configuration history and restore (REQ-RUL-026; the coordinator's plan, 2026-12-09).

A configuration object (a business rule, a trigger, a routing rule, a notification rule, an SLA
policy) keeps its versions in `field_changes`, like any versioned record: the whole object on
create, the changed keys (old and new) on each save, in the same transaction as the row.

**Versions are rebuilt backwards from today's object** (lane B's review): the newest saves are
read (at most `MAX_ROWS` rows, one indexed range read on (tenant, record type, record, version);
RLS scopes it, no definer is involved), and each save's old values are put back in turn. So:
- the read is bounded whatever the object's age, and the oldest versions of a very long history
  drop off (`truncated`);
- an object saved before its kind recorded history needs no separate baseline: the version
  before its first recorded save is rebuilt from that save's old values (`baseline`), and
  earlier changes are "not recorded".

**Secrets are never written** (lane B): before anything reaches `field_changes`, at any depth:
- every value under a key that names a secret (password, token, secret, credential,
  authorization, API or private key: `SECRET_KEYS`) is replaced by `REDACTED`;
- a `{name, value}` pair whose name names a secret (a header list) has its value replaced;
- every string that parses as an absolute URL with user info, a query or a fragment is replaced
  by `REDACTED` plus the bare URL for display (`{"redacted": true, "url": ...}`), so it is never
  restored altered (lane B's #863 review).
This is the default for every caller, not opt-in; a version holding a redacted value cannot be
restored (`config_version_redacted`). **A kind that holds URLs, headers or credentials in other
shapes (workflows, webhooks, connections) must not join until it registers its secret paths
explicitly as well** (lane B holds them to it).

**A gap is never bridged** (lane B): every save of a joined kind must go through `record_config`
(a reorder records its position too). Versions are only rebuilt while the saves read are
contiguous down from today's version; at the first gap (a save written some other way: a bulk
change, an import, a migration) the older versions are unknown (`gap`), never rebuilt across it.

**Restore never writes old content directly.** The owning module saves it through its own update
path inside `restoring(...)`, with the version the client read (If-Match): the same permission
check and today's validation (a field or a group since removed is refused with its labelled
reason and nothing is saved), and the normal changed event through the outbox. The history entry
is kind `restored`, naming the version it came from, with the actor and source of any save.
"""

import re
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailed
from app.shared.history.history import (
    Change,
    ChangeKind,
    FieldChange,
    JsonValue,
    Source,
    record_changes,
)

RESTORE_KEY = "supportx.history.restoring"
UNCHANGED = "unchanged"  # the field of a save that changed nothing
RESTORED_FROM = "restored_from:"  # the reason of a restore's entry, then the version
MAX_ROWS = 5000  # history rows read for one object (newest); a save is a few rows
REDACTED: dict[str, bool] = {"redacted": True}
SECRET_KEYS = re.compile(
    r"(password|passwd|secret|token|credential|authori[sz]ation|api[_-]?key|private[_-]?key)",
    re.IGNORECASE,
)

Snapshot = dict[str, Any]


@dataclass(frozen=True)
class ConfigVersion:
    """One version of a configuration object, rebuilt from its history."""

    version: int
    at: datetime | None
    actor_type: str
    actor_id: str | None
    kind: str  # created, updated, restored, or baseline (before the first recorded save)
    changed: tuple[str, ...]
    snapshot: Snapshot
    restored_from: int | None = None
    source: str | None = None


@dataclass(frozen=True)
class ConfigHistory:
    """An object's versions, newest first.

    `truncated`: the oldest were not read (a very long history). `gap`: a save was written
    without its history, so the versions before it are unknown.
    """

    versions: tuple[ConfigVersion, ...]
    truncated: bool
    gap: bool = False


def _bare_url(text: str) -> JsonValue:
    """A URL with user info, a query or a fragment, marked redacted; other text as it is.

    The bare URL is kept beside the mark for display only.
    """
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return text
    if not parts.scheme or not parts.netloc:
        return text
    if parts.username is None and not parts.query and not parts.fragment:
        return text
    host = parts.hostname or ""
    netloc = f"{host}:{port}" if port else host
    return {**REDACTED, "url": urlunsplit((parts.scheme, netloc, parts.path, "", ""))}


def redacted(value: JsonValue) -> JsonValue:
    """`value` with every secret replaced, at any depth (see the module's docstring)."""
    if isinstance(value, Mapping):
        named = value.get("name")
        pair = isinstance(named, str) and "value" in value and SECRET_KEYS.search(named)
        return {
            k: dict(REDACTED)
            if SECRET_KEYS.search(str(k)) or (pair and k == "value")
            else redacted(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redacted(v) for v in value]
    if isinstance(value, str):
        return _bare_url(value)
    return value


def _has_redacted(value: JsonValue) -> bool:
    if isinstance(value, Mapping) and value.get("redacted") is True:
        return True
    if isinstance(value, Mapping):
        return any(_has_redacted(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_redacted(v) for v in value)
    return False


@contextmanager
def restoring(session: AsyncSession, version: int) -> Iterator[None]:
    """The save inside this block restores `version`: its history entry says so."""
    session.info[RESTORE_KEY] = version
    try:
        yield
    finally:
        session.info.pop(RESTORE_KEY, None)


async def record_config(  # noqa: PLR0913 - every part of a save, explicit
    session: AsyncSession,
    *,
    record_type: str,
    record_id: uuid.UUID,
    version: int,
    before: Mapping[str, JsonValue] | None,
    after: Mapping[str, JsonValue] | None,
    source: Source,
) -> uuid.UUID | None:
    """Record one save of a configuration object.

    Called in the row's transaction after its write, so the row's lock and If-Match have
    already settled a concurrent save. `before` is None on create and `after` None on delete.
    Values are redacted first.
    """
    old: Snapshot | None = redacted(dict(before)) if before is not None else None
    new: Snapshot | None = redacted(dict(after)) if after is not None else None
    if old is None and new is not None:
        return await record_changes(
            session,
            record_type=record_type,
            record_id=record_id,
            version=version,
            kind="created",
            changes=[Change(k, None, v) for k, v in new.items()],
            source=source,
        )
    if old is None:
        return None
    if new is None:
        return await record_changes(
            session,
            record_type=record_type,
            record_id=record_id,
            version=version,
            kind="deleted",
            changes=[Change("deleted", old=False, new=True)],
            source=source,
        )
    changes = [Change(k, old.get(k), v) for k, v in new.items() if old.get(k) != v]
    if not changes:
        # A save that changed nothing still took a version: a marker keeps the chain contiguous
        # (it is not shown as a version).
        changes = [Change(UNCHANGED, None, None)]
    restored = session.info.get(RESTORE_KEY)
    kind: ChangeKind = "restored" if isinstance(restored, int) else "updated"
    return await record_changes(
        session,
        record_type=record_type,
        record_id=record_id,
        version=version,
        kind=kind,
        changes=changes,
        source=source,
        reason=f"{RESTORED_FROM}{restored}" if isinstance(restored, int) else None,
    )


async def record_order(  # noqa: PLR0913 - every part of a save, explicit
    session: AsyncSession,
    *,
    record_type: str,
    record_id: uuid.UUID,
    version: int,
    old: int,
    new: int,
    source: Source = "api",
) -> None:
    """A reorder's save: its position, so the versions stay contiguous (not shown as a version)."""
    await record_changes(
        session,
        record_type=record_type,
        record_id=record_id,
        version=version,
        kind="updated",
        changes=[Change("position", old, new)],
        source=source,
    )


def _restored_from(reason: str | None) -> int | None:
    if reason and reason.startswith(RESTORED_FROM):
        try:
            return int(reason.removeprefix(RESTORED_FROM))
        except ValueError:
            return None
    return None


async def _saves(
    session: AsyncSession, record_type: str, record_id: uuid.UUID
) -> tuple[list[list[FieldChange]], bool]:
    """The newest saves (each its rows), at most `MAX_ROWS` rows; True when older ones exist."""
    rows = list(
        (
            await session.execute(
                select(FieldChange)
                .where(FieldChange.record_type == record_type, FieldChange.record_id == record_id)
                .order_by(
                    FieldChange.record_version.desc(),
                    FieldChange.occurred_at.desc(),
                    FieldChange.id.desc(),
                )
                .limit(MAX_ROWS + 1)
            )
        ).scalars()
    )
    truncated = len(rows) > MAX_ROWS
    saves: list[list[FieldChange]] = []
    for row in rows[:MAX_ROWS]:
        if saves and saves[-1][0].change_id == row.change_id:
            saves[-1].append(row)
        else:
            saves.append([row])
    if truncated and saves:
        saves.pop()  # a save cut by the limit is not rebuilt half-way
    return saves, truncated


async def config_history(
    session: AsyncSession,
    record_type: str,
    record_id: uuid.UUID,
    *,
    current: Snapshot,
    current_version: int,
) -> ConfigHistory:
    """The object's versions, newest first, rebuilt backwards from `current` (today's)."""
    saves, truncated = await _saves(session, record_type, record_id)
    state: Snapshot = redacted(dict(current))
    versions: list[ConfigVersion] = []
    reached_start = False
    gap = False
    expected = current_version  # each save read must be the one just below the last
    for save in saves:
        first = save[0]
        if first.kind == "deleted":
            continue  # a removed object is not reachable here
        if first.record_version != expected:
            gap = True  # saved some other way: never rebuild across it
            break
        expected = first.record_version - 1
        mine = [r for r in save if r.field in state]  # keys the object still has
        if not mine and first.kind != "created":
            continue  # a reorder's position, or a key the object no longer has
        versions.append(
            ConfigVersion(
                version=first.record_version,
                at=first.occurred_at,
                actor_type=first.actor_type,
                actor_id=first.actor_id,
                kind=first.kind,
                changed=() if first.kind == "created" else tuple(r.field for r in mine),
                snapshot=dict(state),
                restored_from=_restored_from(first.reason),
                source=first.source,
            )
        )
        if first.kind == "created":
            reached_start = True
            break
        for row in mine:
            state[row.field] = row.old_value
    if not saves and current_version > 1:
        gap = True  # saved before history and never since: nothing older is known
    if versions and not reached_start and not truncated and not gap:
        versions.append(
            ConfigVersion(
                version=versions[-1].version - 1,
                at=None,
                actor_type="system",
                actor_id=None,
                kind="baseline",
                changed=(),
                snapshot=dict(state),
            )
        )
    return ConfigHistory(tuple(versions), truncated, gap)


def find(history: ConfigHistory, version: int) -> ConfigVersion | None:
    """The version numbered `version`, if it is kept."""
    return next((v for v in history.versions if v.version == version), None)


def restorable(found: ConfigVersion) -> Snapshot:
    """A version's content to save again; refused while it holds a redacted secret."""
    if _has_redacted(found.snapshot):
        raise ValidationFailed(code="config_version_redacted", params={"version": found.version})
    return dict(found.snapshot)
