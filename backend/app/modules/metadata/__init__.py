"""Metadata module (WP-026; architecture.md §6.1, §6.6): custom fields for every module.

Definitions live here; values live on each module's records (typed JSON). Licensed with the
`incident` feature while incidents are the only entity with custom fields.

Public interface for other modules:
- `definitions(session, entity)`: fields by key (types, choices, validation, retired);
- `clean(session, entity, values, current=, creating=, defaults=)`: checked values + problems;
- `problem_params(session, entity, problems)`: the limits value problems name ("Maximum is 5");
- `mark_used(session, entity, keys)`: fields that now hold values (only retirable from then);
- `filter_fields(session, entity, table)`: `custom.<key>` fields for the shared filter DSL;
- `text_for_search(session, entity, values)`: free text for the search port (WP-027).
- `fields_scoped_to(session, entity, type_ids)`: fields a type owns (before it is deleted);
- `forget_lineage(session, entity)`: after moving a type, this transaction sees the new tree.
"""

from app.core.modules import ModuleSpec
from app.modules.metadata.api.routes import router
from app.modules.metadata.domain.fields import (
    CustomFieldEntity,
    Definition,
    FieldType,
)
from app.modules.metadata.events import EVENTS
from app.modules.metadata.service import report_names, seal_notifications
from app.modules.metadata.service.custom_fields import (
    FieldMarks,
    clean,
    definitions,
    field_marks,
    fields_scoped_to,
    filter_fields,
    forget_lineage,
    mark_used,
    problem_params,
    register_field_usage,
    text_for_search,
)
from app.modules.metadata.service.realtime import ROUTES
from app.modules.metadata.service.sensitivity import (
    OPENING,
    PLAIN,
    SEALED,
    SEALING,
    Moving,
    SealPort,
    register_field_users,
    register_seal_port,
    seal_counts,
)
from app.modules.metadata.service.sensitivity import advance as advance_seal
from app.modules.metadata.service.sensitivity import finish as finish_seal
from app.modules.metadata.service.sensitivity import hold as hold_seal
from app.modules.metadata.service.sensitivity import moving as fields_being_sealed
from app.modules.metadata.service.sensitivity import paused as seal_paused
from app.modules.metadata.service.type_trees import (
    TypeTree,
    register_type_tree,
    unregister_type_tree,
)

FEATURE = "incident"

# Names for report files (WP-035): at import, so the consumers worker has them too.
report_names.register()

module = ModuleSpec(
    name="metadata",
    routers=[router],
    events=EVENTS,
    feature=FEATURE,
    permissions=(),
    realtime=ROUTES,
)

__all__ = [
    "OPENING",
    "PLAIN",
    "SEALED",
    "SEALING",
    "CustomFieldEntity",
    "Definition",
    "FieldMarks",
    "FieldType",
    "Moving",
    "SealPort",
    "TypeTree",
    "advance_seal",
    "clean",
    "definitions",
    "field_marks",
    "fields_being_sealed",
    "fields_scoped_to",
    "filter_fields",
    "finish_seal",
    "forget_lineage",
    "hold_seal",
    "mark_used",
    "module",
    "problem_params",
    "register_field_usage",
    "register_field_users",
    "register_seal_port",
    "register_type_tree",
    "seal_counts",
    "seal_paused",
    "text_for_search",
    "unregister_type_tree",
]

seal_notifications.register()


def _register_seal_counter() -> None:
    """The security overview's encryption tile (WP-057 S4d): counts only, by seal state."""
    from app.modules.identity_access import register_seal_counter  # noqa: PLC0415 - at load

    register_seal_counter(seal_counts)


_register_seal_counter()
