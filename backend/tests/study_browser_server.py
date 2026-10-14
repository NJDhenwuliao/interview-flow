"""Test-only real API/PG/Worker server with an in-process model HTTP transport.

APP_DB_PORT must not be 5432; APP_DB_NAME must start with study_browser_.
The isolated cluster must already be migrated and its two runtime roles enabled.
No production route accepts a mock transport or local model address.
"""
from contextlib import asynccontextmanager
import json
import threading
import logging

from cryptography.fernet import Fernet
import httpx
from sqlalchemy import create_engine
import uvicorn

from backend.core.config import Settings
from backend.main import create_app
from backend.infrastructure.models.chat_gateway import ModelGateway, KeyVault
from backend.workers.extraction import process_one as extraction
from backend.workers.common import verify_worker
from backend.workers.answers import process_one as answer
from backend.modules.study.runtime import process_one as study
from backend.tests.test_extraction import RESULT as EXTRACTION
from backend.tests.test_answers import ANSWER
from backend.tests.test_study_database import RESULT as STUDY


def main():
    config = Settings.from_env()
    if config.db_port == 5432 or not config.db_name.startswith("study_browser_") or config.environment != "test":
        raise SystemExit("Only explicitly named isolated browser test databases are allowed")
    key = Fernet.generate_key().decode()
    from dataclasses import replace
    config = replace(config, model_encryption_key=key, redis_prefix="interviewflow:test:study-browser:rate",
                     allowed_origins=("http://127.0.0.1:5175", "http://127.0.0.1:8001"),
                     upload_root=".test-pg-study-final-20261004/uploads")
    unknown_questions = set()
    def transport(request):
        payload = json.loads(request.content)
        prompt = payload["messages"][0]["content"]
        if "StudyResult" in prompt:
            context = json.loads(payload["messages"][1]["content"])
            if "结果未知" in context["question"] and context["question"] not in unknown_questions:
                unknown_questions.add(context["question"])
                raise httpx.ReadTimeout("synthetic unknown outcome", request=request)
            response = {**STUDY, "mode": context["mode"],
                "sections": [{**STUDY["sections"][0], "body": "隔离级别控制并发事务之间的可见性，这是离线测试解释。",
                              "evidence": ["E1"] if context["mode"] == "grounded" else []}]}
        elif "AnswerResult" in prompt:
            response = ANSWER
        elif "ExtractionResult" in prompt:
            response = EXTRACTION
        else:
            raise RuntimeError("Unexpected test model purpose")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(response, ensure_ascii=False)}}], "usage": {"total_tokens": 30}})
    gateway = ModelGateway(KeyVault(key), httpx.MockTransport(transport))
    application = create_app(config)
    original_lifespan = application.router.lifespan_context
    engine = create_engine(config.database_url.set(username="interviewflow_worker"),
                           hide_parameters=True, pool_pre_ping=True)
    stopped = threading.Event()
    def work():
        while not stopped.is_set():
            try:
                for processor in (extraction, answer, study):
                    processor(engine, gateway)
            except Exception:
                logging.exception("Isolated worker failure")
                stopped.set()
            stopped.wait(.15)
    @asynccontextmanager
    async def lifespan(app):
        async with original_lifespan(app):
            app.state.gateway = gateway
            app.state.models.gateway = gateway
            verify_worker(engine)
            worker = threading.Thread(target=work, name="isolated-study-worker", daemon=True)
            worker.start()
            try:
                yield
            finally:
                stopped.set(); worker.join(timeout=15); engine.dispose()
    application.router.lifespan_context = lifespan
    uvicorn.run(application, host="127.0.0.1", port=8001, log_level="warning")


if __name__ == "__main__":
    main()
