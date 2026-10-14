import hashlib
import json

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.extraction.schemas import PROMPT_VERSION, validate_evidence, question_count
from backend.modules.library.publication import publish
from backend.modules.sources.service import get_detail, lock_workspace, SourceService

JOB_FIELDS = """j.id,j.document_id,j.document_version_id,j.model_config_id,j.provider,j.model,
  j.status,j.row_version,j.created_at,j.updated_at,j.error_code,j.usage,j.prompt_version,
  j.schema_version,j.attempts,j.config_version,j.review_origin,
  (d.current_version_id IS DISTINCT FROM j.document_version_id) AS stale,
  v.title_snapshot AS source_title"""
JOB_FROM = """ FROM app.extraction_jobs j JOIN app.documents d ON d.id=j.document_id
  JOIN app.document_versions v ON v.id=j.document_version_id"""


class ExtractionService:
    def __init__(self, db, notifier=None):
        self.db = db
        self.notifier = notifier

    def create(self, token, document_id, payload, key):
        digest = hashlib.sha256(f"{document_id}:{payload.model_dump_json()}".encode()).hexdigest()
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            get_detail(c, document_id)
            previous = c.execute(text("""SELECT id,payload_hash FROM app.extraction_jobs
                WHERE client_request_id=:key"""), {"key": key}).mappings().first()
            if previous:
                if previous["payload_hash"] != digest:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同任务")
                return {"id": previous["id"]}
            source = c.execute(text("""SELECT current_version_id,row_version FROM app.documents
                WHERE id=:id FOR UPDATE"""), {"id": document_id}).mappings().one()
            if source["row_version"] != payload.source_row_version:
                raise ApiError(409, "VERSION_CONFLICT", "原文已修改，请重新加载后确认发送")
            config = c.execute(text("""SELECT * FROM app.model_configs WHERE id=:id AND enabled
                AND deleted_at IS NULL AND purpose='chat'"""), {"id": payload.model_config_id}).mappings().first()
            if not config:
                raise ApiError(404, "MODEL_NOT_FOUND", "请选择可用的模型配置")
            existing = c.scalar(text("""SELECT id FROM app.extraction_jobs WHERE document_version_id=:version
                AND status IN ('queued','running','awaiting_review','approved')"""), {"version": source["current_version_id"]})
            if existing:
                raise ApiError(409, "EXTRACTION_EXISTS", "此版本已有任务，请在任务列表中查看、审核或取消")
            budget = c.scalar(text("SELECT app.extraction_budget()"))
            if budget["active"] >= 5:
                raise ApiError(409, "QUEUE_LIMIT", "同时最多5个排队或运行中的任务")
            if budget["daily"] >= 30:
                raise ApiError(429, "DAILY_MODEL_LIMIT", "24小时内最多提交30次抽取，包含失败和取消任务")
            job_id = c.scalar(text("""INSERT INTO app.extraction_jobs
                (workspace_id,owner_user_id,document_id,document_version_id,model_config_id,config_version,
                 provider,model,client_request_id,payload_hash,prompt_version)
                VALUES (:workspace,:owner,:document,:version,:config,:config_version,:provider,:model,:key,:hash,:prompt)
                RETURNING id"""), {
                    "workspace": who["workspace_id"], "owner": who["user_id"], "document": document_id,
                    "version": source["current_version_id"], "config": config["id"], "config_version": config["row_version"],
                    "provider": config["provider"], "model": config["model"], "key": key, "hash": digest, "prompt": PROMPT_VERSION})
        if self.notifier:
            self.notifier.wake()  # Best effort, after commit; database polling reconciles lost signals.
        return {"id": job_id}

    def list(self, token, document_id=None, page=1):
        with self.db.authenticated(token) as (c, _):
            where = " WHERE j.document_id=:document" if document_id else ""
            rows = c.execute(text("SELECT " + JOB_FIELDS + JOB_FROM + where +
                " ORDER BY j.created_at DESC,j.id DESC LIMIT 21 OFFSET :offset"),
                {"document": document_id, "offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def detail(self, token, job_id):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text("SELECT " + JOB_FIELDS +
                ",j.model_result,j.draft_result,j.approved_result,v.raw_text" + JOB_FROM + " WHERE j.id=:id"),
                {"id": job_id}).mappings().first()
            if not row:
                raise ApiError(404, "EXTRACTION_NOT_FOUND", "任务不存在或来源已移除")
            return dict(row)

    def review(self, token, job_id, payload):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            # Stop automatic publishing before locking the extraction once a person
            # saves a review; the model result must never overwrite their draft.
            c.execute(text("""UPDATE app.image_imports SET status='needs_review'
              WHERE extraction_job_id=:id AND status='extracting' AND deleted_at IS NULL"""), {"id": job_id})
            job = c.execute(text("SELECT * FROM app.extraction_jobs WHERE id=:id FOR UPDATE"),
                            {"id": job_id}).mappings().first()
            if not job:
                raise ApiError(404, "EXTRACTION_NOT_FOUND", "任务不存在或来源已移除")
            result = payload.result.model_dump(mode="json")
            if job["status"] == "approved" and payload.action == "approve" and job["approved_result"] == result:
                return {"status": "approved"}  # Commit succeeded but previous response was lost.
            if job["status"] == "rejected" and payload.action == "reject":
                return {"status": "rejected"}
            if job["row_version"] != payload.row_version or job["status"] != "awaiting_review":
                raise ApiError(409, "VERSION_CONFLICT", "任务状态或草稿已变化，请保留草稿并重新加载")
            source = c.execute(text("""SELECT d.current_version_id,d.is_demo,v.raw_text FROM app.documents d
                JOIN app.document_versions v ON v.id=:version WHERE d.id=:id FOR UPDATE OF d"""),
                {"id": job["document_id"], "version": job["document_version_id"]}).mappings().one()
            if source["current_version_id"] != job["document_version_id"] and payload.action != "reject":
                raise ApiError(409, "SOURCE_STALE", "原文已产生新版本，此任务不能继续保存或入库")
            try:
                validate_evidence(payload.result, source["raw_text"])
            except ValueError as exc:
                raise ApiError(422, "INVALID_EVIDENCE", str(exc)) from None
            if payload.action == "approve" and (not payload.result.is_interview or not question_count(payload.result)):
                raise ApiError(422, "NO_QUESTIONS", "只有包含问题的面经才能确认入库；无关材料请选择拒绝")
            # Review history is append-only, including draft corrections.
            c.execute(text("""INSERT INTO app.review_decisions
                (workspace_id,extraction_job_id,reviewer_id,document_version_id,decision,before_snapshot,after_snapshot)
                VALUES (:workspace,:job,:owner,:version,:decision,CAST(:before AS jsonb),CAST(:after AS jsonb))"""), {
                    "workspace": who["workspace_id"], "job": job_id, "owner": who["user_id"],
                    "version": job["document_version_id"],
                    "decision": {"draft": "correct", "approve": "approve", "reject": "reject"}[payload.action],
                    "before": json.dumps(job["draft_result"], ensure_ascii=False), "after": json.dumps(result, ensure_ascii=False)})
            if payload.action == "approve":
                publish(c, job, payload.result, source["raw_text"], source["is_demo"])
                SourceService._bump(c, who)
            status = {"draft": "awaiting_review", "approve": "approved", "reject": "rejected"}[payload.action]
            c.execute(text("""UPDATE app.extraction_jobs SET draft_result=CAST(:result AS jsonb),status=:status,
                approved_result=CASE WHEN :status='approved' THEN CAST(:result AS jsonb) ELSE approved_result END,
                reviewed_at=CASE WHEN :status IN ('approved','rejected') THEN now() ELSE reviewed_at END WHERE id=:id"""),
                {"result": json.dumps(result, ensure_ascii=False), "status": status, "id": job_id})
            return {"status": status}

    def confirm_automatic(self, token, job_id, expected):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            job = c.execute(text("SELECT * FROM app.extraction_jobs WHERE id=:id FOR UPDATE"),
                            {"id": job_id}).mappings().first()
            if not job:
                raise ApiError(404, "EXTRACTION_NOT_FOUND", "整理任务不存在")
            if job["status"] != "approved":
                raise ApiError(409, "NOT_PUBLISHED", "只能核对已入库结果")
            if job["review_origin"] == "manual":
                return {"status": "approved"}
            if job["row_version"] != expected:
                raise ApiError(409, "VERSION_CONFLICT", "任务已变化，请刷新后核对")
            current = c.scalar(text("SELECT current_version_id FROM app.documents WHERE id=:id"),
                               {"id": job["document_id"]})
            if current != job["document_version_id"]:
                raise ApiError(409, "SOURCE_STALE", "原文已更正，请重新整理新版")
            c.execute(text("""INSERT INTO app.review_decisions(workspace_id,extraction_job_id,reviewer_id,
              document_version_id,decision,reason,after_snapshot,expected_row_version)
              VALUES(:w,:j,:u,:v,'approve','用户核对AI自动整理结果',CAST(:result AS jsonb),:expected)"""),
              {"w": who["workspace_id"], "j": job_id, "u": who["user_id"], "v": job["document_version_id"],
               "result": json.dumps(job["approved_result"], ensure_ascii=False), "expected": expected})
            c.execute(text("UPDATE app.extraction_jobs SET review_origin='manual',reviewed_at=now() WHERE id=:id"),
                      {"id": job_id})
            SourceService._bump(c, who)
            return {"status": "approved"}

    def cancel(self, token, job_id, expected):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            job = c.execute(text("SELECT status,row_version FROM app.extraction_jobs WHERE id=:id FOR UPDATE"),
                            {"id": job_id}).mappings().first()
            if not job:
                raise ApiError(404, "EXTRACTION_NOT_FOUND", "任务不存在")
            if job["status"] == "cancelled":
                return
            if job["row_version"] != expected or job["status"] not in ("queued", "running", "awaiting_review"):
                raise ApiError(409, "VERSION_CONFLICT", "任务状态已变化，请重新加载")
            c.execute(text("UPDATE app.extraction_jobs SET status='cancelled' WHERE id=:id"), {"id": job_id})

    def withdraw(self, token, job_id, payload):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            job = c.execute(text("SELECT * FROM app.extraction_jobs WHERE id=:id FOR UPDATE"),
                            {"id": job_id}).mappings().first()
            if not job:
                raise ApiError(404, "EXTRACTION_NOT_FOUND", "任务不存在或来源已移除")
            if job["status"] == "withdrawn" and job["withdrawal_reason"] == payload.reason:
                return {"status": "withdrawn"}
            if job["row_version"] != payload.row_version or job["status"] != "approved":
                raise ApiError(409, "VERSION_CONFLICT", "只有当前已发布的任务可以撤回")
            c.execute(text("""INSERT INTO app.review_decisions
              (workspace_id,extraction_job_id,reviewer_id,document_version_id,decision,reason,expected_row_version)
              VALUES(:w,:j,:u,:v,'request_changes',:reason,:version)"""), {
                "w": who["workspace_id"], "j": job_id, "u": who["user_id"],
                "v": job["document_version_id"], "reason": payload.reason, "version": payload.row_version})
            c.execute(text("UPDATE app.extraction_jobs SET status='withdrawn',withdrawal_reason=:reason WHERE id=:id"),
                      {"id": job_id, "reason": payload.reason})
            SourceService._bump(c, who, access=True)
            return {"status": "withdrawn"}

    def questions(self, token, page, search):
        # Compatibility for internal callers; one authoritative multi-source query.
        from backend.modules.library.schemas import LibraryFilter
        from backend.modules.library.service import LibraryService
        return LibraryService(self.db).list(token, LibraryFilter(page=page, search=search))
