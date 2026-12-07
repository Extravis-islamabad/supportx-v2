"""Every Traefik config the repo ships refuses TLS below 1.2 (REQ-SEC-039 AC1).

TLS ends at k3s's bundled Traefik. Its Gateway API provider gives the HTTPS listener's routes no
TLS option of their own, so the protocol floor is Traefik's `default` TLSOption, set through
`tlsOptions.default` in each HelmChartConfig (deploy/k3d/traefik-config.yaml says why). A profile
whose file lacks it would fall back to whatever Traefik's built-in default is in that version.
The k3d smoke proves the handshake itself (deploy/k3d/tls-check.sh); this guards the files.
"""

import re
from pathlib import Path

import pytest

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
CONFIGS = sorted(
    p
    for p in (
        DEPLOY / "k3d" / "traefik-config.yaml",  # single-node k3d and single-node k3s installs
        DEPLOY / "k3s" / "traefik-ha.yaml",  # HA installs and the k3d HA cluster
        DEPLOY / "staging" / "traefik-config.yaml",  # the staging laptop (D-169)
    )
    if p.exists()
)
# Forward secrecy (ECDHE) with an AEAD cipher (AES-GCM or ChaCha20-Poly1305), TLS 1.2 names as
# Traefik spells them (pkg/tls/cipher.go). TLS 1.3 suites are not configurable in Go.
MODERN = re.compile(
    r"^TLS_ECDHE_(ECDSA|RSA)_WITH_(AES_128_GCM_SHA256|AES_256_GCM_SHA384|CHACHA20_POLY1305_SHA256)$"
)


def _tls_options(text: str) -> str:
    """The indented block under `tlsOptions:` in a HelmChartConfig's valuesContent."""
    found = re.search(
        r"^(?P<indent> +)tlsOptions:\n(?P<body>(?:(?P=indent) +.*\n)+)", text, re.MULTILINE
    )
    return found.group("body") if found else ""


def _ciphers(block: str) -> list[str]:
    return re.findall(r"^ +- (TLS_\w+)\s*$", block, re.MULTILINE)


@pytest.mark.parametrize("config", CONFIGS, ids=lambda p: str(p.relative_to(DEPLOY)))
def test_the_default_tls_option_sets_tls_1_2_and_modern_ciphers(config: Path) -> None:
    block = _tls_options(config.read_text())
    assert block, f"{config.name}: no tlsOptions block (REQ-SEC-039 AC1)"
    assert re.search(r"^ +default:\n", block, re.MULTILINE), (
        f"{config.name}: tlsOptions has no `default`"
    )
    assert re.search(r"^ +minVersion: VersionTLS12\s*$", block, re.MULTILINE), (
        f"{config.name}: tlsOptions.default must set minVersion: VersionTLS12"
    )
    assert "maxVersion" not in block, f"{config.name}: no maxVersion (TLS 1.3 stays on)"
    ciphers = _ciphers(block)
    assert ciphers, f"{config.name}: tlsOptions.default needs its cipherSuites list"
    weak = [c for c in ciphers if not MODERN.match(c)]
    assert not weak, f"{config.name}: ciphers outside ECDHE + AES-GCM/ChaCha20: {weak}"


def test_every_profile_carries_the_same_tls_policy() -> None:
    blocks = {p.relative_to(DEPLOY): _tls_options(p.read_text()) for p in CONFIGS}
    assert len(set(blocks.values())) == 1, f"the tlsOptions blocks differ: {list(blocks)}"


def test_every_traefik_helmchartconfig_in_deploy_is_checked() -> None:
    """A new profile's Traefik file must join CONFIGS (and so carry the TLS floor)."""
    shipped = {
        p
        for p in DEPLOY.rglob("*.yaml")
        if "kind: HelmChartConfig" in (text := p.read_text())
        and re.search(r"^  name: traefik$", text, re.MULTILINE)
    }
    assert shipped == set(CONFIGS), f"unchecked Traefik configs: {sorted(shipped - set(CONFIGS))}"
    assert len(CONFIGS) >= 3
