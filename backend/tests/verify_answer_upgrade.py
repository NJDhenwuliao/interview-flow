"""Opt-in: upgrade the existing synthetic 0009 fixture on port 55440 only."""
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from backend.infrastructure.database.session import HEAD
from backend.infrastructure.database.migration_config import database_url


def main():
    if tuple(os.getenv(k) for k in ("INTERVIEWFLOW_UPGRADE_TEST", "PGHOST", "PGPORT", "PGDATABASE")) != (
            "1", "127.0.0.1", "55440", "InterviewFlowUpgrade"):
        raise SystemExit("Requires the exact disposable upgrade fixture environment")
    engine = create_engine(database_url(), hide_parameters=True)
    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    try:
        with engine.connect() as c:
            before = c.scalar(text("SELECT version_num FROM public.alembic_version"))
            if before != "0009_text_segment_guard":
                raise SystemExit("Requires pre-existing synthetic 0009 fixture, not an arbitrary database")
            hashes = c.execute(text("SELECT id,content_hash,raw_text FROM app.document_versions ORDER BY id")).all()
            assert hashes, "Old-data fixture must not be empty"
            counts = {t: c.scalar(text(f"SELECT count(*) FROM app.{t}")) for t in
                      ("questions", "occurrence_classifications", "extraction_jobs")}
        command.upgrade(cfg, "head")
        command.upgrade(cfg, "head")
        with engine.connect() as c:
            assert c.scalar(text("SELECT version_num FROM public.alembic_version")) == HEAD
            assert c.execute(text("SELECT id,content_hash,raw_text FROM app.document_versions ORDER BY id")).all() == hashes
            assert all(c.scalar(text(f"SELECT count(*) FROM app.{t}")) == n for t, n in counts.items())
            assert c.scalar(text("SELECT count(*) FROM app.answer_generation_jobs")) == 0
        print("PASS: synthetic 0009 -> head, old content/counts preserved, repeated upgrade")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
