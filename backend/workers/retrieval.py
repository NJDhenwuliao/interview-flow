"""python -m backend.retrieval_worker: previews first, then bounded indexing batches."""
import argparse
import json
import logging
import os
import time

from sqlalchemy import create_engine, text

from backend.core.config import Settings
from backend.infrastructure.models.embedding_gateway import EmbeddingGateway
from backend.core.errors import ApiError
from backend.workers.common import verify_worker
from backend.infrastructure.models.chat_gateway import KeyVault
from backend.modules.references.service import digest
from backend.modules.retrieval.service import rank_candidates
from backend.infrastructure.redis.task_signal import TaskSignal

logger = logging.getLogger("interviewflow.retrieval")


def process_one(engine, gateway):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        job = c.scalar(text("SELECT app.claim_preview()"))
        kind = "preview"
        if job is None:
            job = c.scalar(text("SELECT app.claim_embedding()"))
            kind = "embedding"
    if job is None:
        return False
    if job.get("skipped"):
        return True
    usage, error, result, hashed = {}, None, [], None
    try:
        if kind == "embedding":
            if job["items"]:
                result, usage = gateway.embed(job, [item["body"] for item in job["items"]])
        else:
            vector = None
            if job["strategy"] != "keyword":
                vectors, usage = gateway.embed(job, [job["title"]])
                vector = json.dumps(vectors[0])
            with engine.begin() as c:
                c.execute(text("SET LOCAL statement_timeout='10s'"))
                candidates = c.scalar(text("SELECT app.preview_candidates(:id,:lease,:vector)"),
                                      {"id": job["id"], "lease": job["lease_token"], "vector": vector})
            if candidates is None:
                raise ApiError(409, "DEPENDENCIES_CHANGED", "预览依赖已变更")
            evidence = rank_candidates(candidates, job["strategy"])
            # No full text in queue results: immutable chunk IDs reconstruct the preview.
            result = [{k: item[k] for k in ("chunk_id", "content_hash", "score")} for item in evidence]
            hashed = digest({"preview_id": job["id"], "strategy": job["strategy"], "evidence": result})
    except ApiError as exc:
        error = exc.code
        usage = getattr(exc, "usage", usage)
    except Exception:
        error = "RETRIEVAL_INTERNAL_ERROR"
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        params = {"id": job["id"], "lease": job["lease_token"], "result": json.dumps(result),
                  "usage": json.dumps(usage), "error": error, "hash": hashed}
        sql = ("SELECT app.finish_preview(:id,:lease,CAST(:result AS jsonb),:hash,CAST(:usage AS jsonb),:error)"
               if kind == "preview" else
               "SELECT app.finish_embedding(:id,:lease,CAST(:result AS jsonb),CAST(:usage AS jsonb),:error)")
        accepted = c.scalar(text(sql), params)
    logger.info("retrieval_finished kind=%s job=%s accepted=%s error=%s", kind, job["id"], accepted, error or "none")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process one preview or one indexing batch")
    args = parser.parse_args()
    config = Settings.from_env()
    password = os.getenv("WORKER_DB_PASSWORD")
    if not password:
        raise SystemExit("请设置独立 WORKER_DB_PASSWORD")
    # Keyword-only work needs no model key. Remote operations fail closed if absent.
    gateway = EmbeddingGateway(KeyVault(config.model_encryption_key))
    engine = create_engine(config.database_url.set(username="interviewflow_worker", password=password),
                           pool_pre_ping=True, hide_parameters=True)
    signal = TaskSignal(config, purpose="retrieval")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        verify_worker(engine)
        logger.info("retrieval_worker_ready")
        while True:
            try:
                worked = process_one(engine, gateway)
            except Exception:
                logger.error("retrieval_database_unavailable; no automatic model retry")
                if args.once:
                    raise SystemExit(1) from None
                worked = False
            if args.once:
                break
            if not worked:
                for _ in range(5):
                    if signal.pending():
                        break
                    time.sleep(1)
    except KeyboardInterrupt:
        logger.info("retrieval_worker_stopped")
    finally:
        signal.close()
        engine.dispose()


if __name__ == "__main__":
    main()
