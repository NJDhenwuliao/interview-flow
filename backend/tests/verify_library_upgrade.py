"""Explicit opt-in upgrade harness for a disposable cluster ONLY, no paid model.

Uses committed synthetic fixtures to verify 0007 -> head backfill. Run only with
PGHOST=127.0.0.1, PGPORT=55440, PGDATABASE=InterviewFlowUpgrade and
INTERVIEWFLOW_UPGRADE_TEST=1. Never runs via unittest discovery.
"""
import json
import os
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text

from backend.core.config import Settings
from backend.infrastructure.database.session import HEAD
from backend.infrastructure.database.migration_config import database_url
from backend.modules.extraction.schemas import ExtractionCreate, ExtractionResult, ReviewInput
from backend.modules.model_configs.schemas import ModelInput
from backend.modules.library.schemas import LibraryFilter
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway
from backend.modules.auth.schemas import RegisterInput
from backend.modules.sources.schemas import SourceCreate, SourceUpdate
from backend.modules.auth.service import AuthService
from backend.modules.extraction.service import ExtractionService
from backend.modules.library.service import LibraryService
from backend.modules.model_configs.service import ModelService
from backend.modules.sources.service import SourceService
from backend.tests.test_extraction import RESULT, SOURCE
from backend.tests.test_private_workspace import RollbackDatabase


def main():
    if (os.getenv("INTERVIEWFLOW_UPGRADE_TEST"), os.getenv("PGHOST"), os.getenv("PGPORT"), os.getenv("PGDATABASE")) != (
            "1", "127.0.0.1", "55440", "InterviewFlowUpgrade"):
        raise SystemExit("Refusing: this harness requires the exact disposable upgrade-test environment")
    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.upgrade(cfg, "0007_extraction")
    engine = create_engine(database_url(), hide_parameters=True)
    try:
        with engine.begin() as c:
            if c.scalar(text("SELECT count(*) FROM app.app_users")) != 0:
                raise SystemExit("Refusing to seed a nonempty database")
            # Reproduce short-lived 0007 requests while seeding this synthetic
            # fixture. 0009 separately fixes the generic-plan trigger regression.
            c.execute(text("SET LOCAL plan_cache_mode='force_custom_plan'"))
            db = RollbackDatabase(c)
            auth, sources = AuthService(db, Settings()), SourceService(db)
            _, token, _ = auth.register(RegisterInput(email="upgrade-fixture@example.test",
                display_name="合成升级测试", password="synthetic upgrade password"), None)
            models = ModelService(db, ModelGateway(KeyVault(Fernet.generate_key().decode())))
            model = models.save(token, ModelInput(name="从不调用的模型替身", api_key="offline-fixture-key"))
            jobs = ExtractionService(db)
            for state in ("active", "stale", "deleted"):
                source = sources.create(token, SourceCreate(title=state, raw_text=SOURCE,
                    authorization_ack=True, is_demo=True, allow_duplicate=True), uuid4())
                jid = jobs.create(token, source["id"], ExtractionCreate(consent=True,
                    model_config_id=model["id"], source_row_version=source["row_version"]), uuid4())["id"]
                claim = c.scalar(text("SELECT app.claim_extraction()"))
                c.scalar(text("SELECT app.finish_extraction(:id,:lease,CAST(:result AS jsonb),'{}',NULL)"),
                         {"id": jid, "lease": claim["lease_token"], "result": json.dumps(RESULT)})
                job = jobs.detail(token, jid)
                # Reproduce pre-0008 publication; only the newly added classification step is omitted.
                with patch("backend.modules.library.publication.initial_classification"):
                    jobs.review(token, jid, ReviewInput(row_version=job["row_version"], action="approve",
                                                       result=ExtractionResult.model_validate(RESULT)))
                if state == "stale":
                    sources.update(token, source["id"], SourceUpdate(title=state, raw_text=SOURCE+"更新",
                        row_version=source["row_version"]), uuid4())
                if state == "deleted":
                    sources.remove(token, source["id"], source["row_version"])
            hashes = c.execute(text("SELECT id,content_hash FROM app.document_versions ORDER BY id")).all()
        command.upgrade(cfg, "head")
        command.upgrade(cfg, "head")
        with engine.begin() as c:
            assert c.scalar(text("SELECT version_num FROM public.alembic_version")) == HEAD
            assert c.execute(text("SELECT id,content_hash FROM app.document_versions ORDER BY id")).all() == hashes
            assert c.scalar(text("SELECT count(*) FROM app.occurrence_classifications")) == 6
            library = LibraryService(RollbackDatabase(c))
            result = library.list(token, LibraryFilter())
            assert result["total"] == 2, "stale/deleted source questions must stay hidden"
            for q in result["items"]:
                assert library.detail(token, q["id"])["sources"][0]["company"] == "某公司"
        print("PASS: seeded 0007 -> head, classification backfill, hidden-source isolation, immutable hashes, repeated upgrade")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
