# Snowflake DB Clone Tool

Streamlit page that clones a Snowflake database for one owner role and one read-only role. The generated script is the source of truth, and Execute runs that script only after the names are confirmed.

## Run

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create `.env` in the project root. It is gitignored.

```text
SNOWFLAKE_ACCOUNT=
SNOWFLAKE_USER=
SNOWFLAKE_PASSWORD=
SNOWFLAKE_ROLE=ACCOUNTADMIN
SNOWFLAKE_WAREHOUSE=COMPUTE_WH
```

`SNOWFLAKE_ACCOUNT` is the account identifier only, for example `ORG-ACCOUNT`. Do not include `https://` or `.snowflakecomputing.com`. The connection role needs `CREATE DATABASE` and `MANAGE GRANTS`. `ACCOUNTADMIN` has both, so it stays in `.env`. The form does not offer it as the clone owner.

```bash
streamlit run app.py
pytest
```

The first statement is `DROP DATABASE IF EXISTS` for the target. The page keeps Execute disabled until the confirmation checkbox is set. The source database and `SNOWFLAKE` / `SNOWFLAKE_SAMPLE_DATA` cannot be used as the target. Preflight checks that the source database, owner role, and read-only role already exist before any `DROP`.

## Why a clone does not keep the right permissions

`CREATE DATABASE target CLONE source INCLUDE INTERNAL STAGES` does not copy grants on the database. The new database is owned by the role that runs the statement, which is the connection role, not the owner selected in the form.

Objects inside the clone behave differently. Schemas, tables, and the other children keep the source owner, and grants on those children are copied.

`OWNERSHIP` on the database does not move the children, so the script transfers the database and the current basic object types. `GRANT ALL` is not used. Ownership already gives the owner full control.

`COPY CURRENT GRANTS` keeps those copied grants. The new owner becomes the grantor, so integrations, pipelines, and service roles from the source keep working. `REVOKE CURRENT GRANTS` is not used.

Warehouse `USAGE` is not part of the script. A warehouse is an account object, not part of the database. The role needs that privilege already.

## Stages

Snowflake treats stages differently when cloning a database:

- External named stages are cloned. The cloud bucket is not copied. Child grants such as `USAGE` come with the stage.
- Internal named stages are not cloned unless the statement includes `INCLUDE INTERNAL STAGES`. Without that clause their grants would not appear in the clone either.
- A table stage is cloned with its table. Files that were in the source table stage are not copied.

The script uses `INCLUDE INTERNAL STAGES`, then `GRANT OWNERSHIP ON ALL STAGES ... COPY CURRENT GRANTS` so both external and internal named stages move to the owner role with their existing grants.

## Owner role

The script does not create the owner role. Pick a developer role that already exists. The form hides `ACCOUNTADMIN`, `SECURITYADMIN`, `SYSADMIN`, `USERADMIN`, `ORGADMIN`, `PUBLIC`, and `READ_ONLY_ROLE`.

`GRANT OWNERSHIP ON DATABASE ... COPY CURRENT GRANTS` hands the new database to that role and keeps grants already issued on it. The connection role owns the database immediately after `CLONE`.

`GRANT OWNERSHIP ON ALL <type> IN DATABASE ... COPY CURRENT GRANTS` does the same for objects that already exist in the clone. The types are `SCHEMAS`, `TABLES`, `VIEWS`, `SEMANTIC VIEWS`, `FILE FORMATS`, `FUNCTIONS`, `PROCEDURES`, and `STAGES`.

There is no future ownership grant for the owner role. An object created later by that role is already owned by it. Custom object types such as iceberg tables, streams, tasks, alerts, and materialized views are left out of this basic set.

## Read-only role

The read-only role is fixed as `READ_ONLY_ROLE`. The form shows that name and does not let the user pick another role. The role must already exist on the account, the same way a loader role would. The script never creates it.

`USAGE` on the database lets the role resolve the database. `SELECT` on a table does not include it.

`USAGE` on all and future schemas lets the role resolve objects inside a schema, including schemas created later by the owner.

`SELECT` on all and future `TABLES` and `VIEWS` is the read privilege. It does not include `INSERT`, `UPDATE`, `DELETE`, or `TRUNCATE`. Materialized views are not part of this basic set.

## Privileges left out on purpose

The read-only role does not receive:

- `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, or `ALL PRIVILEGES`
- access to stages, functions, procedures, file formats, semantic views, or other non-basic objects
- `CREATE` on the database or its schemas
- any grant to `PUBLIC`

If the account does not support one of the object types, Execute skips that `GRANT` and records the error. Any other error stops the script. `DROP` cannot be rolled back, so the skipped case is limited to an unsupported object type on a `GRANT`.
