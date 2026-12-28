"""migrations/helpers.py's statements for named runtime roles (ADR-054, D-190), with no database.

Lane C blocks this part: each generated statement must pin `search_path`, close EXECUTE to PUBLIC
and grant only to the role named, from the closed list of runtime roles (never the migrator).
"""

import pytest

from app.shared.db.rls import (
    ADDRESSES_ROLE,
    APP_ROLE,
    PLATFORM_AUDIT_WRITER_ROLE,
    RUNTIME_ROLES,
    definer_function_statements,
    definer_only_table_statements,
    function_grant_statements,
    internal_function_statements,
    platform_downgrade_refusal_statements,
    replace_function_body_statements,
    role_table_statements,
)


def test_a_definer_for_a_named_role_pins_search_path_closes_public_and_grants_only_it() -> None:
    create, revoke, grant = definer_function_statements(
        "x_append", "p_code text, p_details jsonb", "bigint", " SELECT 1 ",
        language="plpgsql", volatility="VOLATILE", grantee=PLATFORM_AUDIT_WRITER_ROLE,
    )  # fmt: skip
    assert "SECURITY DEFINER SET search_path = pg_catalog, public AS $$" in create
    assert revoke == "REVOKE ALL ON FUNCTION x_append(text, jsonb) FROM PUBLIC"
    assert (
        grant == f"GRANT EXECUTE ON FUNCTION x_append(text, jsonb) TO {PLATFORM_AUDIT_WRITER_ROLE}"
    )
    assert APP_ROLE not in grant


def test_the_app_stays_the_default_grantee() -> None:
    *_, grant = definer_function_statements("x_read", "", "integer", " SELECT 1 ")
    assert grant == f"GRANT EXECUTE ON FUNCTION x_read() TO {APP_ROLE}"


@pytest.mark.parametrize("role", ["supportx_migrator", "PUBLIC", "postgres", "supportx_app; DROP"])
def test_only_runtime_roles_may_be_granted(role: str) -> None:
    with pytest.raises(ValueError, match="only"):
        definer_function_statements("x", "", "integer", " SELECT 1 ", grantee=role)
    with pytest.raises(ValueError, match="only"):
        function_grant_statements("x()", role)


def test_one_more_grant_names_one_role_only() -> None:
    assert function_grant_statements("x_append(text, jsonb)", ADDRESSES_ROLE) == [
        f"GRANT EXECUTE ON FUNCTION x_append(text, jsonb) TO {ADDRESSES_ROLE}"
    ]


def test_a_role_table_is_forced_scoped_to_its_role_and_closed_to_everyone_else() -> None:
    statements = role_table_statements("x_runs", ADDRESSES_ROLE, ("SELECT", "INSERT"))
    assert "ALTER TABLE x_runs FORCE ROW LEVEL SECURITY" in statements
    assert f"CREATE POLICY x_runs_{ADDRESSES_ROLE} ON x_runs TO {ADDRESSES_ROLE}" in " ".join(
        statements
    )
    assert "REVOKE ALL ON x_runs FROM PUBLIC" in statements
    assert f"REVOKE ALL ON x_runs FROM {APP_ROLE}" in statements
    assert statements[-1] == f"GRANT INSERT, SELECT ON x_runs TO {ADDRESSES_ROLE}"
    with pytest.raises(ValueError, match="only"):
        role_table_statements("x_runs", APP_ROLE, ("SELECT",))
    with pytest.raises(ValueError, match="only"):
        role_table_statements("x_runs", ADDRESSES_ROLE, ("UPDATE",))


def test_a_definer_only_table_has_rls_no_policy_and_no_grant() -> None:
    statements = definer_only_table_statements("x_chain")
    assert statements[0] == "ALTER TABLE x_chain ENABLE ROW LEVEL SECURITY"
    assert not any("FORCE" in s or "POLICY" in s or s.startswith("GRANT") for s in statements)
    assert "REVOKE ALL ON x_chain FROM PUBLIC" in statements


