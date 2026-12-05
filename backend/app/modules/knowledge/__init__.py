"""Knowledge module (WP-033; architecture.md §2.15, §6.1; D-108): the knowledge base.

Topics in a tree, articles with versions per language (English and Arabic at MVP), an in-app
review that needs no mail server, and audiences for technicians (by group) and requesters
(by group, site or department). Session 1: topics, articles and drafts. Session 2: review,
publishing, withdrawal, trash, requesters, notifications. Licensed with the `knowledge` feature.

Public interface for other modules: the visibility port (WP-060 S1), for AI retrieval and
citations (docs/architecture/search.md): `visible_article_ids` (a SELECT to compose),
`readable_article_ids` and `published_versions` (at most 500 IDs), and, index-time only with no
subject, `published_text`, `index_versions` and `index_article_ids` (the tenant named).
"""

from fastapi import FastAPI

from app.core.authorization import PermissionSpec, Scope
from app.core.modules import ModuleSpec
from app.modules.knowledge.api import imports as _imports  # noqa: F401 - mounts its routes
from app.modules.knowledge.api import links as _links  # noqa: F401 - mounts its routes
from app.modules.knowledge.api.routes import router
from app.modules.knowledge.events import EVENTS
from app.modules.knowledge.service import notifications, person_data, person_mentions
from app.modules.knowledge.service.access import (
    APPROVE,
    CREATE,
    DELETE,
    EDIT_ANY,
    EDIT_OWN,
    IMPORT,
    MANAGE_SETTINGS,
    MANAGE_TOPICS,
    MANAGE_TYPES,
    SUBMIT,
    VIEW,
    WITHDRAW,
)
from app.modules.knowledge.service.articles import seed_tenant_defaults as _seed_defaults
from app.modules.knowledge.service.file_access import FILE_ACCESS
from app.modules.knowledge.service.import_files import IMPORT_FILE_ACCESS
from app.modules.knowledge.service.imports import WHEN_READ_ONLY as IMPORTS_WHEN_READ_ONLY
from app.modules.knowledge.service.imports import run_kb_imports
from app.modules.knowledge.service.owners import OWNER_DEACTIVATED
from app.modules.knowledge.service.realtime import CHANNELS, ROUTES
from app.modules.knowledge.service.visibility import (
    MAX_INDEX_PAGE,
    MAX_READABLE_IDS,
    PublishedText,
    PublishedVersion,
    index_article_ids,
    index_versions,
    published_text,
    published_versions,
    readable_article_ids,
    visible_article_ids,
)
from app.shared import tenant_defaults
from app.shared.files.ports import register_owner_access, unregister_owner_access
from app.shared.schedules import ScheduleSpec

FEATURE = "knowledge"
_READ: tuple[Scope, ...] = ("all", "group", "own")  # own: reading as a requester
_WIDE: tuple[Scope, ...] = ("all", "group")

# D-108 (7): technicians read their groups' knowledge, write, edit their own and submit;
# requesters read what is published for them; approving, withdrawing and the rest are for
# administrators and the knowledge manager role by default, which writes, reviews and publishes
# for the whole organisation (coverage 2026-11-09 §17 item 4: it held none of them before).
_KM = "knowledge_manager"
PERMISSIONS = (
    PermissionSpec(
        VIEW,
        FEATURE,
        _READ,
        defaults=(
            ("technician", "group"),
            ("requester", "own"),
            ("service_desk_manager", "all"),
            (_KM, "all"),
        ),
    ),
    PermissionSpec(CREATE, FEATURE, _WIDE, defaults=(("technician", "group"), (_KM, "all"))),
    PermissionSpec(EDIT_OWN, FEATURE, ("own",), defaults=(("technician", "own"), (_KM, "own"))),
    PermissionSpec(EDIT_ANY, FEATURE, _WIDE, defaults=((_KM, "all"),)),
    PermissionSpec(DELETE, FEATURE, _WIDE, defaults=((_KM, "all"),)),
    PermissionSpec(SUBMIT, FEATURE, ("own",), defaults=(("technician", "own"), (_KM, "own"))),
    PermissionSpec(APPROVE, FEATURE, _WIDE, defaults=((_KM, "all"),)),
    PermissionSpec(WITHDRAW, FEATURE, _WIDE, defaults=((_KM, "all"),)),
    PermissionSpec(MANAGE_TOPICS, FEATURE, ("all",), defaults=((_KM, "all"),)),
    PermissionSpec(MANAGE_TYPES, FEATURE, ("all",), defaults=((_KM, "all"),)),
    PermissionSpec(MANAGE_SETTINGS, FEATURE, ("all",), defaults=((_KM, "all"),)),
    # WP-060 S7 (REQ-KB-088): importing articles from a file; admins hold it as they hold all.
    PermissionSpec(IMPORT, FEATURE, ("all",), defaults=((_KM, "all"),)),
)


async def _startup(app: FastAPI) -> None:
    del app
    register_owner_access(FILE_ACCESS)
    register_owner_access(IMPORT_FILE_ACCESS)


async def _shutdown(app: FastAPI) -> None:
    del app
    unregister_owner_access(FILE_ACCESS.owner_types)
    unregister_owner_access(IMPORT_FILE_ACCESS.owner_types)


# PRT-032: its tenant defaults are seeded at a preview's start (app/shared/tenant_defaults.py).
tenant_defaults.register("knowledge", _seed_defaults)

module = ModuleSpec(
    name="knowledge",
    routers=[router],
    events=EVENTS,
    feature=FEATURE,
    permissions=PERMISSIONS,
    channels=CHANNELS,
    realtime=ROUTES,
    consumers=[OWNER_DEACTIVATED],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
    schedules=[
        ScheduleSpec(
            "knowledge__review_due",
            3600,
            notifications.review_due_sweep,
            when_read_only=notifications.REVIEW_DUE_WHEN_READ_ONLY,
        ),
        # WP-060 S7: queued article imports, on the assets__imports pattern.
        ScheduleSpec(
            "knowledge__imports", 5, run_kb_imports, when_read_only=IMPORTS_WHEN_READ_ONLY
        ),
    ],
)

# Knowledge notifications (REQ-KB-086) and article files: at import, for the workers too (they
# import modules without running startup hooks); startup registers the files again after a
# shutdown (tests start and stop the app).
notifications.register()
register_owner_access(FILE_ACCESS)
register_owner_access(IMPORT_FILE_ACCESS)
# GDPR erasure (ADR-052): the knowledge base's port; the job refuses to run without it.
person_data.register()

# GDPR erasure (ADR-052 S2): the mentions report searches the knowledge base too (required).
person_mentions.register()

__all__ = [
    "MAX_INDEX_PAGE",
    "MAX_READABLE_IDS",
    "PublishedText",
    "PublishedVersion",
    "index_article_ids",
    "index_versions",
    "module",
    "published_text",
    "published_versions",
    "readable_article_ids",
    "visible_article_ids",
]
