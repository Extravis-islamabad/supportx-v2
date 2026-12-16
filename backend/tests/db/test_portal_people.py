"""The portal person picker (D-237): names only, in the tenant's scope, decided on the server.

Real PostgreSQL with RLS, in production's text locale (C.UTF-8: Arabic has trigrams). Lane B's
spec (identity_access blocks on exposure): display, first and last name only, never e-mail or
employee number; live, active people only, never service or vendor-support accounts; the scope
from the viewer's own site or department (none under "site": nobody); fewer than two characters
finds nobody; at most 20; no way to widen the scope by the request; the same rule again when a
requester names someone on a request (`user_not_found` for out of scope and unknown alike).
"""

import uuid
from typing import Any

from app.core.tenancy import TenantContext
from app.modules.identity_access import may_name, subject_for
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World
from tests.db.test_search_api import person
from tests.db.test_service_requests_api import an_item
from tests.db.test_users_api import seed_users

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

PEOPLE = "/portal/people"
PORTAL = {"X-SupportX-Client": "portal"}


async def _named(world: World, org: Org, viewer: uuid.UUID, search: str, **extra: str) -> list[str]:
    got = await world.call("GET", PEOPLE, org, viewer, params={"search": search, **extra})
    assert got.status_code == 200, got.text
    body: dict[str, Any] = got.json()
    assert set(body) == {"items"}  # no total, no has_more: nobody is counted
    for row in body["items"]:
        assert set(row) == {"id", "display_name"}  # never an e-mail, phone or title
    return [row["display_name"] for row in body["items"]]


async def _place(
    world: World,
    user: uuid.UUID,
    *,
    site: uuid.UUID | None = None,
    department: uuid.UUID | None = None,
) -> None:
    await world.sql(
        "UPDATE users SET site_id = $2, department_id = $3 WHERE id = $1", user, site, department
    )


async def _department(world: World, org: Org, name: str) -> uuid.UUID:
    made = uuid.uuid4()
    await world.sql(
        "INSERT INTO departments (id, tenant_id, name) VALUES ($1, $2, $3)", made, org.tenant, name
    )
    return made


async def _scope(world: World, org: Org, scope: str) -> None:
    await world.sql(
        "INSERT INTO work_item_portal_settings (tenant_id, people_search_scope) VALUES ($1, $2)"
        " ON CONFLICT (tenant_id) DO UPDATE SET people_search_scope = $2",
        org.tenant,
        scope,
    )


async def _person(world: World, org: Org, name: str, site: uuid.UUID | None) -> uuid.UUID:
    made = await person(world, org, name, f"{uuid.uuid4().hex[:10]}@example.test")
    await _place(world, made, site=site)
    return made


async def test_the_default_scope_is_my_site_and_includes_me(world: World) -> None:
    a, b = world.a, world.b
    me = await _person(world, a, "Zainab Viewer", a.s1)
    await _person(world, a, "Zainab Sameside", a.s1)
    await _person(world, a, "Zainab Otherside", a.s2)
    await _person(world, b, "Zainab Elsewhere", b.s1)  # another tenant: never
    assert await _named(world, a, me, "zainab") == ["Zainab Sameside", "Zainab Viewer"]


async def test_department_and_everyone_scopes(world: World) -> None:
    a = world.a
    finance, legal = await _department(world, a, "Finance"), await _department(world, a, "Legal")
    me = await _person(world, a, "Hamza Viewer", a.s1)
    await _place(world, me, site=a.s1, department=finance)
    colleague = await _person(world, a, "Hamza Colleague", a.s2)
    await _place(world, colleague, site=a.s2, department=finance)
    stranger = await _person(world, a, "Hamza Stranger", a.s1)
    await _place(world, stranger, site=a.s1, department=legal)

    await _scope(world, a, "department")
    assert await _named(world, a, me, "hamza") == ["Hamza Colleague", "Hamza Viewer"]
    await _scope(world, a, "everyone")
    assert await _named(world, a, me, "hamza") == [
        "Hamza Colleague",
        "Hamza Stranger",
        "Hamza Viewer",
    ]


async def test_no_site_under_site_finds_nobody_not_everyone(world: World) -> None:
    a = world.a
    me = await _person(world, a, "Omar Homeless", None)
    await _person(world, a, "Omar Placed", a.s1)
    assert await _named(world, a, me, "omar") == []


