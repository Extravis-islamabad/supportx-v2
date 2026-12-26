"""Import sources (WP-065 I1; ADR-059 on ADR-061; DSC-013, D-233).

- `discovery.manage` (tenant admins only by default; never support) and the licence feature
  `discovery`, checked on the server (rule f). The target's own feature is checked too.
- A source's runs are the shared core's runs (ADR-061): this module starts them and reads them
  by `source_id`, and keeps no run, row or problem model of its own.
- **Run-as (lane B's I1 review):** every source has its own service identity, "Import: <name>",
  made with it, renamed with it, disabled when it is removed and enabled when restored. It holds
  only the roles an admin gives it, through identity_access's guarded path alone.
- **The credential** lives in the integrations secret store (owner kind `import_source`); this
  module keeps only the reference. No answer, event, audit detail, history value or log carries
  it: history says only that it was set or replaced. Setting it again replaces it.
- Every change to what steers a run (connector, target, mode, match key, mapping, scope,
  schedule, settings, enabled) is audited by field name, never by value (lane B's condition 2).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.modules import integrations, licensing
from app.modules.discovery.domain import pickup as pickup_rules
from app.modules.discovery.domain import rest_pull
from app.modules.discovery.domain import sources as rules
from app.modules.discovery.events import ImportSourceChanged, SourceChange
from app.modules.discovery.infra.models import ImportSource
from app.modules.discovery.service import pickup
from app.modules.identity_access import (
    PolicyService,
    ServiceIdentityView,
    Subject,
    assign_service_identity_role,
    create_service_identity,
    remove_service_identity_role,
    rename_service_identity,
    service_identity,
    set_service_identity_active,
)
from app.modules.licensing import Feature
from app.shared.connectors.ports import SecretType
from app.shared.db.repository import Repository
from app.shared.events import record_event
from app.shared.history import Change, record_changes
from app.shared.imports import domain as core
from app.shared.imports import scheduling
from app.shared.imports.ports import target as registered_target

VIEW = "discovery.view"
MANAGE = "discovery.manage"
FEATURE = Feature.DISCOVERY
RECORD_TYPE = "import_source"
OWNER_KIND = "import_source"  # the integrations secret store's owner kind (lane B, 12-21)
CREDENTIAL_ROLE = "credential"
CREDENTIAL_MAX = 4000
HISTORY_SOURCE: Final = "api"

NAME_TAKEN = "import_source_name_taken"
TARGET_UNKNOWN = "import_target_unknown"
CREDENTIAL_TYPES = frozenset({SecretType.API_TOKEN, SecretType.CLIENT_SECRET, SecretType.PASSWORD})


class SourceRepository(Repository[ImportSource]):
    """Sources of the session's tenant."""

    model = ImportSource


