import streamlit as st

from snowflake_client import PreflightError, connect, execute_statements, list_databases, list_roles
from sql_builder import (
    IdentifierError,
    build_clone_script,
    build_statements,
    developer_roles,
    validate_names,
)


st.set_page_config(page_title="Snowflake DB Clone Tool", layout="centered")
st.markdown(
    """
    <style>
    .block-container { max-width: 760px; }
    </style>
    """,
    unsafe_allow_html=True,
)
st.markdown(
    """
    <div style="display:flex;align-items:center;gap:12px;margin-bottom:0.5rem;">
      <svg width="42" height="42" viewBox="0 0 64 64" aria-hidden="true">
        <g fill="none" stroke="#3DDC97" stroke-width="6" stroke-linecap="round">
          <path d="M32 6v52M10 18l44 28M54 18L10 46"/>
        </g>
      </svg>
      <span style="font-size:2rem;font-weight:700;">Snowflake DB Clone Tool</span>
    </div>
    """,
    unsafe_allow_html=True,
)


def load_catalog() -> tuple[list[str], dict[str, str]]:
    conn = connect()
    try:
        return list_roles(conn), list_databases(conn)
    finally:
        conn.close()


if st.session_state.pop("refresh_requested", False) or "roles" not in st.session_state:
    try:
        roles, databases = load_catalog()
        st.session_state.roles = roles or ["DEVELOPMENT"]
        st.session_state.databases = databases
        st.session_state.conn_error = None
    except Exception as exc:
        st.session_state.roles = st.session_state.get("roles") or ["DEVELOPMENT"]
        st.session_state.databases = st.session_state.get("databases") or {}
        st.session_state.conn_error = str(exc)

if st.session_state.conn_error:
    st.error(st.session_state.conn_error)

roles = developer_roles(st.session_state.roles)
if roles:
    default_owner = "DEVELOPMENT" if "DEVELOPMENT" in roles else roles[0]
    if st.session_state.get("owner_role") not in roles:
        st.session_state.owner_role = default_owner
    if "READ_ONLY_ROLE" in roles:
        default_readonly = "READ_ONLY_ROLE"
    elif len(roles) > 1:
        default_readonly = next(
            (role for role in roles if role != st.session_state.owner_role),
            roles[0],
        )
    else:
        default_readonly = roles[0]
    if st.session_state.get("readonly_role") not in roles:
        st.session_state.readonly_role = default_readonly
else:
    st.error("No developer role is available. Account admin roles are hidden.")

target = st.text_input("Target DB name", "YOUR_DB_NAME_WITH_YOUR_NAME", key="target_db")
source = st.text_input("Clone from DB", "DEV", key="source_db")
owner = st.selectbox("Owner role", roles, key="owner_role") if roles else ""
readonly = st.selectbox("Read-only role", roles, key="readonly_role") if roles else ""

sql = ""
statements = []
names = None
if roles:
    try:
        names = validate_names(target, source, owner, readonly)
        statements = build_statements(target, source, owner, readonly)
        sql = build_clone_script(target, source, owner, readonly)
    except IdentifierError as exc:
        st.error(str(exc))

if names is not None:
    existing_owner = st.session_state.databases.get(names[0])
    if existing_owner:
        st.warning(
            f"{names[0]} already exists (owner: {existing_owner}). "
            "It will be dropped and recreated if you proceed."
        )

if st.button("Refresh SQL"):
    st.session_state.refresh_requested = True
    st.rerun()

st.subheader("Generated SQL")
st.markdown("**Please, always check db names you set up!**")
if sql:
    st.code(sql, language="sql")

confirmed = st.checkbox("I checked the database names and accept DROP of the target")
if st.button("Execute SQL", disabled=not confirmed or not sql):
    try:
        conn = connect()
        try:
            results = execute_statements(
                conn, statements, names[1], names[2], names[3]
            )
        finally:
            conn.close()
    except PreflightError as exc:
        st.error(str(exc))
    except Exception as exc:
        st.error(str(exc))
    else:
        for result in results:
            if result.status == "ok":
                st.success(result.sql)
            elif result.status == "skipped":
                st.warning(f"Skipped: {result.sql}\n\n{result.message}")
            else:
                st.error(f"Stopped: {result.sql}\n\n{result.message}")
                break
        st.session_state.refresh_requested = True
