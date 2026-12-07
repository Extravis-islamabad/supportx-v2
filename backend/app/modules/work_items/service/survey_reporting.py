"""Survey results as reporting sources (lane C, D-195; on lane A's survey engine, SV1).

Three entities, read through the reporting role's column grants (migration 0218):

- `survey_invite`: one row per sending, so response rate = answered / sent.
- `survey_response`: one row per answered survey: its level and channel.
- `survey_answer`: one row per coded answer: question and option.

**Never who answered** (Haider, 2026-11-30): no source names a person or a record, for any
survey, anonymous or not; 0218 grants neither, nor created_by / updated_by. Results are about
surveys. Test sendings never count.

**Scope:** results carry no record, so there is no group scope to apply. Rows come only for
`surveys.view_results` at scope `all`; any narrower scope gets an empty query, the rule lane A's
results screen (SV3) applies too.

A level, question or option code means something only within its survey, so those groupings
use composite values (`<survey>:<code>`, `<survey>:<question>:<code>`). Resolvers registered here
name them in the reader's language from the newest published version that holds the code: codes
are stable across versions (ADM-070 AC3), and older versions name only codes dropped since.
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Select, String, and_, case, cast, false, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import organization
from app.modules.identity_access import Subject
from app.modules.work_items.domain.surveys import text_in
from app.modules.work_items.infra.models import (
    SurveyAnswer,
    SurveyDefinition,
    SurveyInvite,
    SurveyResponse,
    SurveyVersion,
)
from app.modules.work_items.service.surveys import VIEW_RESULTS, anonymous_min_group
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.labels import label
from app.shared.reporting import (
    Dimension,
    DimensionKind,
    ReportingSource,
    SmallGroups,
    register_names,
    register_source,
    unregister_names,
    unregister_source,
)

INVITE = "survey_invite"
RESPONSE = "survey_response"
ANSWER = "survey_answer"
FEATURE = "incident"  # the surveys' permissions sit on the incidents feature (surveys.py)
# The realtime list a survey report follows (rule c) and nothing to drill into yet: the results
# screen (SV3) is lane A's, post-R1 (the console offers no drill for this path).
LIST_PATH = "survey_results"

SURVEY = "survey"
SURVEY_LEVEL = "survey_level"
SURVEY_QUESTION = "survey_question"
SURVEY_ANSWER = "survey_answer_value"
SEP = ":"
YES_NO = {"yes": "filter.yes", "no": "filter.no"}  # a yes/no answer's codes (SV2)
CHANNELS = frozenset({"portal", "mail", "mobile"})  # where a survey was answered (SV2)
# The record's type when the survey was sent (SV2's survey_invites.record_type, granted by
# 0222); NULL on sendings before SV2. Labels work_item_type.*.
RECORD_TYPE = "record_type"
RECORD_TYPES = frozenset({"incident", "service_request"})
SURVEY_AND_CODE = 2  # "<survey>:<code>"
SURVEY_QUESTION_CODE = 3  # "<survey>:<question>:<code>"

_D = DimensionKind


def _composite(*parts: Any) -> Any:  # noqa: ANN401 - SQL expressions
    """`a:b[:c]` as text, so a code is grouped within its survey (and question)."""
    pieces: list[Any] = []
    for index, part in enumerate(parts):
        if index:
            pieces.append(SEP)
        pieces.append(cast(part, String))
    return func.concat(*pieces)


def _live_invites() -> Any:  # noqa: ANN401 - SQL condition
    return and_(SurveyInvite.deleted_at.is_(None), SurveyInvite.is_test.is_(False))


def _of_survey(table: Any) -> Any:  # noqa: ANN401 - SQL join condition
    """The row's survey, for whether it is anonymous (D-199)."""
    return and_(
        SurveyDefinition.id == table.definition_id,
        SurveyDefinition.tenant_id == table.tenant_id,
    )


def _protected(identity: Any, *also: Any) -> Any:  # noqa: ANN401 - SQL expressions
    """D-199: `identity` when the row is an anonymous survey's answer, else NULL."""
    return case((and_(SurveyDefinition.anonymous.is_(True), *also), identity))


