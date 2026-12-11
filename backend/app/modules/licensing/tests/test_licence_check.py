"""The licence check (WP-013 S2b-3): lane C's conditions on the design (12-11), with fakes.

The database definers are DB-tested (tests/db/test_licence_state.py); here the check's order and
rules: one runner, anti-rollback against the seal before anything is honoured, transitions from
the STORED decision, and the seal written only after the commit (the check never writes it).
"""

import dataclasses
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.modules.licensing.domain.licence_order import LicenceStamp
from app.modules.licensing.infra import installation, licence_state
from app.modules.licensing.infra.cluster import ClusterRead
from app.modules.licensing.infra.installation import InstallationRecord
from app.modules.licensing.infra.keystore import KeyRead, Seal, SealRead
from app.modules.licensing.service import licence_check

NOW = datetime(2027, 2, 1, 9, 0, tzinfo=UTC)
ID = uuid.UUID("0b9c4f1e-7d2a-4c11-9e21-5a6b7c8d9e21")
UID = "6f0c1d2e-3a4b-4c5d-8e9f-0a1b2c3d4e5f"
SECRET = Ed25519PrivateKey.generate().private_bytes_raw()  # a fresh key per run: none committed
PUBLIC = (
    Ed25519PrivateKey.from_private_bytes(SECRET)
    .public_key()
    .public_bytes(Encoding.Raw, PublicFormat.Raw)
)
HASH = "h:" + "ab" * 32


def _doc(licence_id: str, issued: str, supersedes: str | None = None) -> bytes:
    body = {"licence_id": licence_id, "issued_at": issued}
    if supersedes:
        body["supersedes"] = supersedes
    return json.dumps(body, sort_keys=True).encode()


NEW_DOC = _doc("LIC-2027-00418", "2027-01-05")
OLD_DOC = _doc("LIC-POC-2026-001", "2026-12-10")


class FakeLicenceError(ValueError):
    pass


@dataclass
class Status:
    state: str = "active"
    reasons: list[str] = field(default_factory=list)
    grace_ends: int | None = None


@dataclass
class Licence:
    payload: str
    status: Status = field(default_factory=Status)
    key_id: str = "prod-2026"

    def evaluate(self, **_: Any) -> Status:  # noqa: ANN401 - the core's keyword arguments
        return self.status


@dataclass
class FakeCore:
    status: Status = field(default_factory=Status)
    LicenceError: type[Exception] = FakeLicenceError
    profile: str = "release"
    keys_seen: list[bytes | None] = field(default_factory=list)

    def build_profile(self) -> str:
        return self.profile

    def verify(self, raw: bytes, *, dev_public_key: bytes | None = None) -> Licence:
        self.keys_seen.append(dev_public_key)
        return Licence(raw.decode(), self.status)

    def cluster_fingerprint(self, salt: str, cluster_uid: str | None) -> dict[str, str | None]:
        del salt
        return {"cluster_uid": HASH if cluster_uid else None}

    def check_clock(self, *_: Any, **__: Any) -> tuple[str, int | None]:  # noqa: ANN401 - stub
        return ("ok", None)

    def seal_last_seen(self, secret: bytes, unix: int) -> str:
        del secret
        return f"lastseen.v1.{unix}.c2ln"


