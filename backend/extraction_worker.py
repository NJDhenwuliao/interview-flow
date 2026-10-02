"""Run with python -m backend.extraction_worker; never run services as scripts."""

import argparse
import json
import logging
import os
import time

from sqlalchemy import create_engine, text

from .app_config import Settings
from .app_db import HEAD
from .errors import ApiError
from .model_gateway import KeyVault, ModelGateway
from .task_signal import TaskSignal

logger = logging.getLogger("interviewflow.worker")


def verify_worker(engine):
    with engine.connect() as c:
        role = c.execute(text("""SELECT current_user AS name,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,
          EXISTS(SELECT 1 FROM pg_auth_members WHERE member=r.oid) AS inherited,
          EXISTS(SELECT 1 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
            WHERE n.nspname='app' AND t.relowner=r.oid) AS owns_tables
          FROM pg_roles r WHERE rolname=current_user""")).mappings().one()
        if role["name"] != "interviewflow_worker" or any(role[k] for k in (
                "rolsuper", "rolbypassrls", "rolcreatedb", "rolcreaterole", "inherited", "owns_tables")):
            raise RuntimeError("Worker requires the restricted interviewflow_worker role")
        if c.scalar(text("SELECT version_num FROM public.alembic_version")) != HEAD:
            raise RuntimeError("Apply pending migrations first")


def process_one(engine, gateway):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        job = c.scalar(text("SELECT app.claim_extraction()"))
    if not job:
        return False
    if job.get("skipped"):
        return True
    result, usage, error = None, {}, None
    try:
        extracted, usage = gateway.extract(job, job["raw_text"])
        result = extracted.model_dump(mode="json")
    except ApiError as exc:
        error = exc.code
        usage = getattr(exc, "usage", {})
    except Exception:
        # Do not log exception text, requests, credentials or source content.
        error = "EXTRACTION_INTERNAL_ERROR"
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        c.scalar(text("""SELECT app.finish_extraction(:id,:lease,CAST(:result AS jsonb),
          CAST(:usage AS jsonb),:error)"""), {
            "id": job["id"], "lease": job["lease_token"],
            "result": json.dumps(result, ensure_ascii=False) if result is not None else None,
            "usage": json.dumps(usage), "error": error})
    logger.info("extraction_finished job=%s outcome=%s", job["id"], error or "review")
    return True


def process_image(engine, gateway, storage):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        job = c.scalar(text("SELECT app.claim_image_recognition()"))
    if not job:
        return False
    if job.get("skipped"):
        return True
    result, usage, error = None, {}, None
    try:
        recognized, usage = gateway.transcribe(job, storage.tiles(job["display_key"]))
        result = recognized.model_dump(mode="json")
    except ApiError as exc:
        error, usage = exc.code, getattr(exc, "usage", {})
    except Exception:
        error = "RECOGNITION_INTERNAL_ERROR"
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        c.scalar(text("""SELECT app.finish_image_recognition(:id,:lease,CAST(:result AS jsonb),
          CAST(:usage AS jsonb),:error)"""), {
            "id": job["id"], "lease": job["lease_token"],
            "result": json.dumps(result, ensure_ascii=False) if result is not None else None,
            "usage": json.dumps(usage), "error": error})
    logger.info("image_recognition_finished item=%s outcome=%s", job["id"], error or "success")
    return True


def clean_images(engine, storage):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        assets = c.scalar(text("SELECT app.image_cleanup_batch()"))
    for asset in assets:
        try:
            storage.remove(asset["object_key"])
            storage.remove(asset["display_key"])
            with engine.begin() as c:
                c.execute(text("SELECT app.finish_image_cleanup(:id)"), {"id": asset["id"]})
        except Exception:
            logger.error("image_cleanup_pending asset=%s", asset["id"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process at most one queued job and exit")
    args = parser.parse_args()
    config = Settings.from_env()
    password = os.getenv("WORKER_DB_PASSWORD")
    if not password:
        raise SystemExit("请设置 WORKER_DB_PASSWORD；Worker 不使用 postgres 或 API 运行角色")
    vault = KeyVault(config.model_encryption_key)
    vault.cipher()  # Refuse to claim paid work with a missing/invalid server encryption key.
    engine = create_engine(config.database_url.set(username="interviewflow_worker", password=password),
                           pool_pre_ping=True, hide_parameters=True)
    signal = TaskSignal(config)
    from .image_storage import LocalImageStorage
    storage = LocalImageStorage(config.upload_root)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        verify_worker(engine)
        logger.info("worker_ready")
        last_cleanup = 0.0
        while True:
            try:
                if time.monotonic() - last_cleanup > 60:
                    clean_images(engine, storage)
                    last_cleanup = time.monotonic()
                gateway = ModelGateway(vault)
                with engine.begin() as c:
                    c.execute(text("SET LOCAL statement_timeout='10s'"))
                    worked = c.scalar(text("SELECT app.publish_next_image_extraction()"))
                worked = worked or process_one(engine, gateway) or process_image(engine, gateway, storage)
            except Exception:
                logger.error("worker_database_unavailable; running leases will expire without automatic model retry")
                if args.once:
                    raise SystemExit(1) from None
                worked = False
            if args.once:
                break
            if not worked:
                # Poll hints briefly; always reconcile PostgreSQL within five seconds.
                for _ in range(5):
                    if signal.pending():
                        break
                    time.sleep(1)
    except KeyboardInterrupt:
        logger.info("worker_stopped")
    finally:
        signal.close()
        engine.dispose()


if __name__ == "__main__":
    main()