_RECORD_TYPE_FIELD = FilterField(SurveyInvite.record_type, FieldType.ENUM, values=RECORD_TYPES)
_RECORD_TYPE_DIMENSION = Dimension(_D.CODE, label_prefix="work_item_type")


# --- invites -------------------------------------------------------------------------------------

INVITE_FIELDS = ResourceFields(
    name=INVITE,
    fields={
        SURVEY: FilterField(SurveyInvite.definition_id, FieldType.UUID),
        "sent_at": FilterField(SurveyInvite.sent_at, FieldType.DATETIME, sortable=True),
        "answered_at": FilterField(SurveyInvite.answered_at, FieldType.DATETIME),
        "answered": FilterField(SurveyInvite.answered_at.is_not(None), FieldType.BOOLEAN),
        RECORD_TYPE: _RECORD_TYPE_FIELD,
    },
    id_column=SurveyInvite.id,
    default_sort=("-sent_at",),
)
INVITE_DIMENSIONS: Mapping[str, Dimension] = {
    SURVEY: Dimension(_D.REFERENCE, reference=SURVEY),
    "sent_at": Dimension(_D.DATETIME),
    "answered_at": Dimension(_D.DATETIME),
    "answered": Dimension(_D.BOOLEAN),
    RECORD_TYPE: _RECORD_TYPE_DIMENSION,
}

# --- responses -----------------------------------------------------------------------------------

RESPONSE_FIELDS = ResourceFields(
    name=RESPONSE,
    fields={
        SURVEY: FilterField(SurveyResponse.definition_id, FieldType.UUID),
        SURVEY_LEVEL: FilterField(
            _composite(SurveyResponse.definition_id, SurveyResponse.level), FieldType.STRING
        ),
        # SV2's closed set (survey_answers.py): portal, mail, mobile; labels survey_channel.*.
        "channel": FilterField(SurveyResponse.channel, FieldType.ENUM, values=CHANNELS),
        "answered_at": FilterField(SurveyResponse.answered_at, FieldType.DATETIME, sortable=True),
        RECORD_TYPE: _RECORD_TYPE_FIELD,
    },
    id_column=SurveyResponse.id,
    default_sort=("-answered_at",),
)
RESPONSE_DIMENSIONS: Mapping[str, Dimension] = {
    SURVEY: Dimension(_D.REFERENCE, reference=SURVEY),
    SURVEY_LEVEL: Dimension(_D.REFERENCE, reference=SURVEY_LEVEL),
    "channel": Dimension(_D.CODE, label_prefix="survey_channel"),
    "answered_at": Dimension(_D.DATETIME),
    RECORD_TYPE: _RECORD_TYPE_DIMENSION,
}

# --- answers -------------------------------------------------------------------------------------

ANSWER_FIELDS = ResourceFields(
    name=ANSWER,
    fields={
        SURVEY: FilterField(SurveyResponse.definition_id, FieldType.UUID),
        SURVEY_QUESTION: FilterField(
            _composite(SurveyResponse.definition_id, SurveyAnswer.question_key), FieldType.STRING
        ),
        SURVEY_ANSWER: FilterField(
            _composite(
                SurveyResponse.definition_id, SurveyAnswer.question_key, SurveyAnswer.value_code
            ),
            FieldType.STRING,
        ),
        "answered_at": FilterField(SurveyResponse.answered_at, FieldType.DATETIME, sortable=True),
        RECORD_TYPE: _RECORD_TYPE_FIELD,
    },
    id_column=SurveyAnswer.id,
    default_sort=("-answered_at",),
)
ANSWER_DIMENSIONS: Mapping[str, Dimension] = {
    SURVEY: Dimension(_D.REFERENCE, reference=SURVEY),
    SURVEY_QUESTION: Dimension(_D.REFERENCE, reference=SURVEY_QUESTION),
    SURVEY_ANSWER: Dimension(_D.REFERENCE, reference=SURVEY_ANSWER),
    "answered_at": Dimension(_D.DATETIME),
    RECORD_TYPE: _RECORD_TYPE_DIMENSION,
}


