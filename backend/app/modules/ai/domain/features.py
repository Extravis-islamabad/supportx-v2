"""AI features and their areas (REQ-AI-027). Pure.

A feature is one thing AI does for a person. Each has a stable code (labels `ai_feature.<code>`),
an area for grouping on the settings screen (`ai_area.<area>`), and the permission a person must
hold to use it, checked by the gateway before anything else (REQ-AI-025).

AI access per role (REQ-AI-028, REQ-ADM-029): besides the record permission, a feature may need an
AI permission of its own, given per role in the role editor. Writing help and summaries need
`ai.use_writing`; the built-in technician and service desk roles hold it, a custom role only
when an admin gives it.
"""

from dataclasses import dataclass
from enum import StrEnum


class AiArea(StrEnum):
    """Groups on the AI settings screen."""

    WRITING = "writing"
    SUMMARIES = "summaries"
    PREDICTIONS = "predictions"
    KNOWLEDGE = "knowledge"


# "Use writing help and summaries" (REQ-ADM-029): the role editor's AI permission.
USE_WRITING = "ai.use_writing"


@dataclass(frozen=True)
class FeatureSpec:
    """One AI feature."""

    code: str
    area: AiArea
    permission: str  # the record permission the feature works under (incidents.reply ...)
    ai_permission: str | None = None  # the AI access a role must give (REQ-AI-028)
    # REQ-AI-017: the input a feature reads, in characters; over it, the newest part is kept and
    # the answer says so. Shown on the settings page.
    input_limit: int = 24_000

    @property
    def permissions(self) -> tuple[str, ...]:
        """Every permission a person must hold to use it, the record's first."""
        return (
            (self.permission,)
            if self.ai_permission is None
            else (
                self.permission,
                self.ai_permission,
            )
        )


# WP-038 builds the incident features on these codes (REQ-INC-022, 136, 137).
FEATURES: tuple[FeatureSpec, ...] = (
    FeatureSpec("reply_draft", AiArea.WRITING, "incidents.reply", USE_WRITING),
    FeatureSpec("text_improve", AiArea.WRITING, "incidents.reply", USE_WRITING),
    FeatureSpec("conversation_summary", AiArea.SUMMARIES, "incidents.view", USE_WRITING),
    FeatureSpec("possible_duplicates", AiArea.PREDICTIONS, "incidents.create"),
)
BY_CODE = {feature.code: feature for feature in FEATURES}

# The feature whose switch decides whether records are embedded at all (D-134): switched off,
# nothing is indexed and the tenant's vectors are deleted.
INDEX_FEATURE = "possible_duplicates"


def feature(code: str) -> FeatureSpec | None:
    """The feature with this code, or None."""
    return BY_CODE.get(code)


def input_limit(code: str) -> int:
    """A feature's stated input limit (characters); the default for an unknown code."""
    found = BY_CODE.get(code)
    return (
        found.input_limit if found is not None else FeatureSpec("", AiArea.WRITING, "").input_limit
    )
