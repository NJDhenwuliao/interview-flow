"""Two real connections competing for an embedding batch and a preview; no network."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from threading import Barrier
from uuid import uuid4

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text

from backend.core.config import Settings
from backend.infrastructure.database.session import HEAD
from backend.infrastructure.database.migration_config import database_url
from backend.infrastructure.models.embedding_gateway import EmbeddingGateway
from backend.modules.model_configs.embedding_schemas import EmbeddingConfigInput
from backend.modules.retrieval.embedding_schemas import EmbeddingJobCreate
from backend.modules.model_configs.schemas import ModelInput
from backend.modules.extraction.schemas import ExtractionCreate, ExtractionResult, ReviewInput
from backend.modules.library.schemas import LibraryFilter
from backend.infrastructure.models.chat_gateway import ModelGateway, KeyVault
from backend.modules.references.schemas import ReferenceInput
from backend.modules.retrieval.schemas import RetrievalPreviewCreate
from backend.modules.auth.schemas import RegisterInput
from backend.modules.sources.schemas import SourceCreate
from backend.modules.auth.service import AuthService
from backend.modules.model_configs.embedding_service import EmbeddingConfigService
from backend.modules.retrieval.embedding_jobs import EmbeddingJobService
from backend.modules.extraction.service import ExtractionService
from backend.modules.library.service import LibraryService
from backend.modules.model_configs.service import ModelService
from backend.modules.references.service import ReferenceService, digest
from backend.modules.retrieval.service import rank_candidates
from backend.modules.retrieval.previews import RetrievalPreviewService
from backend.modules.sources.service import SourceService
from backend.tests.test_private_workspace import RollbackDatabase
from backend.tests.test_extraction import RESULT, SOURCE


def compete(engine, function, expected):
    barrier = Barrier(2, timeout=15)

    def claim():
        with engine.begin() as c:
            c.execute(text("SET LOCAL ROLE interviewflow_worker"))
            c.execute(text("SET LOCAL statement_timeout='10s'"))
            barrier.wait()
            return c.scalar(text(f"SELECT app.{function}()"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(claim) for _ in range(2)]
        results = [f.result(timeout=20) for f in futures]
    claims = [r for r in results if r]
    assert len(claims) == 1 and claims[0]["id"] == str(expected)
    return claims[0]


def main():
    if tuple(os.getenv(k) for k in ("INTERVIEWFLOW_CONCURRENCY_TEST", "PGHOST", "PGPORT", "PGDATABASE")) != (
            "1", "127.0.0.1", "55441", "InterviewFlow"):
        raise SystemExit("Requires disposable test cluster55441; synthetic fixtures will be retained")
    engine = create_engine(database_url(), hide_parameters=True)
    try:
        with engine.begin() as c:
            assert c.scalar(text("SELECT version_num FROM public.alembic_version")) == HEAD
            for table in ("extraction_jobs", "embedding_jobs", "retrieval_previews"):
                assert c.scalar(text(f"SELECT count(*) FROM app.{table} WHERE status IN ('queued','running')")) == 0
            db = RollbackDatabase(c)
            _, token, _ = AuthService(db, Settings()).register(RegisterInput(email=f"{uuid4()}@example.test",
                display_name="合成检索并发夹具", password="synthetic test password"), None)
            vault = KeyVault(Fernet.generate_key().decode())
            model = ModelService(db, ModelGateway(vault)).save(token, ModelInput(name="离线替身", api_key="offline-test-key"))
            source = SourceService(db).create(token, SourceCreate(title="并发测试", raw_text=SOURCE, is_demo=True,
                authorization_ack=True), uuid4())
            extraction = ExtractionService(db)
            xid = extraction.create(token, source["id"], ExtractionCreate(model_config_id=model["id"],
                source_row_version=source["row_version"], consent=True), uuid4())["id"]
            x = c.scalar(text("SELECT app.claim_extraction()"))
            c.scalar(text("SELECT app.finish_extraction(:id,:lease,CAST(:r AS jsonb),'{}',NULL)"),
                     {"id": xid, "lease": x["lease_token"], "r": json.dumps(RESULT)})
            extraction.review(token, xid, ReviewInput(action="approve", row_version=extraction.detail(token, xid)["row_version"],
                result=ExtractionResult.model_validate(RESULT)))
            qid = next(q["id"] for q in LibraryService(db).list(token, LibraryFilter())["items"] if "事务" in q["title"])
            ref = ReferenceService(db).save(token, ReferenceInput(title="并发参考", raw_text="事务隔离的合成并发资料",
                license_note="自编", authorization_ack=True, is_demo=True), uuid4())
            config = EmbeddingConfigService(db, EmbeddingGateway(vault)).save(token,
                EmbeddingConfigInput(name="离线索引替身", api_key="offline-embedding-key"))
            jid = EmbeddingJobService(db).create(token, ref["id"], EmbeddingJobCreate(
                embedding_config_id=config["id"], config_version=1, source_row_version=ref["row_version"], consent=True), uuid4())["id"]
        claim = compete(engine, "claim_embedding", jid)
        with engine.begin() as c:
            c.execute(text("SET LOCAL ROLE interviewflow_worker"))
            stmt = text("SELECT app.finish_embedding(:id,:lease,CAST(:v AS jsonb),'{}',NULL)")
            params = {"id": jid, "lease": claim["lease_token"], "v": json.dumps([[1.0]+[0.0]*1023]*len(claim["items"]))}
            assert c.scalar(stmt, params) is True
            assert c.scalar(stmt, params) is False
        with engine.begin() as c:
            pid = RetrievalPreviewService(RollbackDatabase(c)).create(token, qid,
                RetrievalPreviewCreate(reference_ids=[ref["id"]]), uuid4())["id"]
        claim = compete(engine, "claim_preview", pid)
        with engine.begin() as c:
            c.execute(text("SET LOCAL ROLE interviewflow_worker"))
            candidates = c.scalar(text("SELECT app.preview_candidates(:id,:lease,NULL)"), {"id": pid, "lease": claim["lease_token"]})
            result = [{k: r[k] for k in ("chunk_id", "content_hash", "score")} for r in rank_candidates(candidates, "keyword")]
            stmt = text("SELECT app.finish_preview(:id,:lease,CAST(:r AS jsonb),:hash,'{}',NULL)")
            params = {"id": pid, "lease": claim["lease_token"], "r": json.dumps(result), "hash": digest(result)}
            assert c.scalar(stmt, params) is True
            assert c.scalar(stmt, params) is False
        print("PASS: independent connections each claim batch/preview once, duplicate completion refused; fixtures retained")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
