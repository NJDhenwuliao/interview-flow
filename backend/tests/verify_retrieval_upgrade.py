"""Explicit 0012 -> current head verification, synthetic upgrade cluster only."""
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
        raise SystemExit("Requires disposable synthetic upgrade cluster 55440")
    engine = create_engine(database_url(), hide_parameters=True)
    try:
        with engine.connect() as c:
            if c.scalar(text("SELECT version_num FROM public.alembic_version")) != "0012_answer_guards":
                raise SystemExit("Requires original 0012 synthetic fixture; do not downgrade to rerun")
            originals = c.execute(text("SELECT id,content_hash,raw_text FROM app.document_versions ORDER BY id")).all()
            assert originals
            counts = {table: c.scalar(text(f"SELECT count(*) FROM app.{table}")) for table in (
                "questions", "extraction_jobs", "occurrence_classifications", "answer_versions", "model_configs")}
        cfg = Config(str(Path(__file__).parents[1]/"alembic.ini"))
        command.upgrade(cfg, "head")
        command.upgrade(cfg, "head")
        with engine.connect() as c:
            assert c.scalar(text("SELECT version_num FROM public.alembic_version")) == HEAD
            assert c.execute(text("SELECT id,content_hash,raw_text FROM app.document_versions ORDER BY id")).all() == originals
            for table, count in counts.items():
                assert c.scalar(text(f"SELECT count(*) FROM app.{table}")) == count
        print("PASS: synthetic0012 -> head; originals and counts preserved; repeated upgrade")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
