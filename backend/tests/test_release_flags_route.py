"""GET /api/v1/release-flags (ADR-058) needs a signed-in session.

Here, not beside the registry: app.shared may not import app.main (the platform layers contract).
"""

from fastapi.testclient import TestClient

from app.main import create_app
from conftest import make_settings


def test_the_route_needs_a_signed_in_session() -> None:
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/api/v1/release-flags")
    assert response.status_code == 401
