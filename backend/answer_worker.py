"""python -m backend.answer_worker: restricted, one model attempt per durable task."""
import argparse
import json
import logging
import os
from pathlib import Path
import time

from sqlalchemy import create_engine, text

from .answer_schema import AnswerResult, validate_citations
from .app_config import Settings
from .errors import ApiError
from .extraction_worker import verify_worker
from .model_gateway import KeyVault, ModelGateway
from .task_signal import TaskSignal
from .embedding_gateway import EmbeddingGateway
from .interview_runtime import process_one as process_interview

logger = logging.getLogger("interviewflow.answers")


def process_one(engine, gateway):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        job = c.scalar(text("SELECT app.claim_answer()"))
    if not job:
        return False
    if job.get("skipped"):
        return True
    result, usage, error = None, {}, None
    try:
        prompt = Path(__file__).with_name("prompts").joinpath("answer_v1.txt").read_text(encoding="utf-8")
        content, usage = gateway.call(job, [
            {"role": "system", "content": prompt+"\nJSON Schema:\n"+json.dumps(AnswerResult.model_json_schema(), ensure_ascii=False)},
            {"role": "user", "content": json.dumps({"question": job["title"], "evidence": job["evidence"]}, ensure_ascii=False)},
        ])
        answer = AnswerResult.model_validate_json(content)
        validate_citations(answer, {e["label"] for e in job["evidence"]})
        result = answer.model_dump(mode="json")
    except ApiError as exc:
        error = exc.code
        usage = getattr(exc, "usage", usage)
    except ValueError:
        error = "ANSWER_INVALID"
    except Exception:
        error = "ANSWER_INTERNAL_ERROR"
    # Do not rerun the paid call if persisting its result fails.
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        accepted = c.scalar(text("""SELECT app.finish_answer(:id,:lease,CAST(:result AS jsonb),
          CAST(:usage AS jsonb),:error)"""), {
            "id": job["id"], "lease": job["lease_token"],
            "result": json.dumps(result, ensure_ascii=False) if result is not None else None,
            "usage": json.dumps(usage), "error": error})
    logger.info("answer_finished job=%s accepted=%s error=%s", job["id"], accepted, error or "none")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    config = Settings.from_env()
    password = os.getenv("WORKER_DB_PASSWORD")
    if not password:
        raise SystemExit("请设置独立 WORKER_DB_PASSWORD")
    vault = KeyVault(config.model_encryption_key)
    vault.cipher()
    engine = create_engine(config.database_url.set(username="interviewflow_worker", password=password),
                           pool_pre_ping=True, hide_parameters=True)
    signal = TaskSignal(config, purpose="answer")
    interview_signal = TaskSignal(config, purpose="interview")
    gateway, embedding_gateway = ModelGateway(vault), EmbeddingGateway(vault)
    interview_first = False
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        verify_worker(engine)
        logger.info("answer_worker_ready")
        while True:
            try:
                # Alternate priorities. One interview activation has at most one
                # chat call, so a long session cannot monopolize answer generation.
                if interview_first:
                    worked = process_interview(engine, gateway, embedding_gateway) or process_one(engine, gateway)
                else:
                    worked = process_one(engine, gateway) or process_interview(engine, gateway, embedding_gateway)
                interview_first = not interview_first
            except Exception:
                logger.error("answer_database_unavailable; no automatic model retry")
                if args.once:
                    raise SystemExit(1) from None
                worked = False
            if args.once:
                break
            if not worked:
                for _ in range(5):
                    if signal.pending() or interview_signal.pending():
                        break
                    time.sleep(1)
    except KeyboardInterrupt:
        logger.info("answer_worker_stopped")
    finally:
        signal.close()
        interview_signal.close()
        engine.dispose()


if __name__ == "__main__":
    main()
