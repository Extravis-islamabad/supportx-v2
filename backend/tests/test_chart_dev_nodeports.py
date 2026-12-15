"""Fixed NodePorts sit in Kubernetes' static band, never where random ones are drawn (k3d dev).

Since Kubernetes 1.27 the NodePort range is split: a low static band (for 30000-32767 it is
30000-30085: 2768 ports, 1/32 of them, at least 16 and at most 128) is left for fixed ports, and
random NodePorts are drawn from above it first. A fixed port above the band can be taken at random
by any Service created earlier (a LoadBalancer, a prerequisite chart): on #869's runs
`supportx-pg-dev`'s 30432 was "already allocated". Every fixed NodePort in the chart's values and
every NodePort the k3d configs map stays in the band, and the two agree.
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / "deploy" / "helm" / "supportx"
STATIC_BAND = range(30000, 30086)  # the default 30000-32767 range's static band


def _fixed_node_ports() -> dict[str, int]:
    found: dict[str, int] = {}

    def walk(node: object, path: str, source: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                here = f"{path}.{key}" if path else str(key)
                if key in {"devNodePort", "nodePort"} and isinstance(value, int) and value > 0:
                    found[f"{source}:{here}"] = value
                walk(value, here, source)
        elif isinstance(node, list):
            for item in node:
                walk(item, path, source)

    for values in sorted(CHART.glob("values*.yaml")):
        walk(yaml.safe_load(values.read_text(encoding="utf-8")) or {}, "", values.name)
    return found


def _k3d_mapped_ports() -> dict[str, int]:
    found: dict[str, int] = {}
    for config in sorted((ROOT / "deploy" / "k3d").glob("cluster*.yaml")):
        for entry in yaml.safe_load(config.read_text(encoding="utf-8")).get("ports", []):
            match = re.fullmatch(r"(?:[\d.]+:)?\d+:(\d+)", str(entry["port"]))
            if match and int(match.group(1)) >= 30000:  # a NodePort, not the load balancer's 80
                found[f"{config.name}:{entry['port']}"] = int(match.group(1))
    return found


def test_every_fixed_node_port_is_in_the_static_band() -> None:
    fixed = _fixed_node_ports()
    assert fixed, "no fixed NodePort found: the walk read nothing"
    outside = {where: port for where, port in fixed.items() if port not in STATIC_BAND}
    assert outside == {}, f"fixed NodePorts outside 30000-30085: {outside}"


def test_every_k3d_node_port_mapping_is_in_the_band_and_matches_the_chart() -> None:
    mapped = _k3d_mapped_ports()
    assert mapped, "no NodePort mapping found in deploy/k3d"
    assert all(port in STATIC_BAND for port in mapped.values()), mapped
    assert set(mapped.values()) <= set(_fixed_node_ports().values()), (
        "a k3d mapping points at a NodePort the chart does not fix",
        mapped,
    )
