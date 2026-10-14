"""A bounded study activation; paid calls never repeat after an uncertain outcome."""
import json
import logging
from backend.core.paths import PROMPTS_ROOT

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.study.schemas import StudyResult

logger = logging.getLogger("interviewflow.study")


def process_one(engine, gateway):
    with engine.begin() as c:
        c.execute(text("SET LOCAL statement_timeout='10s'"))
        c.execute(text("SELECT app.study_sweep()"))
        job = c.scalar(text("SELECT app.claim_study()"))
    if not job:
        return False
    if job.get("skipped"):
        return True
    if job.get("publish_only"):
        with engine.begin() as c:
            c.execute(text("SELECT app.publish_study(:id)"), {"id": job["id"]})
        return True
    with engine.begin() as c:
        request = c.scalar(text("SELECT app.mark_study_started(:id,:lease)"),
                           {"id": job["id"], "lease": job["lease_token"]})
    if not request:
        return True
    result, usage, error = None, {}, None
    try:
        prompt = PROMPTS_ROOT.joinpath("study_v1.txt").read_text(encoding="utf-8")
        content, usage = gateway.call(request, [
            {"role": "system", "content": prompt + "\nJSON Schema:\n" + json.dumps(StudyResult.model_json_schema(), ensure_ascii=False)},
            {"role": "user", "content": json.dumps(request["context"], ensure_ascii=False)},
        ], max_output_tokens=2000)
        response = StudyResult.model_validate_json(content)
        response.validate_evidence(request["mode"], {e["label"] for e in request["context"]["evidence"]})
        result = response.model_dump(mode="json")
    except ApiError as exc:
        error, usage = exc.code, getattr(exc, "usage", usage)
    except ValueError:
        error = "STUDY_INVALID"
    except Exception:
        error = "STUDY_INTERNAL_ERROR"
    # Result persistence and publication are separate recoverable transactions.
    with engine.begin() as c:
        accepted = c.scalar(text("SELECT app.finish_study(:id,:lease,CAST(:r AS jsonb),CAST(:u AS jsonb),:e)"), {
            "id": job["id"], "lease": job["lease_token"],
            "r": json.dumps(result, ensure_ascii=False) if result is not None else None,
            "u": json.dumps(usage), "e": error,
        })
    if accepted and result is not None:
        with engine.begin() as c:
            c.execute(text("SELECT app.publish_study(:id)"), {"id": job["id"]})
    logger.info("study_finished job=%s accepted=%s error=%s", job["id"], accepted, error or "none")
    return True
