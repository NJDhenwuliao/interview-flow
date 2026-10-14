"""Connection settings without storing or logging credentials."""

import os

from sqlalchemy import URL


def database_url(database: str | None = None) -> URL:
    return URL.create(
        "postgresql+psycopg",
        username=os.environ.get("PGUSER", "postgres"),
        password=os.environ.get("PGPASSWORD"),
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5432")),
        database=database or os.environ.get("PGDATABASE", "InterviewFlow"),
        query={"connect_timeout": "5"},
    )
