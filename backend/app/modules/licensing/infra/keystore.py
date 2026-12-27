"""The installation's keystore (WP-013 S2b-2; plan r2 §4, lane C's review).

Two Kubernetes Secrets, never the database (where a restore or a DBA could reach them), both read
through the API server by name (lane C: a Secret volume under the chart's `fsGroup` comes out
group-readable and root-owned, so an owner-only mounted file can't be had):

- **The key Secret** (`<release>-licence-key`, field `installation.key`): the installation's
  Ed25519 secret key, 32 bytes. Created once by `activation init` through the installer Job's
  ServiceAccount (`create` only, by `resourceNames`). **Only the licence worker's own
  ServiceAccount may `get` it**, by `resourceNames`: API pods never hold the private key (they
  need only the public key, which is in the installation record).
- **The seal Secret** (`<release>-licence-seal`): the keystore's copy of the signed last-seen
  seal (§13.5; the database holds the other), the platform audit chain's head at the last
  licence entry, and the accepted licence's order stamp (S2b-3): the anchors outside the
  database. The same worker ServiceAccount may `get` and
  `patch` it, by `resourceNames`; no `list` or `watch` on either.

`SecretStore` reads the key, reads the seal, and merge-patches the seal's fields, nothing
else. Nothing here is ever logged, returned by the API or shown: every failure is a stable code,
never content. The client is the caller's, opened and closed per check.
"""

import base64
import binascii
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import httpx

from app.modules.licensing.infra.kube import namespace_ok, object_name_ok

KEY_FIELD = "installation.key"
KEY_LENGTH = 32
SEAL_FIELD = "last_seen"
HEAD_FIELD = "chain_head"
STAMP_FIELD = "licence_stamp"  # the accepted licence's order stamp (S2b-3; lane C's anti-rollback)
MAX_FIELD_BYTES = 512  # a seal or a chain head is short; anything larger is not ours

# `field_missing`: the key Secret is there but its key field is absent or empty (deployment.md's
# rebind deletes only the field). `corrupt`: the field holds something that is not a 32-byte
# base64 key: never ours to replace, so never "gone".
ReadError = Literal[
    "missing", "field_missing", "corrupt", "forbidden", "timeout", "unreachable", "bad_answer",
    "bad_name", "exists", "conflict",
]  # fmt: skip


@dataclass(frozen=True)
class KeyRead:
    """The 32-byte key when read; otherwise why not (never both)."""

    key: bytes | None
    error: ReadError | None


@dataclass(frozen=True)
class Seal:
    """The seal Secret's fields (any may be absent on a fresh install).

    `stamp` (S2b-3): the accepted licence's order stamp, outside the database, so a database
    restore to an older licence is found (`licence_rolled_back`, lane C).
    """

    last_seen: str | None
    chain_head: str | None
    stamp: str | None = None


@dataclass(frozen=True)
class SealRead:
    """The seal when read; otherwise why not (never both). `missing`: no seal Secret."""

    seal: Seal | None
    error: ReadError | None