@dataclass
class FakeStore:
    seal: Seal | None = None
    seal_error: str | None = None
    key: bytes | None = SECRET
    written: list[Seal] = field(default_factory=list)
    write_error: str | None = None
    log: list[str] | None = None  # shared with the run_once test: the order of steps

    async def write_seal(self, seal: Seal) -> Any:  # noqa: ANN401 - a ReadError code or None
        self.written.append(seal)
        if self.log is not None:
            self.log.append("seal")
        return self.write_error

    async def read_key(self) -> KeyRead:
        return KeyRead(self.key, None) if self.key else KeyRead(None, "missing")

    async def read_seal(self) -> SealRead:
        if self.seal_error:
            return SealRead(None, self.seal_error)  # type: ignore[arg-type]  # a ReadError code
        return SealRead(self.seal or Seal(None, None), None)


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """The installation, the licence state and the audit chain, in memory."""
    state: dict[str, Any] = {
        "record": InstallationRecord(ID, PUBLIC, None, None, HASH),
        "stored": licence_state.LicenceState(document=NEW_DOC),
        "audit": [],
        "locked": True,
    }

    async def read_record(_s: object) -> InstallationRecord | None:
        found: InstallationRecord | None = state["record"]
        return found

    async def write_record(_s: object, value: InstallationRecord) -> None:
        state["record"] = value

    async def read_state(_s: object) -> licence_state.LicenceState | None:
        found: licence_state.LicenceState = state["stored"]
        return found

    async def put_decision(_s: object, value: str, reasons: Any) -> None:  # noqa: ANN401 - codes
        from dataclasses import replace  # noqa: PLC0415 - the fixture's own helper

        state["stored"] = replace(state["stored"], last_state=value, last_reasons=tuple(reasons))

    async def append(_s: object, code: str, details: Any) -> int:  # noqa: ANN401 - jsonb
        state["audit"].append((code, dict(details)))
        return len(state["audit"])

    async def locked(_s: object) -> bool:
        return bool(state["locked"])

    monkeypatch.setattr(installation, "read", read_record)
    monkeypatch.setattr(installation, "record", write_record)
    monkeypatch.setattr(licence_state, "read", read_state)
    monkeypatch.setattr(licence_state, "put_decision", put_decision)
    monkeypatch.setattr(licence_check, "append_licensing", append)
    monkeypatch.setattr(licence_check, "_locked", locked)
    return state


def _ports(store: FakeStore | None = None, core: FakeCore | None = None) -> licence_check.Ports:
    async def cluster() -> ClusterRead:
        return ClusterRead(UID, None)

    return licence_check.Ports(
        store=store or FakeStore(),
        read_cluster=cluster,
        core=core or FakeCore(),
        file_document=lambda: None,
    )


async def _check(ports: licence_check.Ports) -> licence_check.Outcome | None:
    return await licence_check.check(None, ports, now=NOW)  # type: ignore[arg-type]  # faked


async def test_another_runner_holding_the_lock_means_nothing_is_done(db: dict[str, Any]) -> None:
    """Condition 3: one runner; the second skips, writing nothing."""
    db["locked"] = False
    assert await _check(_ports()) is None
    assert db["audit"] == []
    assert db["stored"].last_state is None


async def test_an_active_licence_returns_the_seal_to_write_after_the_commit(
    db: dict[str, Any],
) -> None:
    """Condition 1: the check returns the seal; it never writes it (the caller does, after)."""
    store = FakeStore()
    outcome = await _check(_ports(store))
    assert outcome is not None
    assert store.written == []  # the check itself never writes the seal
    assert (outcome.decision.state.value, outcome.decision.reasons) == ("active", ())
    stamp = LicenceStamp.parse(outcome.seal.stamp or "")
    assert stamp is not None
    assert (stamp.licence_id, stamp.sha256) == (
        "LIC-2027-00418",
        hashlib.sha256(NEW_DOC).hexdigest(),
    )
    assert outcome.seal.last_seen == f"lastseen.v1.{int(NOW.timestamp())}.c2ln"
    assert db["stored"].last_state == "active"  # the decision went to the database


async def test_an_older_document_in_the_database_is_rolled_back_whoever_wrote_it(
    db: dict[str, Any],
) -> None:
    """Condition 2: the seal's stamp is newer: the document is never honoured; read-only."""
    newer = LicenceStamp.parse(f"2027-01-05|LIC-2027-00418|{hashlib.sha256(NEW_DOC).hexdigest()}")
    assert newer is not None
    db["stored"] = licence_state.LicenceState(document=OLD_DOC)  # put straight via the definer
    outcome = await _check(_ports(FakeStore(seal=Seal(None, None, newer.text()))))
    assert outcome is not None
    assert outcome.decision.state.value == "read_only"
    assert "licence_rolled_back" in outcome.decision.reasons
    assert outcome.seal.stamp is None  # the seal keeps the newer stamp: never moved back


