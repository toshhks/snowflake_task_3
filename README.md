# Snowflake DB Clone Tool

Streamlit page that clones a Snowflake database for one owner role and one read-only role. The generated script is the source of truth: every `GRANT` has a comment, and Execute runs that script only after the names are confirmed.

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

`SNOWFLAKE_ACCOUNT` is the account identifier only, for example `ORG-ACCOUNT`. Do not include `https://` or `.snowflakecomputing.com`. The connection role needs `CREATE DATABASE` and `MANAGE GRANTS`. `ACCOUNTADMIN` has both.

```bash
streamlit run app.py
pytest
```

The first statement is `DROP DATABASE IF EXISTS` for the target. The page keeps Execute disabled until the confirmation checkbox is set. The source database and `SNOWFLAKE` / `SNOWFLAKE_SAMPLE_DATA` cannot be used as the target.

## Why a clone does not keep the right permissions

`CREATE DATABASE target CLONE source` does not copy grants on the database. The new database is owned by the role that runs the statement, which is the connection role, not the owner selected in the form.

Objects inside the clone behave differently. Schemas, tables, and the other children keep the source owner, and grants on those children are copied. A personal database would stay open to everyone who can use the source.

`OWNERSHIP` on the database does not move the children, so the script transfers the database, every current child type, and future objects of those types. `GRANT ALL` is not used. Ownership already gives the owner full control, and `ALL` cannot be explained one privilege at a time.

`COPY CURRENT GRANTS` is not used either. It would keep the copied source grants, and those grants would not be visible as lines in this script. `REVOKE CURRENT GRANTS` drops them at the moment ownership moves. The read-only grants below are then the only read path this script adds.

Warehouse `USAGE` is not part of the script. A warehouse is an account object, not part of the database. The role needs that privilege already.

## Owner role

The script does not create the owner role. Pick a role that already exists.

`GRANT OWNERSHIP ON DATABASE ... REVOKE CURRENT GRANTS` hands the new database to that role. The connection role owns it immediately after `CLONE`.

`GRANT OWNERSHIP ON ALL <type> IN DATABASE ... REVOKE CURRENT GRANTS` does the same for objects that already exist in the clone. Without schema ownership the owner cannot create or drop objects there. The types are `SCHEMAS`, `TABLES`, `EXTERNAL TABLES`, `DYNAMIC TABLES`, `EVENT TABLES`, `ICEBERG TABLES`, `VIEWS`, `MATERIALIZED VIEWS`, `STAGES`, `FILE FORMATS`, `SEQUENCES`, `STREAMS`, `TASKS`, `FUNCTIONS`, `PROCEDURES`, `ALERTS`, `MASKING POLICIES`, `ROW ACCESS POLICIES`, and `TAGS`.

Pipes are not in that list. Snowflake rejects bulk grants on pipes, including `GRANT OWNERSHIP ON ALL PIPES` and `GRANT MONITOR ON ALL PIPES`. Either statement stops the script, so pipes are left out. Cloned pipes keep the source owner, and the read-only role receives no pipe privilege.

`GRANT OWNERSHIP ON FUTURE <type> IN DATABASE ...` does not change objects that were just cloned. Future ownership has no `REVOKE CURRENT GRANTS` clause. It assigns objects created later by another role, such as a task or a procedure, to the owner role. Both forms are required.

## Read-only role

`CREATE ROLE IF NOT EXISTS` creates the read-only role when it is missing. The grants would fail otherwise.

`USAGE` on the database lets the role resolve the database. `SELECT` on a table does not include it.

`USAGE` on all and future schemas lets the role resolve objects inside a schema. `SELECT` on a table does not include schema `USAGE` either.

`SELECT` on all and future `TABLES`, `VIEWS`, `MATERIALIZED VIEWS`, `EXTERNAL TABLES`, `DYNAMIC TABLES`, `EVENT TABLES`, `ICEBERG TABLES`, and `STREAMS` is the read privilege. It does not include `INSERT`, `UPDATE`, `DELETE`, or `TRUNCATE`. A query on a stream does not consume it. Only DML consumes a stream, and this role has no DML.

`USAGE` on all and future functions lets the role call UDFs from queries and views. Procedures are excluded: `USAGE` on a procedure is `CALL`, and a procedure can change data.

`USAGE` on all and future file formats lets the role reference a format in a statement. It does not grant write access.

`READ` on all and future stages lets the role read files. `WRITE` is not granted.

`MONITOR` on all and future tasks and dynamic tables lets the role see state and history. `OPERATE` is not granted, so the role cannot resume, pause, or refresh those objects. Pipes are omitted because Snowflake restricts bulk grants on them.

Each of these privileges is granted twice where new objects can appear later: once on `ALL` and once on `FUTURE`.

## Privileges left out on purpose

The read-only role does not receive:

- `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, or `ALL PRIVILEGES`
- `USAGE` on procedures or sequences (`NEXTVAL` changes a sequence)
- `WRITE` on stages
- `OPERATE` on tasks, pipes, or dynamic tables
- `CREATE` on the database or its schemas
- any grant to `PUBLIC`

If the account does not support one of the object types, Execute skips that `GRANT` and records the error. Any other error stops the script. `DROP` cannot be rolled back, so the skipped case is limited to an unsupported object type on a `GRANT`.
