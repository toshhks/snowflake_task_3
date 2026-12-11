import pytest

from sql_builder import IdentifierError, build_clone_script, build_statements, developer_roles


def script() -> str:
    return build_clone_script(
        "YOUR_DB_NAME_WITH_YOUR_NAME",
        "dev",
        "development",
        "read_only_role",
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


def test_hides_admin_owner_roles():
    assert developer_roles(
        [
            "ORGADMIN",
            "ACCOUNTADMIN",
            "SECURITYADMIN",
            "USERADMIN",
            "SYSADMIN",
            "PUBLIC",
            "DEVELOPMENT",
            "SNOWFLAKE_LEARNING_ROLE",
        ]
    ) == ["DEVELOPMENT", "SNOWFLAKE_LEARNING_ROLE"]


def test_drop_then_clone():
    statements = [
        item.sql
        for item in build_statements("TARGET_DB", "DEV", "DEVELOPMENT", "READ_ONLY_ROLE")
    ]
    assert statements[0] == "DROP DATABASE IF EXISTS TARGET_DB"
    assert statements[1] == "CREATE DATABASE TARGET_DB CLONE DEV"
    assert "DROP DATABASE IF EXISTS DEV" not in "\n".join(statements)


OWNER_TYPES = (
    "SCHEMAS",
    "TABLES",
    "VIEWS",
    "MATERIALIZED VIEWS",
    "SEMANTIC VIEWS",
    "FILE FORMATS",
    "FUNCTIONS",
    "PROCEDURES",
    "EXTERNAL TABLES",
    "DYNAMIC TABLES",
    "EVENT TABLES",
    "ICEBERG TABLES",
    "STAGES",
    "SEQUENCES",
    "STREAMS",
    "TASKS",
    "ALERTS",
)
OWNER_ALL_ONLY_TYPES = ("ROW ACCESS POLICIES",)


def test_ownership_copy_and_future():
    sql = script()
    database = "YOUR_DB_NAME_WITH_YOUR_NAME"
    assert (
        f"GRANT OWNERSHIP ON DATABASE {database} "
        "TO ROLE DEVELOPMENT COPY CURRENT GRANTS;"
    ) in sql
    all_lines = [
        line for line in sql.splitlines() if line.startswith("GRANT OWNERSHIP ON ALL ")
    ]
    future_lines = [
        line for line in sql.splitlines() if line.startswith("GRANT OWNERSHIP ON FUTURE ")
    ]
    assert all_lines == [
        f"GRANT OWNERSHIP ON ALL {object_type} IN DATABASE {database} "
        "TO ROLE DEVELOPMENT COPY CURRENT GRANTS;"
        for object_type in OWNER_TYPES + OWNER_ALL_ONLY_TYPES
    ]
    assert future_lines == [
        f"GRANT OWNERSHIP ON FUTURE {object_type} IN DATABASE {database} "
        f"TO ROLE DEVELOPMENT;"
        for object_type in OWNER_TYPES
    ]
    for omitted in ("PIPES", "TAGS", "MASKING POLICIES", "EXTERNAL FUNCTIONS"):
        assert f"GRANT OWNERSHIP ON ALL {omitted}" not in sql
        assert f"GRANT OWNERSHIP ON FUTURE {omitted}" not in sql
    assert "GRANT OWNERSHIP ON FUTURE ROW ACCESS POLICIES" not in sql
    assert "REVOKE CURRENT GRANTS" not in sql
    assert "GRANT ALL" not in sql


def test_readonly_privileges():
    sql = script()
    readonly_lines = [
        line
        for line in sql.splitlines()
        if line.startswith("GRANT ") and "TO ROLE READ_ONLY_ROLE" in line
    ]
    assert readonly_lines == [
        "GRANT USAGE ON DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;",
        "GRANT USAGE ON ALL SCHEMAS IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;",
        "GRANT SELECT ON ALL TABLES IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;",
        "GRANT SELECT ON ALL VIEWS IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;",
        "GRANT SELECT ON ALL MATERIALIZED VIEWS IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;",
    ]
    assert "CREATE ROLE IF NOT EXISTS READ_ONLY_ROLE;" in sql
    readonly_sql = "\n".join(readonly_lines)
    for token in (
        "FUTURE",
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


def test_every_grant_has_a_comment():
    lines = [line for line in script().splitlines() if line.strip()]
    for index, line in enumerate(lines):
        if line.startswith("GRANT "):
            assert lines[index - 1].startswith("-- ")