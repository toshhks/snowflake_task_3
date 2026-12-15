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
# Fixed analyst role. The app does not let the user pick another name.
READ_ONLY_ROLE = "READ_ONLY_ROLE"
# Current ownership only. Objects created later by this role are owned by it already.
_OWNERSHIP_TYPES = (
    "SCHEMAS",
    "TABLES",
    "VIEWS",
    "SEMANTIC VIEWS",
    "FILE FORMATS",
    "FUNCTIONS",
    "PROCEDURES",
    "STAGES",
)


def developer_roles(roles: list[str]) -> list[str]:
    """Roles a developer can pick as the clone owner."""
    blocked = _ADMIN_ROLES | {READ_ONLY_ROLE}
    return [role for role in roles if role.upper() not in blocked]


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
    if readonly_name in _ADMIN_ROLES:
        raise IdentifierError(
            f"{readonly_name} cannot be the read-only role. Pick a developer role."
        )
    if owner_name == readonly_name:
        raise IdentifierError(
            "Owner role and Read-only role must be different."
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


def ownership_statements(target_name: str, owner_name: str) -> list[Statement]:
    statements = [
        Statement(
            f"GRANT OWNERSHIP ON DATABASE {target_name} "
            f"TO ROLE {owner_name} COPY CURRENT GRANTS"
        )
    ]
    for object_type in _OWNERSHIP_TYPES:
        statements.append(
            Statement(
                f"GRANT OWNERSHIP ON ALL {object_type} IN DATABASE {target_name} "
                f"TO ROLE {owner_name} COPY CURRENT GRANTS"
            )
        )
    return statements


def readonly_statements(target_name: str, readonly_name: str) -> list[Statement]:
    statements = [
        Statement(f"GRANT USAGE ON DATABASE {target_name} TO ROLE {readonly_name}"),
        Statement(
            f"GRANT USAGE ON ALL SCHEMAS IN DATABASE {target_name} "
            f"TO ROLE {readonly_name}"
        ),
        Statement(
            f"GRANT USAGE ON FUTURE SCHEMAS IN DATABASE {target_name} "
            f"TO ROLE {readonly_name}"
        ),
    ]
    for object_type in ("TABLES", "VIEWS"):
        statements.append(
            Statement(
                f"GRANT SELECT ON ALL {object_type} IN DATABASE {target_name} "
                f"TO ROLE {readonly_name}"
            )
        )
        statements.append(
            Statement(
                f"GRANT SELECT ON FUTURE {object_type} IN DATABASE {target_name} "
                f"TO ROLE {readonly_name}"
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
        Statement(f"DROP DATABASE IF EXISTS {target_name}"),
        Statement(
            f"CREATE DATABASE {target_name} CLONE {source_name} "
            "INCLUDE INTERNAL STAGES"
        ),
    ]
    statements.extend(ownership_statements(target_name, owner_name))
    statements.extend(readonly_statements(target_name, readonly_name))
    return statements


def render_sql(statements: list[Statement]) -> str:
    lines: list[str] = []
    for statement in statements:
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
