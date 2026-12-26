"""The built-in "Open incidents by …" reports know which groupings are people (#1090 follow-up).

analytics' built-in reports are pure domain data, read at import time, so they can't ask
work_items' incident source which of its fields are people (rule e). They keep their own set
(`builtin.PERSON_GROUPINGS`), and this app-level test holds it to the source's own
`is_person` dimensions (lane B's #1090 review): a person field added to the incident source, or
grouped on by a new built-in report, fails here instead of quietly letting a workload report
become a per-person one (REQ-DSH-040).
"""

from app.modules.analytics.domain import builtin
from app.modules.work_items.service.reporting import DIMENSIONS


def test_the_built_in_person_groupings_are_the_incident_source_s_people() -> None:
    people = frozenset(name for name, dim in DIMENSIONS.items() if dim.is_person)
    assert people  # the real list (technician and requester today)
    grouped = {
        group.field
        for report in builtin.BUILTIN_REPORTS
        if report.code.startswith("incidents_open_by_")
        for group in report.definition.group_by
    }
    # Every grouping the shipped reports use is a person exactly when the source says so.
    assert {g for g in grouped if g in builtin.PERSON_GROUPINGS} == grouped & people
    assert people >= builtin.PERSON_GROUPINGS  # never a non-person kept to count only