class SecretStore:
    """The key and seal Secrets of one release, read (and the seal patched) by name."""

    def __init__(
        self, client: httpx.AsyncClient | None, namespace: str, key_name: str, seal_name: str
    ) -> None:
        self._client = client
        valid = namespace_ok(namespace) and object_name_ok(key_name) and object_name_ok(seal_name)
        self._key = f"/api/v1/namespaces/{namespace}/secrets/{key_name}" if valid else None
        self._seal = f"/api/v1/namespaces/{namespace}/secrets/{seal_name}" if valid else None

    async def read_key(self) -> KeyRead:
        """The installation's secret key."""
        data, error = await self._get(self._key)
        if data is None:
            return KeyRead(None, error)
        encoded = data.get(KEY_FIELD)
        if encoded is None or encoded == "":
            return KeyRead(None, "field_missing")
        try:
            key = base64.b64decode(encoded, validate=True) if isinstance(encoded, str) else b""
        except (binascii.Error, ValueError):
            return KeyRead(None, "corrupt")
        return KeyRead(key, None) if len(key) == KEY_LENGTH else KeyRead(None, "corrupt")

    async def read_seal(self) -> SealRead:
        """The seal Secret's fields."""
        data, error = await self._get(self._seal)
        if data is None:
            return SealRead(None, error)
        try:
            seal = Seal(
                _decode(data.get(SEAL_FIELD)),
                _decode(data.get(HEAD_FIELD)),
                _decode(data.get(STAMP_FIELD)),
            )
        except (binascii.Error, TypeError, ValueError, UnicodeDecodeError):
            return SealRead(None, "bad_answer")
        return SealRead(seal, None)

    async def write_seal(self, seal: Seal) -> ReadError | None:
        """Merge-patch the seal's fields (None leaves one as it is); an error code, or None."""
        if self._seal is None:
            return "bad_name"
        data: dict[str, str] = {}
        for field, value in (
            (SEAL_FIELD, seal.last_seen),
            (HEAD_FIELD, seal.chain_head),
            (STAMP_FIELD, seal.stamp),
        ):
            if value is None:
                continue
            raw = value.encode()
            if len(raw) > MAX_FIELD_BYTES:
                return "bad_answer"  # never ours: refused rather than written
            data[field] = base64.b64encode(raw).decode()
        return await self._patch(self._seal, {"data": data})

    async def write_key_if_absent(self, key: bytes) -> ReadError | None:
        """Write the key into the chart's empty key Secret, atomically and only once.

        GET, refuse if `installation.key` is already there (`exists`), then PATCH carrying the
        GET's `metadata.resourceVersion`: a concurrent writer gets 409 (`conflict`), so there is
        never a second key (lane C's condition 1). The installer Job's ServiceAccount holds
        `get` and `patch` on this one name during the install only (Helm hook resources).
        """
        if len(key) != KEY_LENGTH:
            return "bad_answer"
        version, error = await self._empty_key_version()
        if version is None:
            return error
        patch = {
            "metadata": {"resourceVersion": version},
            "data": {KEY_FIELD: base64.b64encode(key).decode()},
        }
        return await self._patch(self._key, patch)

    async def _empty_key_version(self) -> tuple[str | None, ReadError | None]:
        """The key Secret's resourceVersion while it holds no key; else why not."""
        response, error = await self._fetch(self._key)
        if response is None:
            return None, error
        error = _status_error(response.status_code)
        if error is not None:
            return None, error
        try:
            body = response.json()
            version = str(body["metadata"]["resourceVersion"])
            existing = (body.get("data") or {}).get(KEY_FIELD)
        except (ValueError, KeyError, TypeError, AttributeError):
            return None, "bad_answer"
        return (None, "exists") if existing else (version, None)

    async def _patch(self, path: str | None, body: Mapping[str, object]) -> ReadError | None:
        if path is None:
            return "bad_name"
        if self._client is None:
            return "unreachable"
        try:
            response = await self._client.patch(
                path,
                content=json.dumps(body),
                headers={"Content-Type": "application/merge-patch+json"},
            )
        except httpx.TimeoutException:
            return "timeout"
        except httpx.HTTPError:
            return "unreachable"
        if response.status_code == 409:  # noqa: PLR2004 - HTTP Conflict
            return "conflict"
        return _status_error(response.status_code)

    async def _get(self, path: str | None) -> tuple[dict[str, object] | None, ReadError | None]:
        response, error = await self._fetch(path)
        if response is None:
            return None, error
        error = _status_error(response.status_code)
        if error is not None:
            return None, error
        try:
            data = response.json().get("data") or {}
        except (ValueError, AttributeError):
            return None, "bad_answer"
        return (data, None) if isinstance(data, dict) else (None, "bad_answer")

    async def _fetch(self, path: str | None) -> tuple[httpx.Response | None, ReadError | None]:
        if path is None:
            return None, "bad_name"
        if self._client is None:
            return None, "unreachable"
        try:
            return await self._client.get(path), None
        except httpx.TimeoutException:
            return None, "timeout"
        except httpx.HTTPError:
            return None, "unreachable"


def _status_error(status: int) -> ReadError | None:
    if status == 200:  # noqa: PLR2004 - HTTP OK
        return None
    if status == 404:  # noqa: PLR2004 - HTTP Not Found
        return "missing"
    if status in {401, 403}:
        return "forbidden"
    return "unreachable"


def _decode(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError
    raw = base64.b64decode(value, validate=True)
    if len(raw) > MAX_FIELD_BYTES:
        raise ValueError
    return raw.decode()
