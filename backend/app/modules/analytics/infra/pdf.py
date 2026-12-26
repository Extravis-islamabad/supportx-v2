"""PDF exports of reports (REQ-RPT-058, REQ-DSH-046; D-100 D8): the renderer's probe.

The report page itself is `infra.template` (VMQA-55, one layout for every PDF); rendering, the
bundled fonts and the fetcher that refuses every URL but those fonts (and inlined PNG/JPEG
images) are the shared renderer's (app/shared/pdf). Only the worker image renders: `available()`
is the shared probe.
"""

from app.shared.pdf import FONTS, RefusedURL, available, bundled_font, report_fetcher

__all__ = ["FONTS", "RefusedURL", "available", "bundled_font", "report_fetcher"]
