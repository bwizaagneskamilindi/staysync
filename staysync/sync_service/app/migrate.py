"""Apply the service's idempotent PostgreSQL schema before first startup."""
import os
from pathlib import Path

import psycopg


def main():
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        raise SystemExit("Set DATABASE_URL before applying the StaySync schema.")
    schema_path = Path(__file__).with_name("schema.sql")
    # The file contains only DDL statements, so applying each statement
    # separately works with managed Postgres services that disable multi-query.
    # A transaction-scoped lock prevents two API replicas from racing the
    # first-start DDL. It also works with Neon/PgBouncer transaction pooling.
    statements = schema_path.read_text(encoding="utf-8").split(";")
    with psycopg.connect(database_url) as connection:
        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext('staysync-schema'))"
        )
        for statement in statements:
            if statement.strip():
                connection.execute(statement)
    print("StaySync booking schema is ready.")


if __name__ == "__main__":
    main()
