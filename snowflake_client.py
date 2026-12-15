import os
from dataclasses import dataclass

import snowflake.connector
from dotenv import load_dotenv
from snowflake.connector import DictCursor

from sql_builder import Statement


class PreflightError(RuntimeError):
    """The script must not start, because DROP has not run yet."""


_REQUIRED_ENV = (
    "SNOWFLAKE_ACCOUNT",
    "SNOWFLAKE_USER",
    "SNOWFLAKE_PASSWORD",
    "SNOWFLAKE_ROLE",
    "SNOWFLAKE_WAREHOUSE",
)


def connect():
    load_dotenv()
    missing = [key for key in _REQUIRED_ENV if not os.environ.get(key)]
    if missing:
        raise ConnectionError("Missing environment variables: " + ", ".join(missing))
    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        password=os.environ["SNOWFLAKE_PASSWORD"],
        role=os.environ["SNOWFLAKE_ROLE"],
        warehouse=os.environ["SNOWFLAKE_WAREHOUSE"],
    )


def _fetch_dicts(conn, sql: str) -> list[dict]:
    cursor = conn.cursor(DictCursor)
    try:
        cursor.execute(sql)
        rows = cursor.fetchall()
    finally:
        cursor.close()
    return [{str(key).lower(): value for key, value in row.items()} for row in rows]


def list_roles(conn) -> list[str]:
    rows = _fetch_dicts(conn, "SHOW ROLES")
    return sorted({str(row["name"]).upper() for row in rows})


def list_databases(conn) -> dict[str, str]:
    rows = _fetch_dicts(conn, "SHOW DATABASES")
    return {str(row["name"]).upper(): str(row["owner"]) for row in rows}


def preflight(conn, source: str, owner: str, readonly: str) -> None:
    databases = list_databases(conn)
    if source.upper() not in databases:
        raise PreflightError(
            f"Source database {source} does not exist. Nothing was dropped."
        )
    roles = list_roles(conn)
    if owner.upper() not in roles:
        raise PreflightError(
            f"Owner role {owner} does not exist. Nothing was dropped."
        )
    if readonly.upper() not in roles:
        raise PreflightError(
            f"Read-only role {readonly} does not exist. Nothing was dropped."
        )


def is_unsupported_object_type(exc: Exception, sql: str) -> bool:
    if not sql.strip().upper().startswith("GRANT "):
        return False
    message = str(exc).lower()
    markers = (
        "invalid object type",
        "unknown object type",
        "unsupported feature",
        "is not supported",
        "not supported",
        "unexpected",
    )
    return any(marker in message for marker in markers)


@dataclass(frozen=True)
class StepResult:
    sql: str
    status: str
    message: str


def execute_statements(
    conn,
    statements: list[Statement],
    source: str,
    owner: str,
    readonly: str,
) -> list[StepResult]:
    preflight(conn, source, owner, readonly)
    results: list[StepResult] = []
    for statement in statements:
        try:
            cursor = conn.cursor()
            try:
                cursor.execute(statement.sql)
            finally:
                cursor.close()
            results.append(StepResult(statement.sql, "ok", "OK"))
        except Exception as exc:
            if is_unsupported_object_type(exc, statement.sql):
                results.append(StepResult(statement.sql, "skipped", str(exc)))
                continue
            results.append(StepResult(statement.sql, "failed", str(exc)))
            break
    return results