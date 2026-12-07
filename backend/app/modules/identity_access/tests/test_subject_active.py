"""`Subject.active` (the inactive-approver fix, 2026-12-07): kept through the cache, and a subject
cached before it is never read back (the cache key's shape moved on)."""

import uuid
from types import MappingProxyType

from app.modules.identity_access.domain.policy import Subject
from app.modules.identity_access.service.policy import SUBJECT_SHAPE, ValkeySubjectCache


def _subject(*, active: bool) -> Subject:
    return Subject(
        tenant_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role_keys=frozenset(),
        is_tenant_admin=False,
        grants=MappingProxyType({}),
        active=active,
    )


def test_active_survives_the_cache_form() -> None:
    for active in (True, False):
        subject = _subject(active=active)
        assert Subject.from_dict(subject.to_dict()).active is active


def test_a_subject_cached_before_active_existed_is_never_read() -> None:
    # Its key had no shape: the v2 key names it, so an old nobody subject (no `active` key, which
    # would read as active) is a miss and expires on its TTL.
    cache = ValkeySubjectCache(object(), prefix="sx:", ttl_seconds=60)
    tenant, user = uuid.uuid4(), uuid.uuid4()
    key = cache._key(tenant, user, "pw")  # noqa: SLF001 - the key's shape is what is tested
    assert SUBJECT_SHAPE == "v2"
    assert key == f"sx:authz:v2:{tenant}:{user}:pw"
    assert key != f"sx:authz:{tenant}:{user}:pw"
