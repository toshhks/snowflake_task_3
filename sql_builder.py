import re
from dataclasses import dataclass


class IdentifierError(ValueError):
    """The name cannot be safely interpolated into SQL."""


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_SYSTEM_DATABASES = frozenset({"SNOWFLAKE", "SNOWFLAKE_SAMPLE_DATA"})
_OWNERSHIP_TYPES = (
    "SCHEMAS",
    "TABLES",
    "EXTERNAL TABLES",
    "DYNAMIC TABLES",
    "EVENT TABLES",
    "ICEBERG TABLES",
    "VIEWS",
    "MATERIALIZED VIEWS",
    "STAGES",
    "FILE FORMATS",
    "SEQUENCES",
    "STREAMS",
    "TASKS",
    "FUNCTIONS",
    "PROCEDURES",
    # Snowflake rejects GRANT OWNERSHIP ON ALL PIPES: bulk grant on pipes is restricted.
    # Pipe ownership stays with the source owner. The read-only role still does not get OPERATE.
    "ALERTS",
    "MASKING POLICIES",
    "ROW ACCESS POLICIES",
    "TAGS",
)


def normalize_identifier(value: str, label: str) -> str:
    raw = (value or "").strip()
    if not _IDENT.fullmatch(raw):
        raise IdentifierError(f"{label} must match [A-Za-z_][A-Za-z0-9_$]*")
    return raw.upper()


def validate_names(
    target: str,
    source: str,
    owner: str,
    readonly: str,
) -> tuple[str, str, str, str]:
    target_name = normalize_identifier(target, "Target database")
    source_name = normalize_identifier(source, "Source database")
    owner_name = normalize_identifier(owner, "Owner role")
    readonly_name = normalize_identifier(readonly, "Read-only role")
    if target_name == source_name:
        raise IdentifierError(
            "Target database must be different from the source database."
        )
    if target_name in _SYSTEM_DATABASES:
        raise IdentifierError(
            f"{target_name} is a system database and cannot be replaced."
        )
    return target_name, source_name, owner_name, readonly_name


@dataclass(frozen=True)
class Statement:
    sql: str
    reason: str


def ownership_statements(target_name: str, owner_name: str) -> list[Statement]:
    statements = [
        Statement(
            sql=(
                f"GRANT OWNERSHIP ON DATABASE {target_name} "
                f"TO ROLE {owner_name} REVOKE CURRENT GRANTS"
            ),
            reason=(
                "The clone is owned by the connection role. "
                "Hand the database to the owner role and revoke grants already issued on it."
            ),
        )
    ]
    for object_type in _OWNERSHIP_TYPES:
        statements.append(
            Statement(
                sql=(
                    f"GRANT OWNERSHIP ON ALL {object_type} IN DATABASE {target_name} "
                    f"TO ROLE {owner_name} REVOKE CURRENT GRANTS"
                ),
                reason=(
                    f"Cloned {object_type.lower()} keep the source owner and the source grants. "
                    "Transfer ownership and revoke those copied grants."
                ),
            )
        )
    for object_type in _OWNERSHIP_TYPES:
        statements.append(
            Statement(
                sql=(
                    f"GRANT OWNERSHIP ON FUTURE {object_type} IN DATABASE {target_name} "
                    f"TO ROLE {owner_name}"
                ),
                reason=(
                    f"FUTURE ownership does not change existing {object_type.lower()}. "
                    "An object created later by another role is assigned to the owner role."
                ),
            )
        )
    return statements

def _grant_all_and_future(
    target_name: str,
    role_name: str,
    privilege: str,
    object_type: str,
    existing_reason: str,
    future_reason: str,
) -> list[Statement]:
    return [
        Statement(
            sql=(
                f"GRANT {privilege} ON ALL {object_type} IN DATABASE {target_name} "
                f"TO ROLE {role_name}"
            ),
            reason=existing_reason,
        ),
        Statement(
            sql=(
                f"GRANT {privilege} ON FUTURE {object_type} IN DATABASE {target_name} "
                f"TO ROLE {role_name}"
            ),
            reason=future_reason,
        ),
    ]


