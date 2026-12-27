"""Label codes and the label PDF (REQ-AST-039; D-141): segno and python-barcode, as SVG.

Behind two small interfaces, so either library can be swapped without touching the service:
- `CodeRenderer` draws a QR code or a Code 128 barcode as inline SVG, offline (no network, no
  files). The default is segno (BSD) for QR and python-barcode (MIT) for Code 128.
- `render_labels` builds the labels' HTML (every text escaped, the codes inline) and renders it
  with the shared PDF renderer (app/shared/pdf: bundled fonts only, every other URL refused,
  worker image only), within the label caps: pages, labels per job and output bytes.

Arabic and Urdu names are laid out right to left (the page's direction follows the language)
and each name is isolated, so a Latin tag keeps its order beside Arabic text.
"""

from collections.abc import Callable, Sequence
from html import escape
from typing import Any

from app.modules.assets.domain.labels import (
    BYTES_MAX,
    LAYOUTS,
    PAGES_MAX,
    Label,
    LabelLayout,
    Symbology,
)
from app.shared import pdf
from app.shared.codes import (
    CodeRenderer,
    DefaultCodes,
)
from app.shared.labels import RTL_LANGUAGES

# The renderer is shared (app/shared/codes.py); re-exported here for the label code and tests.
__all__ = ["CodeRenderer", "DefaultCodes", "labels_html", "render_labels"]


def _css(layout: LabelLayout) -> str:
    size = LAYOUTS[layout]
    return f"""
{pdf.font_faces()}
@page {{ size: {size.width_mm}mm {size.height_mm}mm; margin: 1.5mm; }}
html, body {{ margin: 0; padding: 0; }}
body {{ font-family: "{pdf.SANS}", "{pdf.NASKH}"; font-size: 7pt; color: #000; }}
.label {{ display: flex; align-items: center; gap: 2mm; height: {size.height_mm - 3}mm;
  page-break-after: always; overflow: hidden; }}
.label:last-child {{ page-break-after: auto; }}
.qr {{ flex: 0 0 auto; width: {size.code_mm}mm; height: {size.code_mm}mm; }}
.qr svg {{ width: 100%; height: 100%; }}
.bar {{ flex: 0 0 auto; width: {size.width_mm * 0.55:.1f}mm; height: {size.code_mm}mm; }}
.bar svg {{ width: 100%; height: 100%; }}
.text {{ flex: 1 1 auto; min-width: 0; }}
.title {{ font-weight: bold; font-size: 8pt; margin: 0 0 1mm; overflow-wrap: anywhere; }}
.caption {{ font-size: 8pt; margin: 0; overflow-wrap: anywhere; }}
"""


def labels_html(
    labels: Sequence[Label],
    *,
    layout: LabelLayout,
    symbology: Symbology,
    language: str,
    codes: CodeRenderer,
) -> str:
    """The labels' HTML: one page each, every text escaped, codes as inline SVG."""
    size = LAYOUTS[layout]
    direction = "rtl" if language in RTL_LANGUAGES else "ltr"
    pages: list[str] = []
    for label in labels:
        if symbology is Symbology.QR:
            code = f'<div class="qr">{codes.qr(label.content)}</div>'
        else:
            bar = codes.code128(
                label.content, width_mm=size.width_mm * 0.55, height_mm=size.code_mm
            )
            code = f'<div class="bar">{bar}</div>'
        title = ""
        if size.shows_name and label.title:
            title = f'<p class="title" dir="auto"><bdi>{escape(label.title)}</bdi></p>'
        caption = f'<p class="caption" dir="ltr"><bdi>{escape(label.caption)}</bdi></p>'
        pages.append(
            f'<section class="label">{code}<div class="text">{title}{caption}</div></section>'
        )
    return (
        f'<!doctype html><html lang="{escape(language)}" dir="{direction}"><head>'
        f'<meta charset="utf-8"><title>labels</title><style>{_css(layout)}</style></head>'
        f"<body>{''.join(pages)}</body></html>"
    )


# The shared renderer by default; tests may pass another (the PDF needs the worker image).
Render = Callable[..., bytes]


def render_labels(  # noqa: PLR0913 - the labels and how they are printed, explicit
    labels: Sequence[Label],
    *,
    layout: LabelLayout,
    symbology: Symbology,
    language: str,
    codes: CodeRenderer | None = None,
    fetcher: Any = None,  # noqa: ANN401 - a WeasyPrint URL fetcher (app/shared/pdf)
) -> bytes:
    """The labels' PDF within the label caps (pdf.PdfTooLarge beyond them)."""
    html = labels_html(
        labels,
        layout=layout,
        symbology=symbology,
        language=language,
        codes=codes or DefaultCodes(),
    )
    return pdf.render(html, fetcher, max_pages=PAGES_MAX, max_bytes=BYTES_MAX)
