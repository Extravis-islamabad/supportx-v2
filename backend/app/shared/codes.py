"""QR codes and Code 128 barcodes as SVG, offline (D-141: segno and python-barcode).

Shared by asset labels (REQ-AST-039) and the purchase order's receiving sheet (Annexure B item
22): behind a small interface, so either library can be swapped without touching a caller.
`DefaultCodes` draws inline SVG with no XML prolog and no fixed size (the caller's CSS sizes it);
`data_uri` wraps one as an image for a browser, never as markup.
"""

import base64
import re
from typing import Protocol

_PROLOG = re.compile(r"^.*?(?=<svg\b)", re.DOTALL)
_ROOT = re.compile(r"<svg\b[^>]*>")
BAR_MODULE_MM = 0.33  # a Code 128 module at its usual size
BAR_MODULE_MIN_MM = 0.19  # the narrowest a label printer still prints cleanly
QUIET_MODULES = 10


class CodeRenderer(Protocol):
    """Draws codes as inline SVG (no XML prolog, no fixed size: the label's CSS sizes it)."""

    def qr(self, content: str) -> str:  # noqa: D102 - see the class
        ...

    def code128(self, content: str, *, width_mm: float, height_mm: float) -> str:  # noqa: D102
        ...


class DefaultCodes:
    """segno for QR codes, python-barcode for Code 128; both pure Python, offline."""

    def qr(self, content: str) -> str:
        """A QR code (error correction M) with a viewBox only."""
        import segno  # noqa: PLC0415 - loaded with the first label

        code = segno.make(content, error="m", micro=False)
        svg: str = code.svg_inline(scale=1, border=2, omitsize=True)
        return svg

    def code128(self, content: str, *, width_mm: float, height_mm: float) -> str:
        """A Code 128 barcode that fits `width_mm`, without its text (printed beside it)."""
        from barcode import Code128  # noqa: PLC0415 - loaded with the first label
        from barcode.writer import SVGWriter  # noqa: PLC0415

        barcode = Code128(content, writer=SVGWriter())
        modules = len(barcode.build()[0]) + 2 * QUIET_MODULES
        module = max(BAR_MODULE_MIN_MM, min(BAR_MODULE_MM, width_mm / modules))
        raw = barcode.render(
            {
                "module_width": module,
                "module_height": height_mm,
                "quiet_zone": QUIET_MODULES * module,
                "write_text": False,
                "compress": False,
            }
        )
        svg = _PROLOG.sub("", raw.decode("utf-8"), count=1)
        width = modules * module
        height = height_mm + 2  # python-barcode keeps 1 mm above and below the bars
        # The root's fixed mm size goes; a viewBox in mm keeps the bars' proportions in the
        # label's box. Inside, the bars' lengths are in mm too: plain numbers in that viewBox.
        root = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.3f} {height:.3f}">'
        return _ROOT.sub(root, svg, count=1).replace("mm", "")


SVG_NS = 'xmlns="http://www.w3.org/2000/svg"'


def data_uri(svg: str) -> str:
    """An SVG as an image's data: URI (a browser shows it as an <img>, never as markup).

    An image needs the SVG namespace on its root, which inline SVG (segno's QR) leaves out: an
    <img> of it would not decode (item 22's e2e caught it). Added when missing.
    """
    root_end = svg.find(">")
    if svg.startswith("<svg") and SVG_NS not in svg[:root_end]:
        svg = f"<svg {SVG_NS}" + svg[len("<svg") :]
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode()