def readonly_statements(target_name: str, readonly_name: str) -> list[Statement]:
    statements = [
        Statement(
            sql=f"CREATE ROLE IF NOT EXISTS {readonly_name}",
            reason=(
                "Create the read-only role when it is missing. "
                "The grants below would fail if the role did not exist. "
                "The owner role is not created here."
            ),
        ),
        Statement(
            sql=f"GRANT USAGE ON DATABASE {target_name} TO ROLE {readonly_name}",
            reason=(
                "USAGE on the database lets the read-only role resolve the database. "
                "SELECT on a table does not grant this."
            ),
        ),
    ]
    statements.extend(
        _grant_all_and_future(
            target_name,
            readonly_name,
            "USAGE",
            "SCHEMAS",
            "USAGE on each existing schema lets the read-only role resolve objects in that schema. SELECT on a table does not include schema USAGE.",
            "The same schema USAGE for schemas created after this clone.",
        )
    )
    select_types = (
        "TABLES",
        "VIEWS",
        "MATERIALIZED VIEWS",
        "EXTERNAL TABLES",
        "DYNAMIC TABLES",
        "EVENT TABLES",
        "ICEBERG TABLES",
    )
    for object_type in select_types:
        statements.extend(
            _grant_all_and_future(
                target_name,
                readonly_name,
                "SELECT",
                object_type,
                f"SELECT is the read privilege on existing {object_type.lower()}. It does not grant INSERT, UPDATE, DELETE, or TRUNCATE.",
                f"The same SELECT for {object_type.lower()} created after this clone.",
            )
        )
    statements.extend(
        _grant_all_and_future(
            target_name,
            readonly_name,
            "SELECT",
            "STREAMS",
            "SELECT lets the role inspect existing streams. Reading a stream does not consume it. Only DML consumes a stream, and this role has no DML.",
            "The same SELECT for streams created after this clone.",
        )
    )
    statements.extend(
        _grant_all_and_future(
            target_name,
            readonly_name,
            "USAGE",
            "FUNCTIONS",
            "USAGE lets the role call existing UDFs from queries and views. Procedures are excluded: USAGE on a procedure is CALL and can change data.",
            "The same function USAGE for functions created after this clone.",
        )
    )
    statements.extend(
        _grant_all_and_future(
            target_name,
            readonly_name,
            "USAGE",
            "FILE FORMATS",
            "USAGE lets the role reference an existing file format in a statement. It does not grant write access.",
            "The same file format USAGE for formats created after this clone.",
        )
    )
    statements.extend(
        _grant_all_and_future(
            target_name,
            readonly_name,
            "READ",
            "STAGES",
            "READ lets the role read files from existing stages. WRITE is not granted.",
            "The same stage READ for stages created after this clone.",
        )
    )
    # Bulk grants on pipes are restricted, including MONITOR, so pipes are omitted here.
    for object_type in ("TASKS", "DYNAMIC TABLES"):
        statements.extend(
            _grant_all_and_future(
                target_name,
                readonly_name,
                "MONITOR",
                object_type,
                f"MONITOR lets the role see state and history of existing {object_type.lower()}. OPERATE is not granted, so the role cannot resume, pause, or refresh them.",
                f"The same MONITOR for {object_type.lower()} created after this clone.",
            )
        )
    return statements

def build_statements(
    target: str,
    source: str,
    owner: str,
    readonly: str,
) -> list[Statement]:
    target_name, source_name, owner_name, readonly_name = validate_names(
        target, source, owner, readonly
    )
    statements = [
        Statement(
            sql=f"DROP DATABASE IF EXISTS {target_name}",
            reason=(
                "The personal clone is recreated. IF EXISTS is safe when the database "
                "is not there yet. This statement does not drop the source database."
            ),
        ),
        Statement(
            sql=f"CREATE DATABASE {target_name} CLONE {source_name}",
            reason=(
                "Zero-copy clone. Grants on the database itself are not copied, and "
                "child objects keep the source owner. Access is rebuilt by the following statements."
            ),
        ),
    ]
    statements.extend(ownership_statements(target_name, owner_name))
    statements.extend(readonly_statements(target_name, readonly_name))
    return statements

def render_sql(statements: list[Statement]) -> str:
    lines: list[str] = []
    for statement in statements:
        if statement.reason:
            lines.append(f"-- {statement.reason}")
        sql = statement.sql.strip()
        if not sql.endswith(";"):
            sql += ";"
        lines.append(sql)
    return "\n".join(lines) + "\n"


def build_clone_script(
    target: str,
    source: str,
    owner: str,
    readonly: str,
) -> str:
    return render_sql(build_statements(target, source, owner, readonly))
