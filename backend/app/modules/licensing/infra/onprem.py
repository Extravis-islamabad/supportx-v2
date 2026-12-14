"""The on-prem licence verifier: the compiled licence core (WP-013, ADR-057).

The core is the `supportx_licence` wheel, built in the private `supportx-licence-core` repository
and pinned by SHA-256 in `deploy/licence-core.lock`. Its typed contract is the `.pyi` stub that
ships with each release; `LicenceCore` below is the part of it this module uses. The wheel is
imported only here, only when the licence-file provider starts, so nothing else in the app (and
no public CI job) needs it.

Every way the core can fail to vouch for the licence raises `LicenceRejectedError` with a stable
reason; the provider turns that into a read-only installation, never a refusal to start (D-212).
"""

import base64
import binascii
import importlib
import json
from typing import Protocol, cast

from app.modules.licensing.domain.licence import LicenceRejectedError

CORE_MODULE = "supportx_licence"

# Refusals of our own, next to the core's (licence_malformed, licence_unsigned,
# signature_malformed, signature_unknown_key, signature_invalid).
CORE_MISSING = "licence_core_missing"
CORE_DEV_BUILD = "licence_core_dev_build"
CORE_ERROR = "licence_core_error"  # the core failed in an unexpected way (logged by type only)


class VerifiedLicence(Protocol):
    """`supportx_licence.Licence`: the part this module reads."""

    @property
    def key_id(self) -> str: ...  # noqa: D102 - the stub's contract

    @property
    def payload(self) -> str: ...  # noqa: D102 - the stub's contract


class LicenceCore(Protocol):
    """`supportx_licence`: the part this module calls."""

    @property
    def LicenceError(self) -> type[Exception]: ...  # noqa: D102, N802 - the stub's exception class

    def build_profile(self) -> str: ...  # noqa: D102 - the stub's contract

    def verify(  # noqa: D102 - the stub's contract
        self, raw: bytes, *, dev_public_key: bytes | None = None
    ) -> VerifiedLicence: ...


def load_core(name: str = CORE_MODULE) -> LicenceCore | None:
    """The installed licence core, or None when this image has none (public builds, dev)."""
    try:
        return cast("LicenceCore", importlib.import_module(name))
    except ImportError:
        return None


def is_unsigned(raw: bytes) -> bool:
    """Whether the file is a JSON object without a signature (a dev licence)."""
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(data, dict) and data.get("signature") is None


class LicenceCoreVerifier:
    """Verifies a licence file with the licence core; returns the signed fields it vouches for.

    - `allow_unsigned`: dev and test profiles accept an unsigned licence without any core.
    - `allow_dev_core`: a `dev` build of the core (one that accepts the dev-test key) is used
      only when the `licence_allow_dev_core` setting says so, which the settings refuse outside
      the dev and test profiles. Otherwise a dev build is refused: release images carry release
      wheels only.
    - `dev_public_key`: the dev-test public key (base64), passed to a dev build only.
    """

    def __init__(
        self,
        core: LicenceCore | None,
        *,
        allow_unsigned: bool,
        allow_dev_core: bool,
        dev_public_key: str | None = None,
    ) -> None:
        self._core = core
        self._allow_unsigned = allow_unsigned
        self._allow_dev_core = allow_dev_core
        self._dev_key = dev_public_key_bytes(dev_public_key) if allow_dev_core else None

    def verify(self, raw: bytes) -> bytes:
        """The signed fields as canonical JSON (the unsigned file itself in dev and test)."""
        if self._allow_unsigned and is_unsigned(raw):
            return raw
        core = self._core
        if core is None:
            raise LicenceRejectedError(reason=CORE_MISSING, detail="no licence core installed")
        if core.build_profile() != "release" and not self._allow_dev_core:
            raise LicenceRejectedError(reason=CORE_DEV_BUILD, detail="a dev build of the core")
        try:
            verified = core.verify(raw, dev_public_key=self._dev_key)
        except core.LicenceError as exc:
            # args[0] is the core's stable reason code; the detail never holds licence contents.
            raise LicenceRejectedError(reason=str(exc.args[0])) from exc
        return verified.payload.encode()


def dev_public_key_bytes(encoded: str | None) -> bytes | None:
    """The dev-test public key from its setting (base64, 32 bytes), or None when unset."""
    if encoded is None:
        return None
    try:
        key = base64.b64decode(encoded, validate=True)
    except binascii.Error as exc:
        msg = "SUPPORTX_LICENCE_DEV_PUBLIC_KEY is not base64"
        raise ValueError(msg) from exc
    if len(key) != 32:  # noqa: PLR2004 - an Ed25519 public key
        msg = "SUPPORTX_LICENCE_DEV_PUBLIC_KEY is not a 32-byte Ed25519 key"
        raise ValueError(msg)
    return key
