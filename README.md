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

`SNOWFLAKE_ACCOUNT` is the account identifier only, for example `ORG-ACCOUNT`. Do not include `https://` or `.snowflakecomputing.com`. The connection role needs `CREATE DATABASE` and `MANAGE GRANTS`. `ACCOUNTADMIN` has both, so it stays in `.env`. The form does not offer it as the clone owner.

```bash
streamlit run app.py
pytest
```

The first statement is `DROP DATABASE IF EXISTS` for the target. The page keeps Execute disabled until the confirmation checkbox is set. The source database and `SNOWFLAKE` / `SNOWFLAKE_SAMPLE_DATA` cannot be used as the target.

## Why a clone does not keep the right permissions

`CREATE DATABASE target CLONE source` does not copy grants on the database. The new database is owned by the role that runs the statement, which is the connection role, not the owner selected in the form.

Objects inside the clone behave differently. Schemas, tables, and the other children keep the source owner, and grants on those children are copied.

`OWNERSHIP` on the database does not move the children, so the script transfers the database, every current child type, and future objects of those types. `GRANT ALL` is not used. Ownership already gives the owner full control, and `ALL` cannot be explained one privilege at a time.

`COPY CURRENT GRANTS` keeps those copied grants. The new owner becomes the grantor, so integrations, pipelines, and service roles from the source keep working. `REVOKE CURRENT GRANTS` is not used. Future ownership has no `COPY CURRENT GRANTS` clause.

Warehouse `USAGE` is not part of the script. A warehouse is an account object, not part of the database. The role needs that privilege already.

## Owner role

The script does not create the owner role. Pick a developer role that already exists. The form hides `ACCOUNTADMIN`, `SECURITYADMIN`, `SYSADMIN`, `USERADMIN`, `ORGADMIN`, and `PUBLIC`.

`GRANT OWNERSHIP ON DATABASE ... COPY CURRENT GRANTS` hands the new database to that role and keeps grants already issued on it. The connection role owns the database immediately after `CLONE`.

`GRANT OWNERSHIP ON ALL <type> IN DATABASE ... COPY CURRENT GRANTS` does the same for objects that already exist in the clone. Without schema ownership the owner cannot create or drop objects there. The types are `SCHEMAS`, `TABLES`, `VIEWS`, `MATERIALIZED VIEWS`, `SEMANTIC VIEWS`, `FILE FORMATS`, `FUNCTIONS`, `PROCEDURES`, `EXTERNAL TABLES`, `DYNAMIC TABLES`, `EVENT TABLES`, `ICEBERG TABLES`, `STAGES`, `SEQUENCES`, `STREAMS`, `TASKS`, `ALERTS`, and `ROW ACCESS POLICIES`.

The script does not grant ownership of pipes, tags, masking policies, or external functions. Snowflake does not allow bulk ownership grants on pipes or masking policies. `GRANT OWNERSHIP ON ALL TAGS` and `GRANT OWNERSHIP ON FUTURE TAGS` are not valid statements. External functions are not an ownership object type. Those objects keep the owner from the source database.

`GRANT OWNERSHIP ON FUTURE <type> IN DATABASE ...` does not change objects that were just cloned. Future ownership has no `COPY CURRENT GRANTS` clause. It assigns objects created later by another role, such as a task or a procedure, to the owner role. Snowflake does not support future ownership of row access policies, so that type is granted only on objects that already exist.

## Read-only role

The read-only role is for an analyst or a business user who wants to look at the data developers put in the clone.

`CREATE ROLE IF NOT EXISTS` creates the read-only role when it is missing. The grants would fail otherwise.

`USAGE` on the database lets the role resolve the database. `SELECT` on a table does not include it.

`USAGE` on existing schemas lets the role resolve objects inside a schema. `SELECT` on a table does not include schema `USAGE` either.

`SELECT` on existing `TABLES`, `VIEWS`, and `MATERIALIZED VIEWS` is the read privilege. It does not include `INSERT`, `UPDATE`, `DELETE`, or `TRUNCATE`. There is no future grant for this role. New objects stay with the owner role until someone grants access again.

## Privileges left out on purpose

The read-only role does not receive:

- future grants
- `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, or `ALL PRIVILEGES`
- access to external tables, dynamic tables, event tables, iceberg tables, streams, functions, procedures, sequences, file formats, stages, tasks, pipes, or alerts
- `CREATE` on the database or its schemas
- any grant to `PUBLIC`

If the account does not support one of the object types, Execute skips that `GRANT` and records the error. Any other error stops the script. `DROP` cannot be rolled back, so the skipped case is limited to an unsupported object type on a `GRANT`.
