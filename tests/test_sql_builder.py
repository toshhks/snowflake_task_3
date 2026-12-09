import pytest

from sql_builder import IdentifierError, build_clone_script, build_statements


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


def test_drop_then_clone():
    statements = [
        item.sql
        for item in build_statements("TARGET_DB", "DEV", "DEVELOPMENT", "READ_ONLY_ROLE")
    ]
    assert statements[0] == "DROP DATABASE IF EXISTS TARGET_DB"
    assert statements[1] == "CREATE DATABASE TARGET_DB CLONE DEV"
    assert "DROP DATABASE IF EXISTS DEV" not in "\n".join(statements)


def test_ownership_revoke_and_future():
    sql = script()
    assert (
        "GRANT OWNERSHIP ON DATABASE YOUR_DB_NAME_WITH_YOUR_NAME "
        "TO ROLE DEVELOPMENT REVOKE CURRENT GRANTS;"
    ) in sql
    assert (
        "GRANT OWNERSHIP ON ALL SCHEMAS IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME "
        "TO ROLE DEVELOPMENT REVOKE CURRENT GRANTS;"
    ) in sql
    assert (
        "GRANT OWNERSHIP ON FUTURE TABLES IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME "
        "TO ROLE DEVELOPMENT;"
    ) in sql
    assert "GRANT OWNERSHIP ON ALL PIPES" not in sql
    assert "GRANT OWNERSHIP ON FUTURE PIPES" not in sql
    assert "COPY CURRENT GRANTS" not in sql
    assert "GRANT ALL" not in sql
    for line in sql.splitlines():
        if line.startswith("GRANT OWNERSHIP ON FUTURE"):
            assert "REVOKE CURRENT GRANTS" not in line
        if line.startswith("GRANT OWNERSHIP ON ALL") or line.startswith("GRANT OWNERSHIP ON DATABASE"):
            assert "REVOKE CURRENT GRANTS" in line


def test_readonly_privileges():
    sql = script()
    assert "CREATE ROLE IF NOT EXISTS READ_ONLY_ROLE;" in sql
    assert "GRANT USAGE ON DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;" in sql
    assert "GRANT SELECT ON ALL TABLES IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;" in sql
    assert "GRANT SELECT ON FUTURE STREAMS IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;" in sql
    assert "GRANT READ ON ALL STAGES IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;" in sql
    assert "GRANT MONITOR ON ALL TASKS IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;" in sql
    assert "GRANT MONITOR ON ALL PIPES" not in sql
    assert "GRANT MONITOR ON FUTURE PIPES" not in sql
    assert "GRANT USAGE ON ALL FUNCTIONS IN DATABASE YOUR_DB_NAME_WITH_YOUR_NAME TO ROLE READ_ONLY_ROLE;" in sql
    readonly_lines = [
        line
        for line in sql.splitlines()
        if line.startswith("GRANT ") and "TO ROLE READ_ONLY_ROLE" in line
    ]
    for line in readonly_lines:
        for word in ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "ALL PRIVILEGES", "WRITE", "OPERATE"):
            assert word not in line
        assert "PROCEDURE" not in line
        assert "SEQUENCE" not in line
    assert "TO ROLE PUBLIC" not in sql


def test_every_grant_has_a_comment():
    lines = [line for line in script().splitlines() if line.strip()]
    for index, line in enumerate(lines):
        if line.startswith("GRANT "):
            assert lines[index - 1].startswith("-- ")