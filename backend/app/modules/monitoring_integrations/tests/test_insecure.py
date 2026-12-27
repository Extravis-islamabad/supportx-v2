"""A token never travels over plain http (lane C's QA, 12-15): said as such, refused on save."""

from app.modules.monitoring_integrations.domain.monitoring import INSECURE, UNREACHABLE
from app.modules.monitoring_integrations.infra.monetx_client import _reason
from app.modules.monitoring_integrations.service.connections import _url_problem
from app.shared.egress import EgressError


def test_an_insecure_refusal_is_its_own_reason_never_unreachable() -> None:
    assert _reason(EgressError("insecure")) == INSECURE
    assert _reason(EgressError("unreachable")) == UNREACHABLE


def test_plain_http_only_to_a_host_the_installation_lists_by_name() -> None:
    listed = frozenset({"localhost"})
    assert _url_problem("https://monetx.example.com", listed) is None
    assert _url_problem("http://monetx.example.com", listed) == "monitoring_base_url_insecure"
    assert _url_problem("http://127.0.0.1:18930", listed) == "monitoring_base_url_insecure"
    assert _url_problem("http://localhost:18930", listed) is None
    assert _url_problem("http://LOCALHOST.:18930", listed) is None
    assert _url_problem("ftp://monetx.example.com", listed) == "monitoring_base_url_invalid"
