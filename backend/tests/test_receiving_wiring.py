"""B3 receiving's registrations are in place once the API app is built (lane C's caution).

Receiving refuses (fails closed) when work_items' approvers lookup or assets' licence receiver
is missing, and both are registered at import. So the app that serves receiving must have
imported both modules. Receiving is API-only today; a worker that ever receives must pass this
same check.
"""

from app.main import create_app
from app.modules.procurement import licence_receiver
from app.modules.procurement.service import receiving
from conftest import make_settings


def test_the_api_app_registers_the_approvers_lookup_and_the_licence_receiver() -> None:
    create_app(make_settings())
    assert receiving._APPROVERS, "work_items did not register approvers_of"  # noqa: SLF001 - the registry under test
    assert licence_receiver() is not None, "assets did not register its licence receiver"