def may_report(subject: Subject) -> bool:
    """Results for a plain scope-`all` grant only; narrower or rule-bound grants see nothing.

    The same rule as the live list (`survey_results`) and lane A's results screen: results carry
    no record, so a grant's condition (about records) can't be applied, and none is assumed.
    """
    return any(
        g.scope == "all" and g.condition is None for g in subject.grants.get(VIEW_RESULTS, ())
    )


def invite_rows(subject: Subject) -> Select[Any]:
    """Live, real sendings (never test ones), or nothing without the right at scope all."""
    rows = (
        select(SurveyInvite.id)
        .join(SurveyDefinition, _of_survey(SurveyInvite))
        .where(_live_invites())
    )
    return rows if may_report(subject) else rows.where(false())


def response_rows(subject: Subject) -> Select[Any]:
    """Live responses to real sendings."""
    rows = (
        select(SurveyResponse.id)
        .join(
            SurveyInvite,
            and_(
                SurveyInvite.id == SurveyResponse.invite_id,
                SurveyInvite.tenant_id == SurveyResponse.tenant_id,
            ),
        )
        .join(SurveyDefinition, _of_survey(SurveyResponse))
        .where(SurveyResponse.deleted_at.is_(None), _live_invites())
    )
    return rows if may_report(subject) else rows.where(false())


def answer_rows(subject: Subject) -> Select[Any]:
    """Live coded answers of live responses to real sendings."""
    rows = (
        select(SurveyAnswer.id)
        .join(
            SurveyResponse,
            and_(
                SurveyResponse.id == SurveyAnswer.response_id,
                SurveyResponse.tenant_id == SurveyAnswer.tenant_id,
            ),
        )
        .join(
            SurveyInvite,
            and_(
                SurveyInvite.id == SurveyResponse.invite_id,
                SurveyInvite.tenant_id == SurveyResponse.tenant_id,
            ),
        )
        .join(SurveyDefinition, _of_survey(SurveyResponse))
        .where(
            SurveyAnswer.deleted_at.is_(None),
            SurveyResponse.deleted_at.is_(None),
            _live_invites(),
        )
    )
    return rows if may_report(subject) else rows.where(false())


class _SurveySource:
    """One survey entity for reports."""

    def __init__(  # noqa: PLR0913, PLR0917 - a source's parts, explicit, built once per entity
        self,
        entity: str,
        rows: Any,  # noqa: ANN401 - Callable[[Subject], Select[Any]]
        fields: ResourceFields,
        dimensions: Mapping[str, Dimension],
        protected: Any,  # noqa: ANN401 - SQL expression: an anonymous survey's response, or NULL
        closed_on: Any,  # noqa: ANN401 - SQL column: the date that must fall in a closed week
    ) -> None:
        self._entity = entity
        self._rows = rows
        self._fields = fields
        self._dimensions = dimensions
        self._protected = protected
        self._closed_on = closed_on

    @property
    def entity(self) -> str:
        """Entity code."""
        return self._entity

    @property
    def feature(self) -> str:
        """The surveys' licence feature."""
        return FEATURE

    @property
    def permission(self) -> str:
        """Survey results."""
        return VIEW_RESULTS

    async def source(self, session: AsyncSession, subject: Any) -> ReportingSource:  # noqa: ANN401 - Subject; the port is typed for shared code
        """The entity as `subject` may report on it (all of it at scope all, else nothing).

        D-199: a group holding fewer than the tenant's minimum of anonymous surveys' responses
        (default 5, never below 3; lane A's survey settings) is withheld. D-202: dates only in
        whole calendar weeks or wider, unless the report keeps to surveys that are not anonymous.
        D-203: and then only closed weeks count, up to the start of the current one.
        """
        if not isinstance(subject, Subject):
            raise TypeError(subject)
        return ReportingSource(
            entity=self._entity,
            rows=self._rows(subject),
            fields=self._fields,
            dimensions=self._dimensions,
            list_path=LIST_PATH,
            small_groups=await self._small_groups(session),
        )

    async def _small_groups(self, session: AsyncSession) -> SmallGroups | None:
        """D-199, D-202 and D-203 while the tenant has an anonymous survey, else None.

        Deleted surveys count too: their results stay protected.
        """
        rows = (
            await session.execute(select(SurveyDefinition.id, SurveyDefinition.anonymous))
        ).all()
        if not any(anonymous for _, anonymous in rows):
            return None
        named = frozenset(str(survey) for survey, anonymous in rows if not anonymous)
        return SmallGroups(
            self._protected,
            await anonymous_min_group(session),
            whole_weeks=True,
            exempt=(SURVEY, named),
            closed_on=self._closed_on,
            # Lane B's #725 review: boundaries in the tenant's zone, never the caller's.
            zone=(await organization.regional_defaults(session, None)).time_zone,
            # D-210 (Haider, 2026-12-07): besides dates, a report filters on the survey only;
            # an answer value adds up within its question ("<survey>:<question>:<code>").
            filter_fields=frozenset({SURVEY}),
            partitions={SURVEY_ANSWER: _question_of},
            default_pin=await _latest_survey(session),
        )