async def test_a_request_parameter_never_widens_the_scope(world: World) -> None:
    a = world.a
    me = await _person(world, a, "Yusuf Viewer", a.s1)
    await _person(world, a, "Yusuf Faraway", a.s2)
    for extra in ({"scope": "everyone"}, {"people_search_scope": "everyone"}, {"limit": "500"}):
        assert await _named(world, a, me, "yusuf", **extra) == ["Yusuf Viewer"], extra
    sneaky = await world.call(
        "GET", PEOPLE, a, me, params={"search": "yusuf"}, headers={"X-SupportX-Client": "api"}
    )
    assert [r["display_name"] for r in sneaky.json()["items"]] == ["Yusuf Viewer"]


async def test_only_live_active_people_never_service_or_vendor_support(world: World) -> None:
    a = world.a
    me = await _person(world, a, "Maryam Viewer", a.s1)
    gone = await _person(world, a, "Maryam Deleted", a.s1)
    erased = await _person(world, a, "Maryam Erased", a.s1)
    off = await _person(world, a, "Maryam Disabled", a.s1)
    never = await _person(world, a, "Maryam Neversignedin", a.s1)  # imported: findable
    await world.sql("UPDATE users SET deleted_at = now() WHERE id = $1", gone)
    await world.sql("UPDATE users SET erased_at = now() WHERE id = $1", erased)
    await world.sql("UPDATE users SET status = 'disabled' WHERE id = $1", off)
    await world.sql("UPDATE users SET last_login_at = NULL WHERE id = $1", never)
    (vendor,) = await seed_users(
        world.db,
        a.tenant,
        [{"user_type": "vendor_support", "display_name": "Maryam Vendor"}],
    )
    await _place(world, vendor, site=a.s1)
    service = uuid.uuid4()
    await world.sql(
        "INSERT INTO users (id, tenant_id, display_name, first_name, user_type, can_sign_in,"
        " service_owner_id, site_id, created_at, updated_at)"
        " VALUES ($1, $2, 'Maryam Service', 'Maryam Service', 'service', false, $3, $4,"
        " now(), now())",
        service,
        a.tenant,
        a.admin,
        a.s1,
    )
    assert await _named(world, a, me, "maryam") == ["Maryam Neversignedin", "Maryam Viewer"]


async def test_names_only_never_an_email_or_employee_number(world: World) -> None:
    a = world.a
    me = await _person(world, a, "Bilal Viewer", a.s1)
    target = await _person(world, a, "Khadija Target", a.s1)
    await world.sql(
        "UPDATE users SET email = 'secret.handle@corp.test', employee_id = 'EMP-77123',"
        " first_name = 'Khadija', last_name = 'Qureshi' WHERE id = $1",
        target,
    )
    for typed in ("secret.handle", "corp.test", "EMP-77123", "77123", "@", "%", "_", "\\"):
        assert await _named(world, a, me, typed) == [], typed
    assert await _named(world, a, me, "qureshi") == ["Khadija Target"]  # a last name
    assert await _named(world, a, me, "khadij") == ["Khadija Target"]  # a first name


async def test_arabic_spelling_and_typos_match_in_the_production_locale(world: World) -> None:
    (row,) = await world.sql("SELECT datctype FROM pg_database WHERE datname = current_database()")
    assert row["datctype"] == "C.UTF-8"  # CNPG's C ctype has no Arabic trigrams (lane B)
    a = world.a
    me = await _person(world, a, "Viewer Arabic", a.s1)
    await _person(world, a, "فاطمة الزهراء", a.s1)
    await _person(world, a, "أحمد علي", a.s1)
    await _person(world, a, "Muhammad Rafiq", a.s1)
    assert await _named(world, a, me, "فاطمه") == ["فاطمة الزهراء"]  # taa marbuta typed as haa
    assert await _named(world, a, me, "احمد") == ["أحمد علي"]  # without the hamza
    assert await _named(world, a, me, "Mohammad") == ["Muhammad Rafiq"]  # a spelling typo


async def test_fewer_than_two_letters_finds_nobody_and_twenty_at_most(world: World) -> None:
    a = world.a
    me = await _person(world, a, "Saad Viewer", a.s1)
    for i in range(24):
        await _person(world, a, f"Saad Crowd {i:02d}", a.s1)
    for typed in ("", " ", "s", "\u2068s\u2069"):
        assert await _named(world, a, me, typed) == [], repr(typed)
    found = await _named(world, a, me, "saad")
    assert len(found) == 20
    assert found == sorted(found)  # by name (then id)


