import pytest

from sql_builder import (
    READ_ONLY_ROLE,
    IdentifierError,
    build_clone_script,
    build_statements,
    developer_roles,
)


def script() -> str:
    return build_clone_script(
        "YOUR_DB_NAME_WITH_YOUR_NAME",
        "dev",
        "development",
        READ_ONLY_ROLE,
    )


def test_rejects_unsafe_names():
    with pytest.raises(IdentifierError):
        build_clone_script("DEV; DROP DATABASE SNOWFLAKE", "DEV", "DEVELOPMENT", "RO")
    with pytest.raises(IdentifierError):
        build_clone_script("snowflake", "DEV", "DEVELOPMENT", "RO")
    with pytest.raises(IdentifierError):
        build_clone_script("SNOWFLAKE_SAMPLE_DATA", "DEV", "DEVELOPMENT", "RO")
    with pytest.raises(IdentifierError):
        build_clone_script("DEV", "dev", "DEVELOPMENT", "RO")
    with pytest.raises(IdentifierError):
        build_clone_script("", "DEV", "DEVELOPMENT", "RO")
    with pytest.raises(IdentifierError):
        build_clone_script("my db", "DEV", "DEVELOPMENT", "RO")
    for admin_role in (
        "ACCOUNTADMIN",
        "securityadmin",
        "SYSADMIN",
        "USERADMIN",
        "ORGADMIN",
        "PUBLIC",
    ):
        with pytest.raises(IdentifierError):
            build_clone_script("TARGET_DB", "DEV", admin_role, "RO")
        with pytest.raises(IdentifierError):
            build_clone_script("TARGET_DB", "DEV", "DEVELOPMENT", admin_role)
    with pytest.raises(IdentifierError, match="must be different"):
        build_clone_script("TARGET_DB", "DEV", "DEVELOPMENT", "development")
    with pytest.raises(IdentifierError, match="must be different"):
        build_clone_script("TARGET_DB", "DEV", READ_ONLY_ROLE, READ_ONLY_ROLE)


def test_hides_admin_owner_roles():
    assert developer_roles(
        [
            "ORGADMIN",
            "ACCOUNTADMIN",
            "SECURITYADMIN",
            "USERADMIN",
            "SYSADMIN",
            "PUBLIC",
            "READ_ONLY_ROLE",
            "DEVELOPMENT",
            "SNOWFLAKE_LEARNING_ROLE",
        ]
    ) == ["DEVELOPMENT", "SNOWFLAKE_LEARNING_ROLE"]


def test_drop_then_clone():
    statements = [
        item.sql
        for item in build_statements("TARGET_DB", "DEV", "DEVELOPMENT", READ_ONLY_ROLE)
    ]
    assert statements[0] == "DROP DATABASE IF EXISTS TARGET_DB"
    assert (
        statements[1]
        == "CREATE DATABASE TARGET_DB CLONE DEV INCLUDE INTERNAL STAGES"
    )
    assert "DROP DATABASE IF EXISTS DEV" not in "\n".join(statements)
    assert any(
        item.sql
        == "GRANT OWNERSHIP ON ALL STAGES IN DATABASE TARGET_DB "
        "TO ROLE DEVELOPMENT COPY CURRENT GRANTS"
        for item in build_statements("TARGET_DB", "DEV", "DEVELOPMENT", READ_ONLY_ROLE)
    )


OWNER_TYPES = (
    "SCHEMAS",
    "TABLES",
    "VIEWS",
    "SEMANTIC VIEWS",
    "FILE FORMATS",
    "FUNCTIONS",
    "PROCEDURES",
    "STAGES",
)


