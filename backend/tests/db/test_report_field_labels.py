"""Every field a report source offers has a name in words (rule d; QA round 5, R5-15).

The report builder names a field by `work_item.field.<name>`, else `report_field.<name>`
(console reports/names.ts `fieldLabelKey`, the server's `field_label` for exports). A source whose
fields have neither showed raw codes: the CMDB report read "Group by: type_id". This builds every
registered source as an administrator and checks each own field (custom fields carry their own
names; related ones their relation's) has a label in English, Arabic and Urdu.
"""

import pytest

from app.core.tenancy import TenantContext
from app.modules.analytics.service import related
from app.modules.identity_access import subject_for
from app.shared.labels import has_label
from app.shared.reporting import provider_for, registered_entities
from tests.db import test_incidents_api
from tests.db.test_incidents_api import World

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


async def test_every_report_field_has_a_name(world: World) -> None:
    a = world.a
    missing: dict[str, list[str]] = {}
    async with world.app.state.db.tenant_session(TenantContext(a.tenant, a.admin)) as session:
        subject = await subject_for(session, a.tenant, a.admin)
        for entity in registered_entities():
            source = await provider_for(entity).source(session, subject)
            for name, spec in source.fields.fields.items():
                if not spec.filterable or name.startswith("custom."):
                    continue
                if related.related_labels(source, name) is not None:
                    continue
                if not any(has_label(f"{p}.{name}") for p in ("work_item.field", "report_field")):
                    missing.setdefault(entity, []).append(name)
    assert missing == {}, f"add report_field.<name> labels (en, ar, ur): {missing}"