@pytest.mark.usefixtures("db")
async def test_a_seal_left_behind_by_a_crash_recovers_on_the_next_check() -> None:
    """Condition 1: the seal write failed after the commit; the seal is OLDER, never read-only."""
    first = await _check(_ports())
    assert first is not None
    # The seal Secret never got `first.seal`: it still holds an older stamp, or none at all.
    older = LicenceStamp.parse(f"2026-12-10|LIC-POC-2026-001|{hashlib.sha256(OLD_DOC).hexdigest()}")
    assert older is not None
    for seal in (Seal(None, None), Seal(None, None, older.text())):
        again = await _check(_ports(FakeStore(seal=seal)))
        assert again is not None
        assert again.decision.state.value == "active"  # never a false rollback
        assert again.seal.stamp == first.seal.stamp  # the next write puts it right


async def test_a_restart_never_announces_a_still_true_reason_again(db: dict[str, Any]) -> None:
    """Lane C's note 1 on #882: `previous` is the STORED decision."""
    stranger = Ed25519PrivateKey.generate().private_bytes_raw()  # not the recorded key
    first = await _check(_ports(FakeStore(key=stranger)))
    assert first is not None
    assert first.decision.reasons == ("key_mismatch",)
    assert [t.code for t in first.transitions] == ["licensing.key_mismatch"]
    assert first.announce
    # A new worker process: nothing in memory, only what the database holds.
    second = await _check(_ports(FakeStore(key=stranger)))
    assert second is not None
    assert second.transitions == []
    assert not second.announce
    assert [code for code, _ in db["audit"]] == ["licensing.key_mismatch"]  # one entry, ever


@pytest.mark.usefixtures("db")
async def test_a_refused_licence_is_read_only_never_a_lock_out() -> None:
    class Refusing(FakeCore):
        def verify(self, raw: bytes, *, dev_public_key: bytes | None = None) -> Licence:
            del raw, dev_public_key
            code = "signature_invalid"  # the core's stable refusal code
            raise FakeLicenceError(code)

    outcome = await _check(_ports(core=Refusing()))
    assert outcome is not None
    assert (outcome.decision.state.value, outcome.decision.reasons) == (
        "read_only",
        ("signature_invalid",),
    )
    assert outcome.decision.writable is False  # D-212: read-only, the install still runs


async def test_the_announcement_id_is_derived_from_the_decision() -> None:
    tenant = uuid.uuid4()
    first = licence_check.decided_event_id(NOW, tenant)
    assert first == licence_check.decided_event_id(NOW, tenant)  # a re-send is the same event
    assert first != licence_check.decided_event_id(NOW, uuid.uuid4())


class FakeDatabase:
    """platform_session as a context manager, noting its commit in the shared step log."""

    def __init__(self, log: list[str]) -> None:
        self.log = log

    def platform_session(self) -> Any:  # noqa: ANN401 - an async context manager
        log = self.log

        class Session:
            async def __aenter__(self) -> None:
                return None

            async def __aexit__(self, *exc: object) -> None:
                log.append("commit")

        return Session()


@pytest.mark.parametrize("write_error", [None, "timeout"])
async def test_run_once_commits_then_writes_the_seal_then_tells_the_tenants(
    db: dict[str, Any], monkeypatch: pytest.MonkeyPatch, write_error: str | None
) -> None:
    """Condition 1: the database first, then the seal; a failed seal write still tells tenants."""
    steps: list[str] = []
    stranger = Ed25519PrivateKey.generate().private_bytes_raw()  # a change worth announcing

    async def announce(_database: object, decided_at: datetime) -> int:
        assert decided_at == NOW
        steps.append("announce")
        return 2

    monkeypatch.setattr(licence_check, "announce", announce)
    store = FakeStore(key=stranger, log=steps, write_error=write_error)
    outcome = await licence_check.run_once(FakeDatabase(steps), _ports(store), now=NOW)  # type: ignore[arg-type]  # faked
    assert outcome is not None
    assert steps == ["commit", "seal", "announce"]
    assert db["stored"].last_state == "read_only"


