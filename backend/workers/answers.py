"""python -m backend.answer_worker: restricted, one model attempt per durable task."""
import argparse
import json
import logging
import os
from backend.core.paths import PROMPTS_ROOT
import time

from sqlalchemy import create_engine, text

from backend.modules.answers.schemas import AnswerResult, validate_citations
from backend.core.config import Settings
from backend.core.errors import ApiError
from backend.workers.common import verify_worker
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway, MAX_OUTPUT_TOKENS
from backend.infrastructure.redis.task_signal import TaskSignal
from backend.infrastructure.models.embedding_gateway import EmbeddingGateway
from backend.modules.interviews.runtime import process_one as process_interview
from backend.modules.study.runtime import process_one as process_study
from backend.workers.concurrent import run_lanes
from backend.workers.resume import process_one as process_resume
from backend.infrastructure.storage.images import LocalImageStorage
from backend.workers.coaching import process_one as process_coaching
from backend.modules.personalization.service import INSTRUCTION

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
        general = job.get("answer_mode") == "general"
        evidence = job.get("evidence") or []
        prompt_name = job.get("prompt_version") or ("answer_general_v1" if general else "answer_v1")
        if prompt_name not in {"answer_v1", "answer_general_v1", "answer_v2", "answer_general_v2", "answer_v3", "answer_general_v3", "answer_v4", "answer_general_v4"}:
            raise ValueError("Unknown answer prompt")
        prompt = PROMPTS_ROOT.joinpath(prompt_name+".txt").read_text(encoding="utf-8")
        content, usage = gateway.call(job, [
            {"role": "system", "content": prompt+INSTRUCTION+"\nJSON Schema:\n"+json.dumps(AnswerResult.model_json_schema(), ensure_ascii=False)},
            {"role": "user", "content": json.dumps({"question": job["title"], "evidence": evidence,
                "interview_context": job.get("interview_context") or [], "personalization": job.get("personalization") or {}}, ensure_ascii=False)},
        ], max_output_tokens=MAX_OUTPUT_TOKENS, timeout_seconds=150)
        answer = AnswerResult.model_validate_json(content, context={"general": general})
        validate_citations(answer, {e["label"] for e in evidence}, general=general)
        if general:
            answer.limitations = ("通用参考答案，未经外部资料核验。" + answer.limitations)[:2000]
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
    parser.add_argument("--answer-concurrency", type=int, choices=range(1,5), default=2,
                        help="Parallel reference-answer lanes (1–4), plus one assistant and one training lane")
    parser.add_argument("--review-concurrency", type=int, choices=range(1,5), default=3,
                        help="Parallel mock review lanes (1–4); learning, memory and live interview have independent lanes")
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
    study_signal = TaskSignal(config, purpose="study")
    priority = 0
    storage = LocalImageStorage(config.upload_root)
    processors = (lambda: process_resume(engine, gateway, storage) or process_one(engine, gateway),
                  lambda: process_interview(engine, gateway, embedding_gateway),
                  lambda: process_study(engine, gateway),
                  lambda: process_coaching(engine, gateway, 'live'),
                  lambda: process_coaching(engine, gateway, 'review'),
                  lambda: process_coaching(engine, gateway, 'learning'),
                  lambda: process_coaching(engine, gateway, 'memory'),
                  lambda: process_coaching(engine, gateway, 'practice'))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        verify_worker(engine)
        logger.info("answer_worker_ready")
        if not args.once:
            def wait_for_hint():
                if not (signal.pending() or interview_signal.pending() or study_signal.pending()):
                    time.sleep(0.5)
            run_lanes([processors[0]] * args.answer_concurrency + list(processors[1:4])
                      + [processors[4]] * args.review_concurrency + list(processors[5:]), wait_for_hint)
            return
        while True:
            try:
                worked = False
                for offset in range(len(processors)):
                    index = (priority + offset) % len(processors)
                    if processors[index]():
                        worked = True
                        priority = (index + 1) % len(processors)
                        break
            except Exception:
                logger.error("answer_database_unavailable; no automatic model retry")
                if args.once:
                    raise SystemExit(1) from None
                worked = False
            if args.once:
                break
            if not worked:
                for _ in range(5):
                    if signal.pending() or interview_signal.pending() or study_signal.pending():
                        break
                    time.sleep(1)
    except KeyboardInterrupt:
        logger.info("answer_worker_stopped")
    finally:
        signal.close()
        interview_signal.close()
        study_signal.close()
        engine.dispose()


if __name__ == "__main__":
    main()