async def _latest_survey(session: AsyncSession) -> str | None:
    """The tenant's most recent published survey still in use: a built-in report opens on it."""
    latest = await session.scalar(
        select(SurveyDefinition.id)
        .where(
            SurveyDefinition.published_version.is_not(None),
            SurveyDefinition.retired_at.is_(None),
            SurveyDefinition.deleted_at.is_(None),
        )
        .order_by(SurveyDefinition.created_at.desc(), SurveyDefinition.id.desc())
        .limit(1)
    )
    return str(latest) if latest is not None else None


def _question_of(key: Any) -> Any:  # noqa: ANN401 - a grouping key from the database
    """The question an answer value belongs to (its "<survey>:<question>" part)."""
    return key.rsplit(":", 1)[0] if isinstance(key, str) else key


SOURCES = (
    # An invite is protected once answered: "answered" is what the anonymous person did.
    _SurveySource(
        INVITE,
        invite_rows,
        INVITE_FIELDS,
        INVITE_DIMENSIONS,
        _protected(SurveyInvite.id, SurveyInvite.answered_at.is_not(None)),
        # D-203: sendings of closed weeks. Whether one was answered is as of now (the guide says
        # so): an answer says only that someone answered, never what.
        SurveyInvite.sent_at,
    ),
    _SurveySource(
        RESPONSE,
        response_rows,
        RESPONSE_FIELDS,
        RESPONSE_DIMENSIONS,
        _protected(SurveyResponse.id),
        SurveyResponse.answered_at,
    ),
    # Answers count their responses: one person's answers to several questions are one.
    _SurveySource(
        ANSWER,
        answer_rows,
        ANSWER_FIELDS,
        ANSWER_DIMENSIONS,
        _protected(SurveyResponse.id),
        SurveyResponse.answered_at,
    ),
)


# --- names ---------------------------------------------------------------------------------------


def _ids(values: Sequence[str]) -> dict[str, uuid.UUID]:
    """The survey ID of each value (`<survey>[:...]`); unreadable values are left out."""
    found: dict[str, uuid.UUID] = {}
    for value in values:
        try:
            found[value] = uuid.UUID(value.split(SEP, 1)[0])
        except ValueError:
            continue
    return found


async def _survey_names(
    session: AsyncSession, ids: set[uuid.UUID], language: str
) -> dict[uuid.UUID, str]:
    rows = await session.execute(
        select(SurveyDefinition.id, SurveyDefinition.names).where(SurveyDefinition.id.in_(ids))
    )
    return {r.id: name for r in rows if (name := text_in(r.names, language))}


