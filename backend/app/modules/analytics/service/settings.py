"""Per-tenant report settings (parity file 09 Appendix A; D-041: every default is editable).

The row is created on first use with the shipped defaults; weeks start on Sunday when the
tenant's default site speaks Arabic, else on Monday (Appendix A). Platform maximums
(Settings.report_*) still cap what a tenant chooses.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import FieldError, PermissionDenied, ValidationFailed
from app.modules import organization
from app.modules.analytics.events import ReportSettingsChanged
from app.modules.analytics.infra.models import ReportSettings
from app.modules.identity_access import Subject
from app.shared.events import record_event
from app.shared.history import stale_version

if TYPE_CHECKING:
    from app.core.tenancy import TenantContext

MANAGE = "settings.manage"  # every area (WP-042 keeps it)
CONFIGURE = "config.reports"
WEEK_STARTS = ("monday", "sunday", "saturday")  # Saturday: 0235 (REQ-RPT-028 AC2)
EDITABLE = (
    "week_start",
    "interactive_timeout_seconds",
    "export_link_days",
    "max_export_rows",
    "footer_text",
)
FOOTER_MAX = 200  # 0289's varchar(200)
# Bidi embeddings, overrides and isolates (U+202A-202E, U+2066-2069): one could reverse the
# printed line (lane A's #1113 review); the page orders the line by its own direction.
_BIDI_CONTROLS = frozenset(chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))


def _not_printable(char: str) -> bool:
    """C0 and C1 controls, DEL, and the bidi controls: never in a printed footer line."""
    code = ord(char)
    return code < 0x20 or 0x7F <= code <= 0x9F or char in _BIDI_CONTROLS  # noqa: PLR2004


def _footer(value: Any) -> str | FieldError | None:  # noqa: ANN401 - one value of the patch
    """The footer line as kept: plain text on one line, trimmed; empty is the shipped line.

    Control characters (a newline, a tab) end the line it is printed on, so they are refused
    rather than kept; the page also writes the text as a CSS string (template._css_string).
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if any(_not_printable(c) for c in text):
        return FieldError(
            field="body.footer_text",
            code="report_footer_one_line",
            message_key="errors.field.report_footer_one_line",
        )
    if len(text) > FOOTER_MAX:
        return FieldError(
            field="body.footer_text",
            code="report_footer_too_long",
            message_key="errors.field.report_footer_too_long",
            params={"max": FOOTER_MAX},
        )
    return text


@dataclass(frozen=True)
class Limits:
    """What one run may use: the tenant's choice within the platform maximum."""

    week_start: str
    interactive_timeout_seconds: float
    export_link_days: int
    max_export_rows: int


async def tenant_settings(session: AsyncSession) -> ReportSettings:
    """The tenant's settings row, created with the defaults on first use."""
    row: ReportSettings | None = await session.scalar(select(ReportSettings))
    if row is not None:
        return row
    site = await organization.default_site(session)
    context: TenantContext = session.info["supportx.tenant"]
    await session.execute(
        insert(ReportSettings)
        .values(
            tenant_id=context.tenant_id,
            week_start="sunday" if site.default_language == "ar" else "monday",
        )
        .on_conflict_do_nothing()
    )
    found: ReportSettings | None = await session.scalar(select(ReportSettings))
    assert found is not None  # noqa: S101 - just inserted (or inserted by a concurrent request)
    return found


def limits_of(row: ReportSettings, platform: Settings) -> Limits:
    """The tenant's choices, capped by the platform maximums."""
    return Limits(
        week_start=row.week_start,
        interactive_timeout_seconds=min(
            float(row.interactive_timeout_seconds), platform.report_interactive_timeout_seconds
        ),
        export_link_days=row.export_link_days,
        max_export_rows=row.max_export_rows,
    )


def _check(values: Mapping[str, Any]) -> dict[str, Any]:
    ranges = {
        "interactive_timeout_seconds": (5, 60),
        "export_link_days": (1, 30),
        "max_export_rows": (1000, 1_000_000),
    }
    errors: list[FieldError] = []
    out: dict[str, Any] = {}
    for name, value in values.items():
        if name not in EDITABLE:
            continue
        if name == "footer_text":
            kept = _footer(value)
            if isinstance(kept, FieldError):
                errors.append(kept)
            else:
                out[name] = kept
            continue
        if name == "week_start":
            if value not in WEEK_STARTS:
                errors.append(
                    FieldError(
                        field=f"body.{name}",
                        code="invalid_choice",
                        message_key="errors.field.invalid_choice",
                    )
                )
                continue
        else:
            low, high = ranges[name]
            if not isinstance(value, int) or not low <= value <= high:
                errors.append(
                    FieldError(
                        field=f"body.{name}",
                        code="out_of_range",
                        message_key="errors.field.out_of_range",
                        params={"min": low, "max": high},
                    )
                )
                continue
        out[name] = value
    if errors:
        raise ValidationFailed(errors=errors)
    return out


async def update_settings(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],
    *,
    expected_version: int,
) -> ReportSettings:
    """Change the fields given (If-Match on the version read); emits ReportSettingsChanged."""
    if not (subject.holds(CONFIGURE) or subject.holds(MANAGE)):
        raise PermissionDenied(params={"permission": CONFIGURE})
    row = await tenant_settings(session)
    if row.version != expected_version:
        raise await stale_version(session, row, expected_version=expected_version)
    changes = {k: v for k, v in _check(values).items() if getattr(row, k) != v}
    if not changes:
        return row
    for name, value in changes.items():
        setattr(row, name, value)
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_event(
        session,
        ReportSettingsChanged(changed_fields=sorted(changes)),
        aggregate_id=row.tenant_id,
        aggregate_version=row.version,
    )
    return row
