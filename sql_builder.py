import re
from dataclasses import dataclass


class IdentifierError(ValueError):
    """The name cannot be safely interpolated into SQL."""


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_SYSTEM_DATABASES = frozenset({"SNOWFLAKE", "SNOWFLAKE_SAMPLE_DATA"})
_ADMIN_ROLES = frozenset(
    {
        "ACCOUNTADMIN",
        "SECURITYADMIN",
        "SYSADMIN",
        "USERADMIN",
        "ORGADMIN",
        "PUBLIC",
    }
)
# ALL and FUTURE ownership. Snowflake documents these plurals for future ownership.
# Schemas are granted in a database: future schemas are not an in-schema grant.
_OWNERSHIP_TYPES = (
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
# Bulk ownership is allowed. Future ownership is not documented for this type.
_OWNERSHIP_ALL_ONLY_TYPES = ("ROW ACCESS POLICIES",)


def developer_roles(roles: list[str]) -> list[str]:
    """Roles a developer can pick as the clone owner."""
    return [role for role in roles if role.upper() not in _ADMIN_ROLES]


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
    if owner_name in _ADMIN_ROLES:
        raise IdentifierError(
            f"{owner_name} cannot be the clone owner. Pick a developer role."
        )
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
                f"TO ROLE {owner_name} COPY CURRENT GRANTS"
            ),
            reason=(
                "The clone is owned by the connection role. "
                "Hand the database to the owner role and keep grants already issued on it."
            ),
        )
    ]
    for object_type in _OWNERSHIP_TYPES + _OWNERSHIP_ALL_ONLY_TYPES:
        statements.append(
            Statement(
                sql=(
                    f"GRANT OWNERSHIP ON ALL {object_type} IN DATABASE {target_name} "
                    f"TO ROLE {owner_name} COPY CURRENT GRANTS"
                ),
                reason=(
                    f"Cloned {object_type.lower()} keep the source owner and the source grants. "
                    "Transfer ownership and keep those grants so existing roles continue to work."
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
                "USAGE on the database lets an analyst resolve the database. "
                "SELECT on a table does not grant this."
            ),
        ),
        Statement(
            sql=f"GRANT USAGE ON ALL SCHEMAS IN DATABASE {target_name} TO ROLE {readonly_name}",
            reason=(
                "USAGE on each existing schema lets an analyst resolve objects in that schema. "
                "SELECT on a table does not include schema USAGE."
            ),
        ),
    ]
    for object_type in ("TABLES", "VIEWS", "MATERIALIZED VIEWS"):
        statements.append(
            Statement(
                sql=(
                    f"GRANT SELECT ON ALL {object_type} IN DATABASE {target_name} "
                    f"TO ROLE {readonly_name}"
                ),
                reason=(
                    f"SELECT lets an analyst read existing {object_type.lower()}. "
                    "It does not grant INSERT, UPDATE, DELETE, or TRUNCATE."
                ),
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