async def test_may_name_is_false_for_out_of_scope_and_unknown_alike(world: World) -> None:
    a = world.a
    me = await _person(world, a, "Ali Viewer", a.s1)
    near = await _person(world, a, "Ali Near", a.s1)
    far = await _person(world, a, "Ali Far", a.s2)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant, user_id=me)) as s:
        subject = await subject_for(s, a.tenant, me)
        assert await may_name(s, subject, near, "site")
        assert not await may_name(s, subject, far, "site")
        assert not await may_name(s, subject, uuid.uuid4(), "site")
        assert await may_name(s, subject, far, "everyone")


async def test_a_requester_naming_someone_out_of_scope_is_refused_like_unknown(
    world: World,
) -> None:
    a = world.a
    me = await _person(world, a, "Sana Requester", a.s1)
    near = await _person(world, a, "Sana Near", a.s1)
    far = await _person(world, a, "Sana Far", a.s2)
    item = await an_item(
        world,
        a,
        questions=[{"key": "who", "label": {"en": "For whom"}, "kind": "person", "required": True}],
    )

    async def raise_for(named: uuid.UUID, headers: dict[str, str]) -> Any:  # noqa: ANN401
        return await world.call(
            "POST",
            "/service-requests",
            a,
            me,
            json={
                "subject": "Access for a colleague",
                "requester_id": str(me),
                "catalog_item_id": item["id"],
                "answers": {"who": str(named)},
            },
            headers={"Idempotency-Key": str(uuid.uuid4()), **headers},
        )

    for headers in (PORTAL, {"X-SupportX-Client": "api"}, {}):  # the header changes nothing
        refused = await raise_for(far, headers)
        assert refused.status_code == 422, refused.text
        unknown = await raise_for(uuid.uuid4(), headers)
        assert unknown.status_code == 422, unknown.text
        codes = [{(e["field"], e["code"]) for e in r.json()["errors"]} for r in (refused, unknown)]
        assert codes[0] == codes[1]  # out of scope reads exactly as unknown
        assert any(code == "user_not_found" for _, code in codes[0])
    made = await raise_for(near, PORTAL)
    assert made.status_code == 201, made.text
    # Staff with the directory name anyone live (the console's rule is unchanged).
    staff = await world.call(
        "POST",
        "/service-requests",
        a,
        a.admin,
        json={
            "subject": "Access for a colleague",
            "requester_id": str(me),
            "catalog_item_id": item["id"],
            "answers": {"who": str(far)},
        },
        headers={"Idempotency-Key": str(uuid.uuid4()), "X-SupportX-Client": "console"},
    )
    assert staff.status_code == 201, staff.text


async def test_a_name_holding_an_address_is_never_matched(world: World) -> None:
    """Lane B's #566 rule: a sign-in without a name claim stores the e-mail as the name."""
    a = world.a
    me = await _person(world, a, "Iqbal Viewer", a.s1)
    whole = await _person(world, a, "placeholder", a.s1)
    await world.sql(
        "UPDATE users SET email = 'nadia.k@corp.test', display_name = 'nadia.k@corp.test',"
        " first_name = 'nadia.k@corp.test' WHERE id = $1",
        whole,
    )
    first_only = await _person(world, a, "Rashid Khan", a.s1)
    await world.sql(
        "UPDATE users SET email = 'rkh@corp.test', first_name = 'rkh@corp.test',"
        " last_name = 'Khan' WHERE id = $1",
        first_only,
    )
    for typed in ("nadia", "nadia.k", "corp", "rkh"):
        assert await _named(world, a, me, typed) == [], typed
    assert await _named(world, a, me, "rashid") == ["Rashid Khan"]  # the display name still


async def test_the_scope_is_changed_by_an_admin_only_and_takes_effect(world: World) -> None:
    a = world.a
    me = await _person(world, a, "Tariq Viewer", a.s1)
    await _person(world, a, "Tariq Faraway", a.s2)
    current = await world.call("GET", "/portal/settings", a, a.admin)
    version = {"If-Match": current.headers["ETag"]}
    refused = await world.call(
        "PATCH",
        "/portal/settings",
        a,
        me,
        json={"people_search_scope": "everyone"},
        headers=version,
    )
    assert refused.status_code == 403, refused.text
    unknown = await world.call(
        "PATCH",
        "/portal/settings",
        a,
        a.admin,
        json={"people_search_scope": "galaxy"},
        headers=version,
    )
    assert unknown.status_code == 422, unknown.text
    changed = await world.call(
        "PATCH",
        "/portal/settings",
        a,
        a.admin,
        json={"people_search_scope": "everyone"},
        headers=version,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["people_search_scope"] == "everyone"
    assert await _named(world, a, me, "tariq") == ["Tariq Faraway", "Tariq Viewer"]
