"""Explicit disposable-cluster concurrency test; retains synthetic fixtures, no model IO."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from threading import Barrier
from uuid import uuid4

from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text

from backend.app_config import Settings
from backend.app_db import HEAD
from backend.db_config import database_url
from backend.extraction_schema import ModelInput, ExtractionCreate, ExtractionResult, ReviewInput
from backend.reference_schema import ReferenceInput, PreviewInput
from backend.answer_schema import AnswerCreate
from backend.library_schema import LibraryFilter
from backend.model_gateway import ModelGateway, KeyVault
from backend.schemas import RegisterInput, SourceCreate
from backend.services.auth import AuthService
from backend.services.sources import SourceService
from backend.services.models import ModelService
from backend.services.extractions import ExtractionService
from backend.services.library import LibraryService
from backend.services.references import ReferenceService
from backend.services.retrieval import RetrievalService
from backend.services.answer_jobs import AnswerJobService
from backend.tests.test_private_workspace import RollbackDatabase
from backend.tests.test_extraction import RESULT, SOURCE
from backend.tests.test_answers import ANSWER


def main():
    if tuple(os.getenv(k) for k in ("INTERVIEWFLOW_CONCURRENCY_TEST", "PGHOST", "PGPORT", "PGDATABASE")) != (
            "1", "127.0.0.1", "55441", "InterviewFlow"):
        raise SystemExit("Requires the disposable answer-test cluster on port 55441")
    engine = create_engine(database_url(), hide_parameters=True)
    try:
        with engine.begin() as c:
            assert c.scalar(text("SELECT version_num FROM public.alembic_version")) == HEAD
            assert c.scalar(text("SELECT count(*) FROM app.answer_generation_jobs WHERE status IN ('queued','running')")) == 0
            db = RollbackDatabase(c)
            _, token, _ = AuthService(db, Settings()).register(RegisterInput(email=f"{uuid4()}@example.test",
                display_name="合成并发夹具", password="synthetic test password"), None)
            src = SourceService(db).create(token, SourceCreate(title="并发测试面经", raw_text=SOURCE,
                authorization_ack=True, is_demo=True), uuid4())
            model = ModelService(db, ModelGateway(KeyVault(Fernet.generate_key().decode()))).save(
                token, ModelInput(name="离线替身", api_key="never-called-test-key"))
            extraction = ExtractionService(db)
            jid = extraction.create(token, src["id"], ExtractionCreate(model_config_id=model["id"],
                source_row_version=src["row_version"], consent=True), uuid4())["id"]
            claim = c.scalar(text("SELECT app.claim_extraction()"))
            c.scalar(text("SELECT app.finish_extraction(:id,:lease,CAST(:result AS jsonb),'{}',NULL)"),
                     {"id": jid, "lease": claim["lease_token"], "result": json.dumps(RESULT)})
            extraction.review(token, jid, ReviewInput(row_version=extraction.detail(token, jid)["row_version"],
                action="approve", result=ExtractionResult.model_validate(RESULT)))
            qid = next(q["id"] for q in LibraryService(db).list(token, LibraryFilter())["items"] if "事务" in q["title"])
            ref = ReferenceService(db).save(token, ReferenceInput(title="合成技术资料", raw_text="事务隔离测试资料",
                authorization_ack=True, license_note="自编", is_demo=True), uuid4())
            preview = RetrievalService(db).preview(token, qid, PreviewInput(reference_ids=[ref["id"]]))
            jid = AnswerJobService(db).create(token, qid, AnswerCreate(reference_ids=[ref["id"]],
                preview_hash=preview["preview_hash"], model_config_id=model["id"], consent=True), uuid4())["id"]
        barrier = Barrier(2, timeout=15)

        def claim_one():
            with engine.begin() as c:
                c.execute(text("SET LOCAL ROLE interviewflow_worker"))
                c.execute(text("SET LOCAL statement_timeout='10s'"))
                barrier.wait()
                return c.scalar(text("SELECT app.claim_answer()"))

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(claim_one) for _ in range(2)]
            results = [f.result(timeout=20) for f in futures]
        claims = [r for r in results if r]
        assert len(claims) == 1 and claims[0]["id"] == str(jid)
        with engine.begin() as c:
            c.execute(text("SET LOCAL ROLE interviewflow_worker"))
            params = {"id": jid, "lease": claims[0]["lease_token"], "result": json.dumps(ANSWER)}
            statement = text("SELECT app.finish_answer(:id,:lease,CAST(:result AS jsonb),'{}',NULL)")
            assert c.scalar(statement, params) is True
            assert c.scalar(statement, params) is False
        print("PASS: two independent worker connections, exactly one claim, replayed completion rejected; synthetic fixture retained")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