def test_every_runtime_role_is_revoked_but_the_tables_own() -> None:
    """The coordinator: no runtime role keeps a grant on a restricted table, the grantee aside."""
    assert set(RUNTIME_ROLES) >= {APP_ROLE, ADDRESSES_ROLE, PLATFORM_AUDIT_WRITER_ROLE}
    assert {"supportx_report", "supportx_relay"} <= set(RUNTIME_ROLES)
    only = definer_only_table_statements("x_chain")
    for role in ("PUBLIC", *RUNTIME_ROLES):
        assert f"REVOKE ALL ON x_chain FROM {role}" in only, role
    owned = role_table_statements("x_runs", ADDRESSES_ROLE, ("SELECT",))
    for role in ("PUBLIC", *RUNTIME_ROLES):
        revoked = f"REVOKE ALL ON x_runs FROM {role}" in owned
        assert revoked is (role != ADDRESSES_ROLE), role


def test_an_internal_function_is_closed_to_public_and_granted_to_no_one() -> None:
    statements = internal_function_statements("x_write", "p_a text", "bigint", " SELECT 1 ")
    create, revoke = statements
    assert "SECURITY DEFINER SET search_path = pg_catalog, public AS $$" in create
    assert revoke == "REVOKE ALL ON FUNCTION x_write(text) FROM PUBLIC"
    assert not any("GRANT" in s for s in statements)


def test_a_replaced_body_keeps_the_signature_and_touches_no_grant() -> None:
    (statement,) = replace_function_body_statements(
        "x_append", "p_a text, p_b jsonb", "bigint", " SELECT 1 "
    )
    assert statement.startswith(
        "CREATE OR REPLACE FUNCTION x_append(p_a text, p_b jsonb) RETURNS bigint"
    )
    assert "SECURITY DEFINER SET search_path = pg_catalog, public AS $$" in statement


def test_a_platform_table_gets_one_app_policy_per_right_and_never_delete() -> None:
    """D-250 (0291): installation-wide rows, for the app alone, SELECT/INSERT/UPDATE at most."""
    from app.shared.db.rls import APP_ROLE, platform_rls_statements  # noqa: PLC0415 - one test

    found = platform_rls_statements("installation_trusted_certificates", ("SELECT", "UPDATE"))
    assert found[:2] == [
        "ALTER TABLE installation_trusted_certificates ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE installation_trusted_certificates FORCE ROW LEVEL SECURITY",
    ]
    policies = [s for s in found if s.startswith("CREATE POLICY")]
    assert len(policies) == 2
    assert all(f"TO {APP_ROLE}" in p for p in policies)
    assert not any("FOR INSERT" in p for p in policies)
    assert found[-1] == f"GRANT SELECT, UPDATE ON installation_trusted_certificates TO {APP_ROLE}"
    for refused in (("DELETE",), ("SELECT", "DELETE"), ()):
        with pytest.raises(ValueError, match="never DELETE"):
            platform_rls_statements("installation_trusted_certificates", refused)


def test_a_platform_downgrade_refusal_lifts_force_then_checks() -> None:
    """D-250 (rule 5h): the migrator must see the rows it would drop, so FORCE goes first."""
    lifted, check = platform_downgrade_refusal_statements(
        "installation_trusted_certificates", "deleted_at IS NULL", "trusted CA certificates exist"
    )
    assert lifted == "ALTER TABLE installation_trusted_certificates NO FORCE ROW LEVEL SECURITY"
    assert "WHERE deleted_at IS NULL" in check
    assert "RAISE EXCEPTION 'downgrade refused: trusted CA certificates exist'" in check
    with pytest.raises(ValueError, match="unsafe SQL identifier"):
        platform_downgrade_refusal_statements("x; drop", "true", "no")
    with pytest.raises(ValueError, match="fixed text only"):
        platform_downgrade_refusal_statements("t", "true", "it's")