async def _versions(
    session: AsyncSession, ids: set[uuid.UUID]
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Each survey's published contents, newest first (the newest holding a code names it)."""
    rows = await session.execute(
        select(SurveyVersion.definition_id, SurveyVersion.content)
        .where(SurveyVersion.definition_id.in_(ids), SurveyVersion.deleted_at.is_(None))
        .order_by(SurveyVersion.definition_id, SurveyVersion.number.desc())
    )
    found: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for definition_id, content in rows:
        found.setdefault(definition_id, []).append(dict(content or {}))
    return found


def _level_label(contents: list[dict[str, Any]], code: str, language: str) -> str | None:
    for content in contents:
        for level in content.get("scale") or []:
            if str(level.get("code")) == code:
                return text_in(level.get("label"), language)
    return None


def _question(contents: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """The question `key` in each version that has it, newest first."""
    return [q for c in contents for q in c.get("questions") or [] if str(q.get("key")) == key]


def _question_label(contents: list[dict[str, Any]], key: str, language: str) -> str | None:
    for q in _question(contents, key):
        if label := text_in(q.get("label"), language):
            return label
    return None


def _option_label(contents: list[dict[str, Any]], key: str, code: str, language: str) -> str | None:
    """An answer's wording: its option, a rating's scale level, or yes / no."""
    for q in _question(contents, key):
        # A rating answers with the survey's scale.
        if q.get("kind") == "rating" and (found := _level_label(contents, code, language)):
            return found
        if q.get("kind") == "yes_no" and code in YES_NO:
            return label(YES_NO[code], language)
        for option in q.get("options") or []:
            if str(option.get("code")) == code:
                return text_in(option.get("label"), language)
    return None


async def survey_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Survey names in the reader's language (then English)."""
    del field
    ids = _ids(values)
    names = await _survey_names(session, set(ids.values()), language)
    return {value: names[i] for value, i in ids.items() if i in names}


async def level_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """`<survey> · <level>`: the level's newest wording."""
    del field
    ids = _ids(values)
    wanted = set(ids.values())
    names = await _survey_names(session, wanted, language)
    contents = await _versions(session, wanted)
    found: dict[str, str] = {}
    for value, survey in ids.items():
        parts = value.split(SEP, 1)
        label = (
            _level_label(contents.get(survey, []), parts[1], language)
            if len(parts) == SURVEY_AND_CODE
            else None
        )
        if label and survey in names:
            found[value] = f"{names[survey]} · {label}"
    return found


async def question_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """`<survey> · <question>`."""
    del field
    ids = _ids(values)
    wanted = set(ids.values())
    names = await _survey_names(session, wanted, language)
    contents = await _versions(session, wanted)
    found: dict[str, str] = {}
    for value, survey in ids.items():
        parts = value.split(SEP, 1)
        label = (
            _question_label(contents.get(survey, []), parts[1], language)
            if len(parts) == SURVEY_AND_CODE
            else None
        )
        if label and survey in names:
            found[value] = f"{names[survey]} · {label}"
    return found


async def answer_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """`<question> · <option>`."""
    del field
    ids = _ids(values)
    contents = await _versions(session, set(ids.values()))
    found: dict[str, str] = {}
    for value, survey in ids.items():
        parts = value.split(SEP, 2)
        if len(parts) != SURVEY_QUESTION_CODE:
            continue
        versions = contents.get(survey, [])
        question = _question_label(versions, parts[1], language)
        option = _option_label(versions, parts[1], parts[2], language)
        if question and option:
            found[value] = f"{question} · {option}"
    return found


NAMES = {
    SURVEY: survey_names,
    SURVEY_LEVEL: level_names,
    SURVEY_QUESTION: question_names,
    SURVEY_ANSWER: answer_names,
}


def register() -> None:
    """Make survey results reportable and their values nameable (module startup)."""
    for source in SOURCES:
        register_source(source)
    for kind, resolver in NAMES.items():
        register_names(kind, resolver)


def unregister() -> None:
    """Undo `register` (module shutdown, tests)."""
    for source in SOURCES:
        unregister_source(source.entity)
    for kind in NAMES:
        unregister_names(kind)
