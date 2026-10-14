"""Create the named development database without modifying an existing one."""

from sqlalchemy import create_engine, text

from backend.infrastructure.database.migration_config import database_url


def main() -> None:
    target = database_url().database
    if target != "InterviewFlow":
        raise SystemExit("This bootstrap only creates the exact database InterviewFlow.")
    engine = create_engine(database_url("postgres"), isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target}
        )
        if exists:
            print("InterviewFlow already exists; preserved without changes.")
        else:
            connection.exec_driver_sql(
                'CREATE DATABASE "InterviewFlow" WITH ENCODING \'UTF8\' TEMPLATE template0'
            )
            print("Created InterviewFlow (UTF8).")
    engine.dispose()


if __name__ == "__main__":
    main()
