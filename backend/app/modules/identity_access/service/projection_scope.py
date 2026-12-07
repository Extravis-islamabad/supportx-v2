"""A record type's scope predicate, moved onto a report projection's view (ADR-056 §3, ADR-053).

A projection's `visible_rows(subject)` must apply exactly the rules its owner's list applies,
but over the projection's view (`rpt_<module>_<name>`), never the base table, which the
reporting role may not read. Rather than a second copy of the rules (which would drift), the
owner builds the very predicate its list uses (`scope_filter`, ADR-053's narrowing inside it)
and `rebound` swaps each base-table column for the view's column of the same name.

Every column a scope, a grant condition or a fine-grained rule can name must therefore be in
the view (as an internal column when it is not offered); a column missing from the view raises
`UnboundColumnError` instead of leaving a reference to the base table behind. An uncorrelated
subquery (a type subtree) is moved too when its table is in `targets`; tables not in `targets`
are left as they are, so the reporting role must be able to read them.
"""

from collections.abc import Mapping

from sqlalchemy import ColumnElement, FromClause, Table
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import ColumnClause

from app.modules.identity_access.domain.policy import Subject
from app.modules.identity_access.service.policy import ResourceType, scope_filter


class UnboundColumnError(LookupError):
    """A scope predicate names a base-table column its projection's view does not carry."""


def rebound(
    predicate: ColumnElement[bool], targets: Mapping[Table, FromClause]
) -> ColumnElement[bool]:
    """`predicate` with every column of a table in `targets` replaced by its view's column.

    A table met as a FROM (inside a subquery) becomes the view too. Bound values, CTEs and
    every other element are kept as they are.
    """

    def replace(
        element: visitors.ExternallyTraversible, **_: object
    ) -> visitors.ExternallyTraversible | None:
        if isinstance(element, ColumnClause):
            table = element.table
            if isinstance(table, Table) and table in targets:
                target = targets[table]
                column = target.c.get(element.name)
                if column is None:
                    missing = f"{table.name}.{element.name}"
                    raise UnboundColumnError(missing)
                return column
            return None
        if isinstance(element, Table) and element in targets:
            return targets[element]
        return None

    return visitors.replacement_traverse(predicate, {}, replace)


def scope_filter_on(
    subject: Subject,
    permission: str,
    resource_type: ResourceType,
    targets: Mapping[Table, FromClause],
) -> ColumnElement[bool]:
    """`scope_filter(subject, permission, resource_type)`, over the view(s) in `targets`."""
    return rebound(scope_filter(subject, permission, resource_type), targets)


__all__ = ["UnboundColumnError", "rebound", "scope_filter_on"]