@dataclass(frozen=True)
class SourceView:
    """A source as the API shows it: never its credential, only whether one is set."""

    id: uuid.UUID
    name: str
    connector: str
    target: str
    mode: str
    match_key: str | None
    mapping: list[str]
    scope: dict[str, Any]  # Any: the target's opaque scope (ADR-061 §6)
    settings: dict[str, Any]  # Any: the connector's non-secret settings
    schedule_minutes: int | None
    enabled: bool
    next_run_at: datetime | None
    service_identity_id: uuid.UUID
    has_credential: bool
    version: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, row: ImportSource) -> "SourceView":
        """From a row."""
        return cls(
            id=row.id,
            name=row.name,
            connector=row.connector,
            target=row.target,
            mode=row.mode,
            match_key=row.match_key,
            mapping=list(row.mapping or []),
            scope=dict(row.scope or {}),
            settings=dict(row.settings or {}),
            schedule_minutes=row.schedule_minutes,
            enabled=row.enabled,
            next_run_at=row.next_run_at,
            service_identity_id=row.service_identity_id,
            has_credential=row.credential_ref is not None,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _problem(field: str, code: str) -> FieldError:
    return FieldError(field=f"body.{field}", code=code, message_key=f"errors.field.{code}")


def _steering(row: ImportSource) -> dict[str, object]:
    return {name: getattr(row, name) for name in rules.STEERING_FIELDS}


async def _checked(
    session: AsyncSession, values: Mapping[str, Any], current: ImportSource | None
) -> dict[str, Any]:
    """The fields to store, or 422 with every problem (codes only).

    The target must be registered with the core and licensed; the mapping and match key are
    checked against its fields as the core will check them when a run starts.
    """
    merged: dict[str, Any] = {**(_steering(current) | {"name": current.name} if current else {})}
    merged.update(values)
    problems = [
        _problem(p.field, p.code)
        for p in rules.problems(str(merged.get("name") or ""), merged.get("schedule_minutes"))
    ]
    problems += [
        _problem(p.field, p.code)
        for p in rules.shape_problems(
            merged.get("scope") or {}, merged.get("settings") or {}, merged.get("connector")
        )
    ]
    if merged.get("connector") not in {k.value for k in rules.ConnectorKind}:
        problems.append(_problem("connector", core.UNKNOWN_VALUE))
    if merged.get("mode") not in {m.value for m in core.ImportRunMode}:
        problems.append(_problem("mode", core.UNKNOWN_VALUE))
    found = registered_target(str(merged.get("target") or ""))
    if found is None or not await licensing.has_feature(_tenant(session), found.feature):
        problems.append(_problem("target", TARGET_UNKNOWN))
    else:
        fields = {spec.key: spec for spec in found.fields()}
        mapping = [str(key) for key in merged.get("mapping") or []]
        if len(mapping) > core.MAX_COLUMNS:
            problems.append(_problem("mapping", core.TOO_MANY_COLUMNS))
        match_key = merged.get("match_key")
        problems += [
            _problem(field, code)
            for field, code in core.mapping_problems(mapping, fields, match_key)
        ]
        if merged.get("connector") == rules.ConnectorKind.FOLDER:
            settings = merged.get("settings") or {}
            folder = settings.get("folder") if isinstance(settings, Mapping) else None
            # Only a folder the operator listed for this tenant (D-248); never a path. A value
            # that isn't even a folder name has its own code (settings.folder invalid).
            valid = isinstance(folder, str) and pickup_rules.FOLDER_NAME.fullmatch(folder)
            if valid and folder not in pickup.offered(session):
                problems.append(_problem("settings.folder", pickup_rules.FOLDER_NOT_OFFERED))
        if merged.get("connector") == rules.ConnectorKind.REST and not match_key:
            # A REST pull can't resume mid-read: a restart reads from row 1 again, and only the
            # match key keeps it from making a record twice (lane C's #1075; lane B's I3 #8).
            problems.append(_problem("match_key", rest_pull.MATCH_KEY_REQUIRED))
    if problems:
        raise ValidationFailed(errors=problems)
    out = {key: values[key] for key in values}
    if "name" in out:
        out["name"] = str(out["name"]).strip()
    return out


async def _name_taken(session: AsyncSession, name: str, other: uuid.UUID | None) -> bool:
    query = select(ImportSource.id).where(
        func.lower(ImportSource.name) == name.strip().lower(), ImportSource.deleted_at.is_(None)
    )
    if other is not None:
        query = query.where(ImportSource.id != other)
    return await session.scalar(query.limit(1)) is not None


async def _changed(
    session: AsyncSession, row: ImportSource, change: SourceChange, fields: Sequence[str] = ()
) -> None:
    await record_event(
        session,
        ImportSourceChanged(
            source_id=row.id, change=change, fields=list(fields), version=row.version
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def list_sources(session: AsyncSession) -> list[SourceView]:
    """The tenant's live sources, by name."""
    rows = await session.scalars(
        select(ImportSource)
        .where(ImportSource.deleted_at.is_(None))
        .order_by(func.lower(ImportSource.name), ImportSource.id)
    )
    return [SourceView.of(r) for r in rows]


async def get_source(session: AsyncSession, source_id: uuid.UUID) -> SourceView:
    """One live source (404 when gone)."""
    return SourceView.of(await SourceRepository(session).get(source_id))


async def create_source(session: AsyncSession, values: Mapping[str, Any]) -> SourceView:
    """A new source with its own run-as identity (holding no role until an admin gives one)."""
    await licensing.require_feature(_tenant(session), FEATURE)
    fields = await _checked(session, values, None)
    if await _name_taken(session, fields["name"], None):
        raise Conflict(code=NAME_TAKEN)
    identity = await create_service_identity(
        session, name=rules.identity_name(fields["name"]), source="import"
    )
    enabled = bool(fields.get("enabled", True))
    row = await SourceRepository(session).add(
        ImportSource(
            **fields,
            service_identity_id=identity,
            next_run_at=rules.next_run_at(
                datetime.now(UTC), fields.get("schedule_minutes"), enabled=enabled
            ),
        )
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="created",
        changes=[],
        source=HISTORY_SOURCE,
    )
    await _changed(session, row, "added")
    return SourceView.of(row)


async def update_source(
    session: AsyncSession,
    source_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
) -> tuple[SourceView, list[str]]:
    """Change a source; with the steering fields it changed (for the audit, by name)."""
    await licensing.require_feature(_tenant(session), FEATURE)
    repository = SourceRepository(session)
    current = await repository.get(source_id)
    fields = await _checked(session, values, current)
    if "name" in fields and await _name_taken(session, fields["name"], source_id):
        raise Conflict(code=NAME_TAKEN)
    before = _steering(current) | {"name": current.name}
    current_enabled = bool(current.enabled)  # read before the update refreshes the row
    if "schedule_minutes" in fields or "enabled" in fields:
        fields["next_run_at"] = rules.next_run_at(
            datetime.now(UTC),
            fields.get("schedule_minutes", current.schedule_minutes),
            enabled=bool(fields.get("enabled", current.enabled)),
        )
    forget = current.credential_ref is not None and rules.credential_cleared(
        before, {**before, **{k: v for k, v in fields.items() if k in ("connector", "settings")}}
    )
    if forget:
        # Same transaction as the edit: the old token never meets the new address (I2 cond. 1).
        await integrations.forget_connector_secrets(
            session, owner_kind=OWNER_KIND, owner_id=current.id
        )
        fields["credential_ref"] = None
    row = await repository.update(source_id, expected_version=expected_version, changes=fields)
    if current_enabled and not row.enabled:
        # Paused: a run already going stops at its next batch, a queued one at once (lane B's
        # I2 condition, "removed or paused"), in this same transaction.
        await scheduling.cancel_source_runs(session, row.id, tenant_id=row.tenant_id)
    after = _steering(row) | {"name": row.name}
    changes = [
        Change(name, _json(before[name]), _json(after[name]))
        for name in ("name", *rules.STEERING_FIELDS)
        if before[name] != after[name]
    ]
    if forget:
        changes.append(Change("credential", "set", None))  # by state only, never a value
    if before["name"] != after["name"]:
        await rename_service_identity(
            session, row.service_identity_id, name=rules.identity_name(row.name), source="import"
        )
    if changes:
        await record_changes(
            session,
            record_type=RECORD_TYPE,
            record_id=row.id,
            version=row.version,
            kind="updated",
            changes=changes,
            source=HISTORY_SOURCE,
        )
    steering = list(rules.steering_changes(before, after))
    await _changed(session, row, "changed", [c.field for c in changes])
    return SourceView.of(row), steering


def _json(value: object) -> Any:  # noqa: ANN401 - a JSON value for history
    """A steering value as history keeps it (settings hold no secret, by their closed lists)."""
    return value


async def remove_source(
    session: AsyncSession, source_id: uuid.UUID, *, expected_version: int
) -> None:
    """Remove a source: its identity is disabled and its credential forgotten, at once.

    One transaction (lane B's condition b): a removed source can never run again, nor can a
    credential outlive it. Its past runs stay with the core (their own retention, ADR-061 §10).
    """
    row = await SourceRepository(session).soft_delete(source_id, expected_version=expected_version)
    # A run already going stops at its next batch, a queued one at its first (lane B's I2 rule).
    await scheduling.cancel_source_runs(session, row.id, tenant_id=row.tenant_id)
    await set_service_identity_active(
        session, row.service_identity_id, active=False, source="import"
    )
    await integrations.forget_connector_secrets(session, owner_kind=OWNER_KIND, owner_id=row.id)
    row.credential_ref = None
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="deleted",
        changes=[],
        source=HISTORY_SOURCE,
    )
    await _changed(session, row, "removed")


async def restore_source(session: AsyncSession, source_id: uuid.UUID) -> SourceView:
    """Back from removal: its identity is enabled again (lane B's condition b).

    Its credential stays forgotten: it was dropped with the removal, so it is set again before
    the source can read anything. A live source with the same name blocks it (409).
    """
    await licensing.require_feature(_tenant(session), FEATURE)
    row = await session.scalar(
        select(ImportSource)
        .where(ImportSource.id == source_id, ImportSource.deleted_at.is_not(None))
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="import_source_not_found")
    if await _name_taken(session, row.name, row.id):
        raise Conflict(code=NAME_TAKEN)
    row.deleted_at = None
    row.version += 1
    row.next_run_at = rules.next_run_at(
        datetime.now(UTC), row.schedule_minutes, enabled=row.enabled
    )
    await session.flush()
    await set_service_identity_active(
        session, row.service_identity_id, active=True, source="import"
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="restored",
        changes=[],
        source=HISTORY_SOURCE,
    )
    await _changed(session, row, "restored")
    return SourceView.of(row)


async def set_credential(  # noqa: PLR0913 - the source, its version and the secret, explicit
    session: AsyncSession,
    settings: Settings,
    source_id: uuid.UUID,
    *,
    secret_type: str,
    value: str,
    expected_version: int,
) -> SourceView:
    """Set or replace the source's credential (one live secret per source: rotated in place)."""
    await licensing.require_feature(_tenant(session), FEATURE)
    secret = value.strip()
    problems: list[FieldError] = []
    if not 1 <= len(secret) <= CREDENTIAL_MAX:
        problems.append(_problem("value", "invalid_value"))
    elif rest_pull.credential_problem(secret) is not None:
        # Sent in a header: a line break or NUL inside it is refused here, with a label, as
        # well as by egress when sending (lane B's I3 condition 7). Ends are already stripped.
        problems.append(_problem("value", rest_pull.CREDENTIAL_INVALID))
    if secret_type not in {t.value for t in CREDENTIAL_TYPES}:
        problems.append(_problem("secret_type", core.UNKNOWN_VALUE))
    if problems:
        raise ValidationFailed(errors=problems)
    repository = SourceRepository(session)
    current = await repository.get(source_id)
    if current.connector == rules.ConnectorKind.FOLDER:
        # A folder is the operator's, on the server: nothing to authenticate to (D-248).
        raise ValidationFailed(errors=[_problem("secret_type", pickup_rules.NO_CREDENTIAL)])
    had = current.credential_ref is not None
    ref = await integrations.store_connector_secret(
        session,
        settings,
        owner_kind=OWNER_KIND,
        owner_id=current.id,
        role=CREDENTIAL_ROLE,
        secret_type=secret_type,
        value=secret,
    )
    row = await repository.update(
        source_id, expected_version=expected_version, changes={"credential_ref": ref}
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="updated",
        # Never the value, nor the reference: only that it was set or replaced.
        changes=[Change("credential", "set" if had else None, "replaced" if had else "set")],
        source=HISTORY_SOURCE,
    )
    await _changed(session, row, "credential_set")
    return SourceView.of(row)


async def credential_info(
    session: AsyncSession, source_id: uuid.UUID
) -> integrations.ConnectorSecretInfo | None:
    """The credential's type and when it was set: never its value or any part of it."""
    row = await SourceRepository(session).get(source_id)
    return await integrations.connector_secret_info(
        session, row.credential_ref, owner_kind=OWNER_KIND, owner_id=row.id
    )


async def credential_for_run(
    session: AsyncSession, settings: Settings, source_id: uuid.UUID
) -> str | None:
    """The source's credential for its connector's read: server side only, never logged.

    Owner-scoped (lane B's condition 2): a reference that isn't this source's opens nothing.
    """
    row = await SourceRepository(session).get(source_id)
    return await integrations.read_connector_secret(
        session, settings, row.credential_ref, owner_kind=OWNER_KIND, owner_id=row.id
    )


async def run_as_identity(session: AsyncSession, source_id: uuid.UUID) -> uuid.UUID:
    """The identity the source's runs act as (its roles are shown on the source's screen)."""
    return (await SourceRepository(session).get(source_id)).service_identity_id


async def set_run_as_role(  # noqa: PLR0913 - the admin, the source and the role, explicit
    session: AsyncSession,
    policy: PolicyService,
    subject: Subject,
    source_id: uuid.UUID,
    role_id: uuid.UUID,
    *,
    held: bool,
) -> ServiceIdentityView:
    """Give or take one role, only through identity_access's guarded path (lane B's rule 3).

    The admin hands out nothing beyond their own rights, and never tenant administration or a
    role that manages identities, roles or API keys.
    """
    row = await SourceRepository(session).get(source_id)
    if held:
        changed = await assign_service_identity_role(
            session, policy, subject, row.service_identity_id, role_id
        )
    else:
        changed = await remove_service_identity_role(
            session, policy, subject, row.service_identity_id, role_id
        )
    if changed:
        await _changed(session, row, "run_as_changed")
    return await service_identity(session, row.service_identity_id)


__all__ = [
    "FEATURE",
    "MANAGE",
    "OWNER_KIND",
    "VIEW",
    "SourceView",
    "create_source",
    "credential_for_run",
    "credential_info",
    "get_source",
    "list_sources",
    "remove_source",
    "restore_source",
    "run_as_identity",
    "set_credential",
    "set_run_as_role",
    "update_source",
]
