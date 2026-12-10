"""The API shape of a configuration object's history (REQ-RUL-026), shared by every kind.

    GET  …/{id}/history                       its versions, newest first
    GET  …/{id}/history/{version}             that version, and what differs from today's
    POST …/{id}/history/{version}/restore     bring it back (If-Match; audited by the kind)

Each owning module mounts these on its own routes, with its own right and its own masking: a
value the reader may not see in the object itself (a sealed field's) is never shown in a version
or a difference either.
"""

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.core.errors import NotFound
from app.shared.history.config import ConfigHistory, ConfigVersion, Snapshot, find

# A key's value as the reader may see it (identity when nothing is hidden).
Mask = Callable[[str, Any], Any]


def _visible(_key: str, value: Any) -> Any:  # noqa: ANN401 - any JSON value
    return value


class ConfigVersionOut(BaseModel):
    """One version: who made it, when, how, and which keys it changed."""

    version: int
    at: datetime | None = Field(default=None, description="None for the baseline.")
    actor_type: str = Field(description="user or system")
    actor_id: uuid.UUID | None = None
    kind: str = Field(
        description="created, updated, restored, or baseline (before the first recorded save)"
    )
    changed: list[str]
    restored_from: int | None = Field(
        default=None, description="The version a restore brought back."
    )
    source: str | None = Field(default=None, description="Where the save came from (ui, api...).")


class ConfigHistoryOut(BaseModel):
    """An object's versions, newest first."""

    versions: list[ConfigVersionOut]
    truncated: bool = Field(description="The oldest versions of a very long history are not kept.")
    gap: bool = Field(
        default=False,
        description="A save was made without its history; the versions before it are unknown.",
    )


class ConfigChangeOut(BaseModel):
    """One key's value in the version and today."""

    field: str
    version_value: Any = None
    current_value: Any = None


class ConfigVersionDetailOut(BaseModel):
    """A version's whole content, and each key where today's differs from it."""

    version: ConfigVersionOut
    content: dict[str, Any]
    current_version: int
    differences: list[ConfigChangeOut]


def version_out(found: ConfigVersion) -> ConfigVersionOut:
    """The list entry of one version."""
    actor = found.actor_id if found.actor_type == "user" else None
    return ConfigVersionOut(
        version=found.version,
        at=found.at,
        actor_type=found.actor_type,
        actor_id=uuid.UUID(actor) if actor else None,
        kind=found.kind,
        changed=list(found.changed),
        restored_from=found.restored_from,
        source=found.source,
    )


def history_out(history: ConfigHistory) -> ConfigHistoryOut:
    """Newest first."""
    return ConfigHistoryOut(
        versions=[version_out(v) for v in history.versions],
        truncated=history.truncated,
        gap=history.gap,
    )


def detail_out(
    history: ConfigHistory,
    version: int,
    *,
    current: Snapshot,
    current_version: int,
    mask: Mask = _visible,
) -> ConfigVersionDetailOut:
    """Version `version` against today's content (404 `config_version_not_found`)."""
    found = find(history, version)
    if found is None:
        raise NotFound(code="config_version_not_found", params={"version": version})
    keys = list(dict.fromkeys([*found.snapshot, *current]))
    return ConfigVersionDetailOut(
        version=version_out(found),
        content={k: mask(k, v) for k, v in found.snapshot.items()},
        current_version=current_version,
        differences=[
            ConfigChangeOut(
                field=k,
                version_value=mask(k, found.snapshot.get(k)),
                current_value=mask(k, current.get(k)),
            )
            for k in keys
            if found.snapshot.get(k) != current.get(k)
        ],
    )
