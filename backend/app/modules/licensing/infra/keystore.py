"""The installation's keystore (WP-013 S2b-2; plan r2 §4, lane C's conditions).

Two Kubernetes Secrets, never the database (where a restore or a DBA could reach them):

- **The key Secret** (`<release>-licence-key`): the installation's Ed25519 secret key, written
  once by `activation init` through the installer Job's ServiceAccount (`create` only, by
  `resourceNames`). API and worker pods mount it **read-only**, mode 0400, uid 10001. Nothing at
  run time can write it. `read_installation_key` refuses a file that is not a plain regular file
  readable by its owner alone, or not exactly 32 bytes.
- **The seal Secret** (`<release>-licence-seal`): the keystore's copy of the signed last-seen seal
  (§13.5; the database holds the other) and the platform audit chain's head at the last licence
  entry (the anchor outside the database). Only the licence worker's own ServiceAccount may `get`
  and `patch` it, by `resourceNames`; no `list`, no `watch`. `SealStore` reads it and
  merge-patches its two fields, and nothing else.

Nothing here is ever logged, returned by the API or shown: the key, the seals and the chain
head stay inside the licensing module. Every failure is a stable code, never the content.
"""

import base64
import binascii
import json
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

KEY_LENGTH = 32
SEAL_FIELD = "last_seen"
HEAD_FIELD = "chain_head"
MAX_FIELD_BYTES = 512  # a seal or a chain head is short; anything larger is not ours

KeyError_ = Literal["key_missing", "key_unsafe", "key_malformed"]
SealError = Literal["seal_missing", "forbidden", "timeout", "unreachable", "bad_answer"]


class InstallationKeyError(Exception):
    """The key file can't be used; `code` says why (never its content)."""

    def __init__(self, code: KeyError_) -> None:
        super().__init__(code)
        self.code: KeyError_ = code


def read_installation_key(path: Path) -> bytes:
    """The 32-byte secret key from the mounted key Secret, or `InstallationKeyError`."""
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise InstallationKeyError("key_missing") from exc  # noqa: EM101 - a stable code, not a message
    # The kubelet mounts Secret files through a symlink to a timestamped folder: follow it once,
    # then insist on a regular file that only its owner can read or write.
    if stat.S_ISLNK(info.st_mode):
        try:
            info = path.stat()
        except FileNotFoundError as exc:
            raise InstallationKeyError("key_missing") from exc  # noqa: EM101 - a stable code, not a message
    if not stat.S_ISREG(info.st_mode) or info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise InstallationKeyError("key_unsafe")  # noqa: EM101 - a stable code, not a message
    raw = path.read_bytes()
    if len(raw) != KEY_LENGTH:
        raise InstallationKeyError("key_malformed")  # noqa: EM101 - a stable code, not a message
    return raw


@dataclass(frozen=True)
class Seal:
    """The seal Secret's two fields (either may be absent on a fresh install)."""

    last_seen: str | None
    chain_head: str | None


@dataclass(frozen=True)
class SealRead:
    """The Secret's fields when read; otherwise why not (never both)."""

    seal: Seal | None
    error: SealError | None


class SealStore:
    """Reads and merge-patches the seal Secret through the API server (worker only)."""

    def __init__(self, client: httpx.AsyncClient | None, namespace: str, name: str) -> None:
        self._client = client
        self._path = f"/api/v1/namespaces/{namespace}/secrets/{name}"

    async def read(self) -> SealRead:
        """The seal Secret's fields, or why they couldn't be read (`seal_missing`: no Secret)."""
        if self._client is None:
            return SealRead(None, "unreachable")
        try:
            response = await self._client.get(self._path)
        except httpx.TimeoutException:
            return SealRead(None, "timeout")
        except httpx.HTTPError:
            return SealRead(None, "unreachable")
        return _seal_of(response)

    async def write(self, seal: Seal) -> SealError | None:
        """Merge-patch the two fields (and only them); returns an error code, or None."""
        if self._client is None:
            return "unreachable"
        data = {
            field: _encode(value)
            for field, value in ((SEAL_FIELD, seal.last_seen), (HEAD_FIELD, seal.chain_head))
            if value is not None
        }
        try:
            response = await self._client.patch(
                self._path,
                content=json.dumps({"data": data}),
                headers={"Content-Type": "application/merge-patch+json"},
            )
        except httpx.TimeoutException:
            return "timeout"
        except httpx.HTTPError:
            return "unreachable"
        if response.status_code == 404:  # noqa: PLR2004 - HTTP Not Found
            return "seal_missing"
        if response.status_code in {401, 403}:
            return "forbidden"
        return None if response.status_code == 200 else "unreachable"  # noqa: PLR2004 - HTTP OK


def _encode(value: str) -> str:
    raw = value.encode()
    if len(raw) > MAX_FIELD_BYTES:
        msg = "a seal field is too long"
        raise ValueError(msg)
    return base64.b64encode(raw).decode()


def _decode(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError
    raw = base64.b64decode(value, validate=True)
    if len(raw) > MAX_FIELD_BYTES:
        raise ValueError
    return raw.decode()


def _seal_of(response: httpx.Response) -> SealRead:
    if response.status_code == 404:  # noqa: PLR2004 - HTTP Not Found
        return SealRead(None, "seal_missing")
    if response.status_code in {401, 403}:
        return SealRead(None, "forbidden")
    if response.status_code != 200:  # noqa: PLR2004 - HTTP OK
        return SealRead(None, "unreachable")
    try:
        data = response.json().get("data") or {}
        seal = Seal(
            last_seen=_decode(data.get(SEAL_FIELD)), chain_head=_decode(data.get(HEAD_FIELD))
        )
    except (ValueError, TypeError, AttributeError, binascii.Error, UnicodeDecodeError):
        return SealRead(None, "bad_answer")
    return SealRead(seal, None)


def namespace(account: Path = Path("/var/run/secrets/kubernetes.io/serviceaccount")) -> str:
    """The pod's namespace (the ServiceAccount's), or the `SUPPORTX_NAMESPACE` override."""
    found = os.environ.get("SUPPORTX_NAMESPACE")
    if found:
        return found
    try:
        return (account / "namespace").read_text(encoding="utf-8").strip()
    except OSError:
        return "supportx"
