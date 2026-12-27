"""Release flags for the UI (ADR-058): which unfinished work is shown yet.

`GET /release-flags` returns the registry's codes only, as `{code: bool}`, to a signed-in person.
Flags describe the build, not a customer: they are the same for every tenant and come from
settings, so a change means a restart and the UI refetches on reconnect, with no channel.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.authorization import require_signed_in
from app.core.errors import ProblemDetail
from app.modules.identity_access import Subject
from app.shared import release_flags
from app.shared.api.ratelimit import rate_limit

router = APIRouter(
    prefix="/release-flags",
    tags=["release-flags"],
    dependencies=[Depends(rate_limit("release_flags"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        429: {"model": ProblemDetail, "description": "Rate limit exceeded."},
    },
)
SignedIn = Annotated[Subject, Depends(require_signed_in())]


@router.get("", summary="Release flags")
async def get_release_flags(_subject: SignedIn) -> dict[str, bool]:
    """Every registered release flag's value. Never licensing: entitlements are /entitlements."""
    return release_flags.values()
