"""The design system's semantic colours on the server (VMQA-55).

Defined once in frontend/packages/ui/src/tokens/semantic.ts; `make generated-backend` writes
tokens.json beside resources.json, never a hand copy. The console and the PDF reports read the
same values, so P1 is the same red on screen and on paper.
"""

import json
from functools import cache
from pathlib import Path
from typing import Any

TOKENS_FILE = Path(__file__).with_name("tokens.json")
# The chart kit's order for values with no colour of their own (svgchart.PALETTE's).
_PALETTE = ("#1677ff", "#13a8a8", "#52c41a", "#faad14", "#f5222d", "#722ed1", "#eb2f96", "#8c8c8c")


@cache
def tokens() -> dict[str, Any]:  # Any: the JSON object the export script writes
    """The tokens; a missing file is a build error (make generated-backend), never a guess."""
    return dict(json.loads(TOKENS_FILE.read_text(encoding="utf-8")))


def priority_token(code: str) -> tuple[str, str] | None:
    """A built-in priority's (colour, pattern), or None for a code the design system lacks."""
    found = tokens()["priority"].get(code)
    return None if found is None else (str(found["colour"]), str(found["pattern"]))


def status_fallback() -> str:
    """A status with no colour of its own."""
    return str(tokens()["status_fallback"])


def inks() -> tuple[str, str, str, str]:
    """The report page's (ink, muted, rule, zebra)."""
    found = tokens()["inks"]
    return str(found["ink"]), str(found["muted"]), str(found["rule"]), str(found["zebra"])


def brand() -> str:
    """The SupportX primary (the brand's palette.json): a report header with no tenant colour.

    A tokens.json written before the brand was added (a stack not yet regenerated) has none:
    the page ink then, as before, never a failed report.
    """
    found = tokens()
    return str(found.get("brand") or found["inks"]["ink"])


def palette(index: int) -> str:
    """The chart kit's colour for the `index`th value that has none of its own."""
    return _PALETTE[index % len(_PALETTE)]
