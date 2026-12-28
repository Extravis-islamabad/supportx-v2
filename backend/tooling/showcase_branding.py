"""Northwind Islamic Bank's branding (Haider 12-25): an invented logo and colour, through the API.

The bank's tenant (D-242) shows its own brand in the console, the portal and its PDF reports, so
the 8 Jan demo never shows the product's default. Haider's conditions, held here:

- **Invented, resembling no real bank.** A simple sail-like shape and the tenant's full name in
  text, drawn here with Pillow (D-082); copper #8A3B12, a colour no bank the demo could be read as
  uses. tests/test_showcase_bank.py's real-bank guard reads every text below.
- **Passes contrast:** the colour reads at 7.7:1 against the header's white text (WCAG AA asks
  4.5:1); the server checks it again when saving (`brand_colour_contrast`).
- **A PNG**, 960x240, well inside the brand images' limits and the PDF reports' inline-logo rules
  (PNG or JPEG, at most 2 MiB and 4096x4096): lane B's #1093 note for lane C's report template.
- **Add-only.** A tenant that already has a logo or its own colour keeps them: nothing is saved.
- **Through the API, as the seed's admin**: the logo is uploaded through files, scanned for
  malware like any upload (Branding takes only a clean file), then the settings are saved with
  If-Match.
"""

import asyncio
import io
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from tooling.showcase_lane_a import Api

BRANDING = "/api/v1/organization/branding/settings"
FILES = "/api/v1/files"
COLOUR = "#8A3B12"  # copper; 7.7:1 against white
LOGO_TEXT = "Northwind Islamic Bank"  # the tenant's full name (the coordinator, 12-25)
NAMES = {
    "en": "Northwind Islamic Bank",
    "ar": "بنك نورث ويند الإسلامي",
    "ur": "نارتھ ونڈ اسلامک بینک",
}
LOGO_SIZE = (960, 240)
SCAN_WAIT_SECONDS = 60.0
SCAN_POLL_SECONDS = 2.0


class BrandingError(RuntimeError):
    """The branding step cannot go on (the scanner never answered, or refused the logo)."""


def logo_png() -> bytes:
    """The logo: a copper sail on a rounded tile and the bank's name beside it, transparent."""
    height = LOGO_SIZE[1]
    image = Image.new("RGBA", LOGO_SIZE, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    tile = (16, 16, height - 16, height - 16)
    draw.rounded_rectangle(tile, radius=40, fill=COLOUR)
    # A sail: a tall triangle and a lower one, in white on the tile (wind, not a bank's mark).
    left, top, right, bottom = tile
    mast = left + (right - left) * 0.42
    draw.polygon([(mast, top + 34), (mast, bottom - 54), (right - 30, bottom - 54)], fill="white")
    draw.polygon(
        [(mast - 12, top + 70), (mast - 12, bottom - 54), (left + 32, bottom - 54)], fill="white"
    )
    draw.rectangle((left + 28, bottom - 46, right - 28, bottom - 38), fill="white")
    font = ImageFont.load_default(size=64)
    draw.text((height + 8, height / 2), LOGO_TEXT, fill=COLOUR, font=font, anchor="lm")
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


WaitClean = Callable[[str], Awaitable[None]]


def polling(api: Api) -> WaitClean:
    """Wait for a file's malware scan by reading its state, at most SCAN_WAIT_SECONDS."""

    async def wait(file_id: str) -> None:
        waited = 0.0
        while waited < SCAN_WAIT_SECONDS:
            state = (await api.call("GET", f"{FILES}/{file_id}"))["state"]
            if state in {"clean", "not_scanned"}:
                return
            if state in {"infected", "scan_failed", "deleted"}:
                msg = f"the logo was not accepted by the malware scan ({state})"
                raise BrandingError(msg)
            await asyncio.sleep(SCAN_POLL_SECONDS)
            waited += SCAN_POLL_SECONDS
        msg = f"the malware scan did not answer within {SCAN_WAIT_SECONDS:.0f} s: is it running?"
        raise BrandingError(msg)

    return wait


def _own(settings: dict[str, Any]) -> bool:
    """Whether the tenant already has its own brand (a logo, a colour of its own, any change)."""
    return bool(
        settings.get("customised")
        or settings.get("logo_file_id")
        or settings.get("chosen_primary_colour")
    )


async def ensure_branding(
    api: Api,
    upload: Callable[[bytes, str], Awaitable[str]],
    tenant_id: uuid.UUID,
    wait_clean: WaitClean,
) -> int:
    """The bank's brand, once: 0 when the tenant already has one of its own, else 1.

    `upload(content, name)` stores one file for the tenant's branding and returns its id (the
    seed's raw-body upload); `wait_clean(file_id)` returns once its scan says it may be opened.
    """
    current = await api.call("GET", BRANDING)
    if _own(current):
        return 0
    del tenant_id  # the upload is the tenant's own (owner: branding, id: the tenant)
    logo = await upload(logo_png(), "northwind-logo.png")
    await wait_clean(logo)
    await api.call(
        "PUT",
        BRANDING,
        json={
            "primary_colour": COLOUR,
            "product_name": NAMES,
            "portal_name": NAMES,
            "logo_file_id": logo,
        },
        version=current["version"],
    )
    return 1
