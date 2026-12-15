"""Every release flag, declared once (ADR-058).

A release flag says whether a piece of unfinished work is shown yet (architecture.md §16.1). It
never gates licensing, where entitlements stay the only gate and stay truthful, and it never
branches on deployment mode (CLAUDE.md rule 5f). Each flag is temporary: its owner removes it
once the work ships.

A flag named after an entitlement feature (`projects`) hides that feature's unbuilt module: the
licence page then lists the feature under "coming in a later release" instead of as available.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ReleaseFlag:
    """One flag: its code, the value when settings say nothing, who removes it, its label key."""

    code: str
    default: bool
    owner: str  # who removes the flag once the work ships (a lane, or the coordinator)
    label: str  # the labels package key that names it


# Seeded off (ADR-058 §6): Enterprise modules that aren't built yet (QA 12-14 item 4). `esm`
# (desks) is hidden for the POC (D-226): its routes refuse and the UI hides desks; no data goes.
FLAGS: tuple[ReleaseFlag, ...] = (
    ReleaseFlag("projects", default=False, owner="coordinator", label="feature.projects"),
    ReleaseFlag("msp", default=False, owner="coordinator", label="feature.msp"),
    ReleaseFlag("sandbox", default=False, owner="coordinator", label="feature.sandbox"),
    ReleaseFlag(
        "config_as_code", default=False, owner="coordinator", label="feature.config_as_code"
    ),
    ReleaseFlag(
        "custom_functions", default=False, owner="coordinator", label="feature.custom_functions"
    ),
    ReleaseFlag(
        "compliance_packs", default=False, owner="coordinator", label="feature.compliance_packs"
    ),
    ReleaseFlag("esm", default=False, owner="lane C", label="feature.esm"),
)

BY_CODE: dict[str, ReleaseFlag] = {flag.code: flag for flag in FLAGS}
