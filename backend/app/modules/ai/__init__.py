"""AI module (WP-037, architecture.md §12): the one AI gateway.

Every AI feature calls `Gateway` (on `app.state.ai_gateway`): permissions, the plan, the
switches, masking, the provider and the call log, in that order. Providers stay inside this
module (import-linter). The settings screen is Admin > AI; the call text is cleared after the
tenant's retention period by a daily job.

Public interface for other modules: `Gateway`, `Message`, `Record`, `GATEWAY_STATE`, and
`register_record_access` (each module vouches for its record types; unregistered types are refused)
and `register_visible_ids` (the IDs a person may see, applied before ranking, REQ-AI-026).
Meaning-based search goes through `Embeddings` (on `app.state.ai_embeddings`): a module indexes its
records' text and registers `register_embedding_source` so a model change can re-embed them.
"""

from fastapi import FastAPI

from app.core.authorization import PermissionSpec
from app.core.config import get_settings
from app.core.modules import ModuleSpec
from app.modules.ai.api.routes import GATEWAY_STATE, router
from app.modules.ai.domain.features import USE_WRITING
from app.modules.ai.events import EVENTS
from app.modules.ai.service import knowledge_source
from app.modules.ai.service.calls import purge_sweep
from app.modules.ai.service.conversations import (
    ConversationEntry,
    ConversationSource,
    ConversationText,
    register_conversation_source,
    unregister_conversation_source,
)
from app.modules.ai.service.embeddings import (
    REEMBED_WHEN_READ_ONLY,
    Embeddings,
    Hit,
    TextSource,
    on_article_workflow,
    on_work_item_changed,
    reembed_job,
    register_embedding_source,
    unregister_embedding_source,
)
from app.modules.ai.service.erasure import PERSON_ERASED
from app.modules.ai.service.gateway import AI_FEATURE, AiAnswer, Gateway, Record
from app.modules.ai.service.person_data import (
    RequestedRecords,
    register_requested_records,
    unregister_requested_records,
)
from app.modules.ai.service.providers import Message, provider_from
from app.modules.ai.service.realtime import CHANNELS, ROUTES
from app.modules.ai.service.records import (
    RecordAccess,
    register_record_access,
    register_visible_ids,
    unregister_record_access,
    unregister_visible_ids,
)
from app.modules.ai.service.settings import LOGS_VIEW, MANAGE
from app.modules.ai.service.summaries import on_conversation_changed
from app.shared.events import ConsumerSpec
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep, PausedCategory, Skip

PERMISSIONS = (
    PermissionSpec(MANAGE, AI_FEATURE),
    PermissionSpec(LOGS_VIEW, AI_FEATURE),  # the AI log (REQ-AI-033, WP-059a S4)
    # AI access per role (REQ-AI-028, REQ-ADM-029): writing help and summaries. The built-in
    # staff roles hold it; a custom role only when an admin gives it in the role editor.
    PermissionSpec(
        USE_WRITING,
        AI_FEATURE,
        defaults=(("technician", "all"), ("service_desk_manager", "all")),
    ),
)


EMBEDDINGS_STATE = "ai_embeddings"


def _register_knowledge() -> None:
    """Knowledge articles in the index (REQ-AI-059), through the knowledge module's public port.

    Registered here, as the knowledge module knows nothing of AI.
    """
    kb = knowledge_source.SOURCE_TYPE
    register_record_access(kb, knowledge_source.may_read_article)
    register_visible_ids(kb, knowledge_source.visible_article_ids)
    register_embedding_source(
        kb, knowledge_source.article_texts, knowledge_source.unindexed_article_ids
    )


async def _startup(app: FastAPI) -> None:
    settings = getattr(app.state, "settings", None) or get_settings()
    provider = provider_from(settings)
    setattr(app.state, GATEWAY_STATE, Gateway(provider, app.state.db))
    setattr(app.state, EMBEDDINGS_STATE, Embeddings(provider))
    _register_knowledge()


async def _shutdown(app: FastAPI) -> None:
    kb = knowledge_source.SOURCE_TYPE
    unregister_record_access(kb)
    unregister_visible_ids(kb)
    unregister_embedding_source(kb)
    gateway: Gateway | None = getattr(app.state, GATEWAY_STATE, None)
    if gateway is not None:
        await gateway.provider.aclose()


# At import too, not only at start (as work_items does for incidents): the consumers worker runs
# the hourly re-embed sweep without the API's startup hooks, so it never knew the knowledge
# source, and articles published before the index existed (or seeded, or imported without an
# event) were never backfilled (the shared stack: 67 incident rows, 0 article rows, 2026-12-03).
_register_knowledge()


module = ModuleSpec(
    name="ai",
    routers=[router],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
    events=EVENTS,
    permissions=PERMISSIONS,
    consumers=[
        PERSON_ERASED,
        # Incidents' text embedded for possible duplicates while AI is on (WP-038, D-134).
        ConsumerSpec(
            name="ai__record_embeddings",
            event_types=(
                "work_items.work_item.created",
                "work_items.work_item.updated",
                "work_items.work_item.deleted",
                "work_items.work_item.restored",
            ),
            handler=on_work_item_changed,
            # D-201: AI pauses; the hourly backfill indexes what was missed once writable again.
            when_read_only=Skip(PausedCategory.AI),
        ),
        # Knowledge articles indexed as they are published, withdrawn, deleted or restored
        # (REQ-AI-059), while AI and the index are on.
        ConsumerSpec(
            name="ai__knowledge_embeddings",
            event_types=("knowledge.article.workflow",),
            handler=on_article_workflow,
            when_read_only=Skip(PausedCategory.AI),  # D-201: AI pauses
        ),
        # A newer reply or note makes a record's summary stale (WP-038).
        ConsumerSpec(
            name="ai__summary_stale",
            event_types=(
                "work_items.conversation.added",
                "work_items.conversation.visibility_changed",
            ),
            handler=on_conversation_changed,
            # Kept although AI pauses: intake still adds replies (D-201), and a summary must not
            # pass for current once a newer entry exists (it only flags it; no model is called).
            when_read_only=Keep("D-201: a newer entry still marks a summary out of date"),
        ),
    ],
    realtime=ROUTES,
    channels=CHANNELS,
    schedules=[
        ScheduleSpec(
            "ai__purge_text",
            86400,
            purge_sweep,
            when_read_only=Keep("D-201: erasure and privacy keep running"),
        ),
        # Vectors of a previous embedding model, re-embedded with the configured one (D-131).
        ScheduleSpec("ai__reembed", 3600, reembed_job, when_read_only=REEMBED_WHEN_READ_ONLY),
    ],
)

__all__ = [
    "EMBEDDINGS_STATE",
    "GATEWAY_STATE",
    "AiAnswer",
    "ConversationEntry",
    "ConversationSource",
    "ConversationText",
    "Embeddings",
    "Gateway",
    "Hit",
    "Message",
    "Record",
    "RecordAccess",
    "RequestedRecords",
    "TextSource",
    "module",
    "register_conversation_source",
    "register_embedding_source",
    "register_record_access",
    "register_requested_records",
    "register_visible_ids",
    "unregister_conversation_source",
    "unregister_embedding_source",
    "unregister_record_access",
    "unregister_requested_records",
    "unregister_visible_ids",
]

# GDPR erasure (ADR-052): this module's port; the job refuses to run without it.
from app.modules.ai.service import person_data as _person_data  # noqa: E402

_person_data.register()
