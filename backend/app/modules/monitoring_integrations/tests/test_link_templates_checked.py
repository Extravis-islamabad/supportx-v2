"""REQ-INT-047: a connection's link templates on save (the service's checks, no I/O)."""

import pytest

from app.core.errors import ValidationFailed
from app.modules.monitoring_integrations.infra.models import MonitoringConnection
from app.modules.monitoring_integrations.service.connections import _checked

BASE = "https://monetx.example.com"
PROBLEM = f"{BASE}/problems/{{problem_id}}"
DEVICE = f"{BASE}/hosts/{{host_id}}"


def _codes(error: ValidationFailed) -> dict[str, str]:
    return {e.field: e.code for e in error.errors}


def test_good_templates_are_kept_and_empty_is_none() -> None:
    out = _checked(
        {"name": "M", "base_url": BASE, "problem_url_template": PROBLEM, "device_url_template": ""}
    )
    assert out["problem_url_template"] == PROBLEM
    assert out["device_url_template"] is None


def test_bad_templates_are_labelled_field_errors() -> None:
    with pytest.raises(ValidationFailed) as caught:
        _checked(
            {
                "name": "M",
                "base_url": BASE,
                "problem_url_template": "javascript:alert(1)",
                "device_url_template": "https://elsewhere.example.com/{host_id}",
            }
        )
    assert _codes(caught.value) == {
        "body.problem_url_template": "monitoring_link_template_invalid",
        "body.device_url_template": "monitoring_link_template_invalid",
    }


def test_a_new_address_rechecks_the_stored_templates() -> None:
    row = MonitoringConnection(
        name="M", base_url=BASE, problem_url_template=PROBLEM, device_url_template=None
    )
    with pytest.raises(ValidationFailed) as caught:
        _checked({"base_url": "https://moved.example.com"}, row)
    assert _codes(caught.value) == {"body.problem_url_template": "monitoring_link_template_invalid"}
    # Changing the template with the address together is fine.
    out = _checked(
        {
            "base_url": "https://moved.example.com",
            "problem_url_template": "https://moved.example.com/p/{problem_id}",
        },
        row,
    )
    assert out["problem_url_template"] == "https://moved.example.com/p/{problem_id}"


def test_a_template_alone_is_checked_against_the_stored_address() -> None:
    row = MonitoringConnection(name="M", base_url=BASE)
    assert _checked({"device_url_template": DEVICE}, row)["device_url_template"] == DEVICE
    with pytest.raises(ValidationFailed):
        _checked({"device_url_template": "https://moved.example.com/{host_id}"}, row)