def test_ownership_current_basics():
    sql = script()
    database = "YOUR_DB_NAME_WITH_YOUR_NAME"
    assert (
        f"GRANT OWNERSHIP ON DATABASE {database} "
        "TO ROLE DEVELOPMENT COPY CURRENT GRANTS;"
    ) in sql
    all_lines = [
        line for line in sql.splitlines() if line.startswith("GRANT OWNERSHIP ON ALL ")
    ]
    assert all_lines == [
        f"GRANT OWNERSHIP ON ALL {object_type} IN DATABASE {database} "
        "TO ROLE DEVELOPMENT COPY CURRENT GRANTS;"
        for object_type in OWNER_TYPES
    ]
    assert "GRANT OWNERSHIP ON FUTURE" not in sql
    for omitted in (
        "PIPES",
        "TAGS",
        "MASKING POLICIES",
        "EXTERNAL FUNCTIONS",
        "MATERIALIZED VIEWS",
        "ICEBERG TABLES",
        "STREAMS",
        "TASKS",
        "ALERTS",
        "ROW ACCESS POLICIES",
        "SEQUENCES",
        "EXTERNAL TABLES",
        "DYNAMIC TABLES",
        "EVENT TABLES",
    ):
        assert f"GRANT OWNERSHIP ON ALL {omitted}" not in sql
    assert "REVOKE CURRENT GRANTS" not in sql
    assert "GRANT ALL" not in sql


def test_readonly_privileges():
    sql = script()
    database = "YOUR_DB_NAME_WITH_YOUR_NAME"
    readonly_lines = [
        line
        for line in sql.splitlines()
        if line.startswith("GRANT ") and "TO ROLE READ_ONLY_ROLE" in line
    ]
    assert readonly_lines == [
        f"GRANT USAGE ON DATABASE {database} TO ROLE READ_ONLY_ROLE;",
        f"GRANT USAGE ON ALL SCHEMAS IN DATABASE {database} TO ROLE READ_ONLY_ROLE;",
        f"GRANT USAGE ON FUTURE SCHEMAS IN DATABASE {database} TO ROLE READ_ONLY_ROLE;",
        f"GRANT SELECT ON ALL TABLES IN DATABASE {database} TO ROLE READ_ONLY_ROLE;",
        f"GRANT SELECT ON FUTURE TABLES IN DATABASE {database} TO ROLE READ_ONLY_ROLE;",
        f"GRANT SELECT ON ALL VIEWS IN DATABASE {database} TO ROLE READ_ONLY_ROLE;",
        f"GRANT SELECT ON FUTURE VIEWS IN DATABASE {database} TO ROLE READ_ONLY_ROLE;",
    ]
    assert "CREATE ROLE" not in sql
    assert "MATERIALIZED VIEWS" not in "\n".join(readonly_lines)
    readonly_sql = "\n".join(readonly_lines)
    for token in (
        "ICEBERG",
        "EVENT",
        "STREAM",
        "STAGE",
        "FUNCTION",
        "TASK",
        "FILE FORMAT",
        "PIPE",
        "ALERT",
        "INSERT",
        "UPDATE",
        "DELETE",
        "TRUNCATE",
        "ALL PRIVILEGES",
        "WRITE",
        "OPERATE",
    ):
        assert token not in readonly_sql
    assert "TO ROLE PUBLIC" not in sql
    assert "GRANT OWNERSHIP ON FUTURE" not in sql


def test_script_has_no_comments():
    for line in script().splitlines():
        assert not line.lstrip().startswith("--")


def test_script_matches_final_grant_shape():
    sql = script()
    assert "INCLUDE INTERNAL STAGES" in sql
    assert "CREATE ROLE" not in sql
    assert "GRANT OWNERSHIP ON FUTURE" not in sql
    assert "MATERIALIZED VIEWS" not in sql
    assert "REVOKE CURRENT GRANTS" not in sql
    ownership = [
        line for line in sql.splitlines() if line.startswith("GRANT OWNERSHIP ")
    ]
    readonly = [
        line
        for line in sql.splitlines()
        if line.startswith("GRANT ") and "TO ROLE READ_ONLY_ROLE" in line
    ]
    assert len(ownership) == 1 + len(OWNER_TYPES)
    assert any("ON FUTURE SCHEMAS" in line for line in readonly)
    assert any("ON FUTURE TABLES" in line for line in readonly)
    assert any("ON FUTURE VIEWS" in line for line in readonly)