async def test_run_once_does_nothing_more_when_another_runner_holds_the_lock(
    db: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    db["locked"] = False
    steps: list[str] = []

    async def announce(*_: object) -> int:
        steps.append("announce")
        return 0

    monkeypatch.setattr(licence_check, "announce", announce)
    store = FakeStore(log=steps)
    assert await licence_check.run_once(FakeDatabase(steps), _ports(store), now=NOW) is None  # type: ignore[arg-type]  # faked
    assert steps == ["commit"]  # no seal, no announcement


# --- import (§13.2; anti-rollback against the seal AND the database) ---------------------------


@pytest.fixture
def imports(db: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    db["stored"] = licence_state.LicenceState()  # nothing imported yet
    # Checked once since activation (the worker's first check sealed last-seen).
    db["record"] = dataclasses.replace(db["record"], last_seen="lastseen.v1.1.c2ln")
    db["put"] = []
    db["runs"] = 0

    async def put_document(_s: object, raw: bytes, stamp: str, **_: object) -> None:
        db["put"].append((raw, stamp))

    async def run_once(*_: object, **__: object) -> None:
        db["runs"] += 1

    monkeypatch.setattr(licence_state, "put_document", put_document)
    monkeypatch.setattr(licence_check, "run_once", run_once)
    return db


def _stamp(doc: bytes, issued: str, licence_id: str) -> str:
    return f"{issued}|{licence_id}|{hashlib.sha256(doc).hexdigest()}"


async def _import(doc: bytes, store: FakeStore | None = None) -> dict[str, str]:
    return await licence_check.import_licence(
        FakeDatabase([]),  # type: ignore[arg-type]  # the session surface, faked
        _ports(store),
        doc,
        now=NOW,
    )


async def test_a_first_licence_is_stored_audited_and_checked(imports: dict[str, Any]) -> None:
    answer = await _import(NEW_DOC)
    assert answer == {"outcome": "imported", "licence_id": "LIC-2027-00418", "state": "skipped"}
    assert imports["put"] == [(NEW_DOC, _stamp(NEW_DOC, "2027-01-05", "LIC-2027-00418"))]
    code, details = imports["audit"][0]
    assert code == "licensing.licence_imported"
    assert details == {
        "installation_id": str(ID),
        "licence_id": "LIC-2027-00418",
        "key_id": "prod-2026",
        "expires": "9999-12-31",  # the test document has no end date
    }
    assert imports["runs"] == 1  # the check writes the seal after its own commit


async def test_an_older_licence_than_the_seals_is_refused(imports: dict[str, Any]) -> None:
    """Even with the database emptied (a restore), the seal's stamp refuses the older one."""
    seal = Seal(None, None, _stamp(NEW_DOC, "2027-01-05", "LIC-2027-00418"))
    with pytest.raises(licence_check.ImportRefusedError, match=r"^licence_older$"):
        await _import(OLD_DOC, FakeStore(seal=seal))
    assert imports["put"] == []
    assert imports["audit"] == []


async def test_a_same_day_licence_needs_its_signed_supersedes(imports: dict[str, Any]) -> None:
    imports["stored"] = licence_state.LicenceState(
        stamp=_stamp(NEW_DOC, "2027-01-05", "LIC-2027-00418")
    )
    same_day = _doc("LIC-2027-00419", "2027-01-05")
    with pytest.raises(licence_check.ImportRefusedError, match=r"^licence_same_date$"):
        await _import(same_day)
    marked = _doc("LIC-2027-00419", "2027-01-05", supersedes="LIC-2027-00418")
    assert (await _import(marked))["outcome"] == "imported"


async def test_the_same_licence_again_changes_nothing(imports: dict[str, Any]) -> None:
    imports["stored"] = licence_state.LicenceState(
        stamp=_stamp(NEW_DOC, "2027-01-05", "LIC-2027-00418")
    )
    assert (await _import(NEW_DOC))["outcome"] == "unchanged"
    assert imports["put"] == []
    assert imports["runs"] == 0


async def test_a_licence_the_core_refuses_is_not_imported(imports: dict[str, Any]) -> None:
    class Refusing(FakeCore):
        def verify(self, raw: bytes, *, dev_public_key: bytes | None = None) -> Licence:
            del raw, dev_public_key
            code = "signature_invalid"
            raise FakeLicenceError(code)

    with pytest.raises(licence_check.ImportRefusedError, match=r"^signature_invalid$"):
        await licence_check.import_licence(
            FakeDatabase([]),  # type: ignore[arg-type]  # faked
            _ports(core=Refusing()),
            NEW_DOC,
            now=NOW,
        )
    assert imports["put"] == []


def test_a_reason_that_is_not_a_code_is_stored_as_licence_refused() -> None:
    """Lane C's #893 condition: the definer would refuse it and roll back every check."""
    assert licence_check.stored_codes(
        ["key_mismatch", "Signature: bad base64!", "x" * 41, "key_mismatch"]
    ) == ["key_mismatch", "licence_refused"]


@pytest.mark.usefixtures("db")
async def test_an_odd_core_message_still_stores_a_decision() -> None:
    class Odd(FakeCore):
        def verify(self, raw: bytes, *, dev_public_key: bytes | None = None) -> Licence:
            del raw, dev_public_key
            message = "Unexpected EOF at byte 17"  # not a code
            raise FakeLicenceError(message)

    outcome = await _check(_ports(core=Odd()))
    assert outcome is not None
    assert outcome.decision.state.value == "read_only"


# --- a dev core (rehearsal 12-11): handed the dev key where allowed, refused elsewhere ------------

DEV_KEY_B64 = "A" * 43 + "="  # 32 zero bytes: a key's shape, not a key anyone holds


def _settings(**values: Any) -> Any:  # noqa: ANN401 - Settings, built without validation
    from app.core.config import Settings  # noqa: PLC0415 - this block only

    return Settings.model_construct(**values)


def test_a_release_core_gets_no_dev_key_whatever_the_settings() -> None:
    from app.modules.licensing.service.licence_check import dev_core_key  # noqa: PLC0415

    settings = _settings(licence_allow_dev_core=True, licence_dev_public_key=DEV_KEY_B64)
    assert dev_core_key(FakeCore(profile="release"), settings) == (None, None)


def test_a_dev_core_is_refused_unless_a_dev_build_allows_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.licensing.service import licence_check  # noqa: PLC0415

    dev = FakeCore(profile="dev")
    allowed = _settings(licence_allow_dev_core=True, licence_dev_public_key=DEV_KEY_B64)
    monkeypatch.setattr(licence_check, "is_dev_build", lambda: False)  # a release image
    assert licence_check.dev_core_key(dev, allowed) == (None, "core_dev_build")
    monkeypatch.setattr(licence_check, "is_dev_build", lambda: True)
    not_allowed = _settings(licence_allow_dev_core=False, licence_dev_public_key=None)
    assert licence_check.dev_core_key(dev, not_allowed) == (None, "core_dev_build")
    assert licence_check.dev_core_key(dev, allowed) == (bytes(32), None)


async def test_the_import_hands_the_core_the_ports_dev_key(imports: dict[str, Any]) -> None:
    """The import (and the check) verify with the allowed dev key; a release run passes None."""
    del imports
    import dataclasses  # noqa: PLC0415 - this test only

    core = FakeCore(profile="dev")
    ports = dataclasses.replace(_ports(core=core), dev_key=bytes(32))
    await licence_check.import_licence(
        FakeDatabase([]),  # type: ignore[arg-type]  # the session surface, faked
        ports,
        NEW_DOC,
        now=NOW,
    )
    assert core.keys_seen == [bytes(32)]


async def test_an_import_before_the_first_check_is_refused_and_stores_nothing(
    imports: dict[str, Any],
) -> None:
    """Rehearsal 12-12: imported before the worker's first check after activation, the licence
    was `clock_missing` (read-only). Refused instead, never a seal seeded (lane C's rule)."""
    imports["record"] = dataclasses.replace(imports["record"], last_seen=None)
    with pytest.raises(licence_check.ImportRefusedError, match="activation_not_checked_yet"):
        await _import(NEW_DOC)
    assert imports["put"] == []
    assert imports["runs"] == 0
