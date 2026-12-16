"""How a person is searched by text, for everyone (WP-057 S4c-3, D-180).

Lane B's and the coordinator's conditions: the one place that decides, so no search path keeps
an e-mail match by accident:

- staff: name and e-mail words, word forms in Arabic and Urdu, and typos (WP-027);
- a vendor support session (its contacts are always masked): the display name only, matched in
  the query itself, never the e-mail, username, phone or employee number, so typing part of an
  address ("ahmed@acme", "acme.com") finds nobody;
- a support session whose grant masks names too (0188): refused, 403 `person_search_masked`.
"""

import re

from sqlalchemy import ColumnElement, and_, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access.infra.models import User
from app.modules.identity_access.service.masking import (
    contacts_masked,
    names_masked,
    refuse_masked_person_search,
)
from app.shared.search import ENGINE, Match, SearchDocument, normalize

# Where people's searchable text lives (migration 0020): name and email words, and the name's
# trigrams for typos. Every staff people search uses it: the directory, pickers, assignees.
PEOPLE = SearchDocument(
    vector=User.__table__.c.search_vector, short_text=User.__table__.c.search_name
)


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def person_match(
    session: AsyncSession, text: str, *, names_only: bool = False
) -> Match | None:
    """The predicate and rank for a person search by `text`; None when nothing is searchable.

    Raises 403 `person_search_masked` when the request withholds names.
    """
    if names_masked(session):
        refuse_masked_person_search(session)
    if names_only or contacts_masked(session):
        return name_only_match(text)
    return await ENGINE.match(session, PEOPLE, text)


# pg_trgm word similarity at or above this matches a name (typos, Arabic and Urdu spellings).
NAME_SIMILARITY = 0.5
# Trigrams on fewer characters are noise: below this a name matches by substring only.
TRIGRAM_FROM = 3
_ISOLATES = re.compile("[\u2066-\u2069\u200e\u200f]")


def typed_name(text: str) -> str:
    """The text as typed for a name search: direction marks and isolates out, spaces folded."""
    return " ".join(_ISOLATES.sub("", text).split())


# Name columns: display and first name are never NULL, the last name may be.
NameColumn = ColumnElement[str] | ColumnElement[str | None]


def name_only_match(text: str) -> Match | None:
    """A search on people's NAMES only, never their e-mail, username, phone or employee number.

    Display, first and last name (lane B's #566 review; the D-237 picker, lane B's split).
    Matches when any name contains the text (LIKE metacharacters escaped, so "%" lists nobody),
    or, from TRIGRAM_FROM characters, when the text is NAME_SIMILARITY alike to a name by word
    (pg_trgm's word_similarity, so typos and Arabic or Urdu spellings match, not only rank). A
    name that is an address never matches. None when nothing is searchable.

    Widened on 12-17 from display_name alone to first and last name too (names are shown to
    vendor support by default, D-180/181; only contacts are masked).
    """
    typed = typed_name(text)
    if not typed:
        return None
    # search_name is display_name folded as search folds it (hamza forms, diacritics, Urdu
    # letters, digits; migration 0020): still a name only, never the e-mail.
    folded = normalize(typed)

    # A name holding an address never matches: a sign-in without a name claim stores the e-mail
    # as the name (lane B's #566 review). The display name's excludes the whole row (below, and
    # search_name is made from it); a first or last name's only stops that column matching.
    def clean(column: NameColumn) -> ColumnElement[bool]:
        return ~func.coalesce(column, "").contains("@", autoescape=True)

    columns: list[tuple[NameColumn, str, ColumnElement[bool] | None]] = [
        (User.display_name.expression, typed, None),
        (User.first_name.expression, typed, clean(User.first_name.expression)),
        (User.last_name.expression, typed, clean(User.last_name.expression)),
        (User.__table__.c.search_name, folded, None),  # a table column, never mapped
    ]
    matches: list[ColumnElement[bool]] = []
    for column, value, guard in columns:
        if not value:
            continue
        found: ColumnElement[bool] = column.ilike(_like(value), escape="\\")
        if len(typed) >= TRIGRAM_FROM:
            found = or_(found, func.word_similarity(value, column) >= NAME_SIMILARITY)
        matches.append(found if guard is None else and_(found, guard))
    return Match(
        predicate=or_(*matches) & ~User.display_name.contains("@", autoescape=True),
        rank=func.similarity(User.display_name, typed),
    )
