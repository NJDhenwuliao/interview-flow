import json
from backend.modules.personalization.service import freeze
from sqlalchemy import text
from uuid import uuid5

from backend.modules.answers.schemas import PROMPT_VERSION, GeneralAnswerCreate
from backend.modules.library.service import get_question, EVIDENCE
from backend.core.errors import ApiError
from backend.modules.references.service import digest
from backend.modules.retrieval.service import preview
from backend.modules.sources.service import lock_workspace
from backend.modules.retrieval.previews import fixed_preview
from backend.modules.retrieval.schemas import FixedAnswerCreate

JOB_FIELDS = """id,question_id,status,row_version,created_at,updated_at,error_code,usage,
 provider,model,prompt_version,retrieval_version,attempts"""


class AnswerJobService:
    def __init__(self, db, notifier=None):
        self.db, self.notifier = db, notifier

    def create_batch(self, token, payload, key):
        """Each task commits independently; replay keeps exactly the same identity.

        No in-request model calls. Failed/unknown submissions are never retried
        automatically, and the whole batch retains the daily account budget.
        """
        result = []
        for item in payload.items:
            request_key = uuid5(key, str(item.question_id))
            try:
                job = self.create(token, item.question_id,
                                  GeneralAnswerCreate(question_version_id=item.question_version_id, consent=True), request_key)
                result.append({"question_id": item.question_id, "job_id": job["id"], "status": "queued"})
            except ApiError as exc:
                if exc.status == 401:
                    raise
                result.append({"question_id": item.question_id, "status": "rejected", "error_code": exc.code,
                               "message": exc.message})
        return {"items": result}

    def create(self, token, qid, payload, key):
        hashed = digest([qid, payload.model_dump(mode="json")])
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            previous = c.execute(text("""SELECT id,payload_hash,app.answer_job_visible(id) AS visible
              FROM app.answer_generation_jobs WHERE client_request_id=:key"""), {"key": key}).mappings().first()
            if previous:
                if previous["payload_hash"] != hashed:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同输入")
                if not previous["visible"]:
                    raise ApiError(410, "ANSWER_INPUT_REMOVED", "任务依赖已移除，不能重复创建")
                return {"id": previous["id"]}
            fixed = isinstance(payload, FixedAnswerCreate)
            general = isinstance(payload, GeneralAnswerCreate)
            if general:
                question = get_question(c, qid)
                if question["question_version_id"] != payload.question_version_id:
                    raise ApiError(409, "VERSION_CONFLICT", "题目已修改，请刷新后生成")
                inputs = {"question_id": qid, "question_version_id": question["question_version_id"],
                          "sources": [], "evidence": [], "retrieval_version": "general-v1",
                          "preview_hash": digest([str(qid), str(question["question_version_id"]), "general-v1"])}
            else:
                inputs = fixed_preview(c, payload.preview_id, require_ready=True) if fixed else preview(c, qid, payload)
            if str(inputs["question_id"]) != str(qid):
                raise ApiError(409, "PREVIEW_QUESTION_MISMATCH", "预览不属于当前题目")
            if not general and inputs["preview_hash"] != payload.preview_hash:
                raise ApiError(409, "PREVIEW_CHANGED", "题目或资料已变化，请重新预览并确认")
            if not general and not inputs["evidence"]:
                raise ApiError(422, "NO_EVIDENCE", "没有找到相关证据，不会调用模型")
            if general:
                config = c.execute(text("""SELECT * FROM app.model_configs
                  WHERE enabled AND deleted_at IS NULL AND purpose IN ('answer','chat')
                  ORDER BY (purpose='answer') DESC,is_default DESC,created_at,id LIMIT 1""")).mappings().first()
            else:
                config = c.execute(text("""SELECT * FROM app.model_configs
                  WHERE id=:id AND enabled AND deleted_at IS NULL AND purpose IN ('chat','answer')"""), {"id": payload.model_config_id}).mappings().first()
            if not config:
                raise ApiError(404, "MODEL_NOT_FOUND", "请先在设置中添加一个可用的答案或聊天模型")
            if fixed and config["row_version"] != payload.model_config_version:
                raise ApiError(409, "VERSION_CONFLICT", "答案模型配置已修改，请重新确认")
            if c.scalar(text("""SELECT id FROM app.answer_generation_jobs WHERE question_id=:q
              AND status IN ('queued','running')"""), {"q": qid}):
                raise ApiError(409, "ANSWER_JOB_EXISTS", "该题已有生成任务，请查看已有任务")
            budget = c.scalar(text("SELECT app.answer_budget()"))
            if budget["daily"] >= 30 or budget["active"] >= 20:
                raise ApiError(429, "ANSWER_BUDGET_LIMIT", "最多20个活动答案任务、24小时30次提交，失败和取消也计入")
            # Freeze a small source context, never the author's personal background
            # or complete interview transcript. Exact versions are checked at claim/publish.
            context = [dict(row) for row in c.execute(text("""SELECT occurrence_id,document_id,document_version_id,
              case_version_id,profile_version_id,COALESCE(classification_version,0) AS classification_version,
              left(source_title,160) AS source_title,left(company_raw,160) AS company_raw,
              left(role_raw,160) AS role_raw,left(company,160) AS company,left(role,160) AS role,
              employment,recruitment,question_origin,experience_rule,experience_min_months,experience_max_months
              FROM (""" + EVIDENCE + """) e WHERE question_id=:q ORDER BY occurrence_id LIMIT 3"""),
              {"q": qid}).mappings()]
            bundle_id, _ = freeze(c, 'answer', question['title'] if general else get_question(c, qid)['title'])
            jid = c.scalar(text("""INSERT INTO app.answer_generation_jobs
              (workspace_id,owner_user_id,question_id,question_version_id,model_config_id,config_version,
               provider,model,client_request_id,payload_hash,preview_hash,prompt_version,retrieval_version,retrieval_preview_id,answer_mode,interview_context,personalization_bundle_id)
              VALUES(:w,:u,:q,:v,:config,:cv,:provider,:model,:key,:hash,:preview,:prompt,:retrieval,:pid,:mode,CAST(:context AS jsonb),:bundle) RETURNING id"""),
              {"w": who["workspace_id"], "u": who["user_id"], "q": qid, "v": inputs["question_version_id"],
               "config": config["id"], "cv": config["row_version"], "provider": config["provider"], "model": config["model"],
               "key": key, "hash": hashed, "preview": inputs["preview_hash"], "prompt": "answer_general_v4" if general else PROMPT_VERSION,
               "retrieval": inputs["retrieval_version"], "pid": payload.preview_id if fixed else None,
               "mode": "general" if general else "grounded", "context": json.dumps(context, ensure_ascii=False, default=str), 'bundle': bundle_id})
            for source in inputs["sources"]:
                c.execute(text("""INSERT INTO app.answer_job_sources(workspace_id,job_id,document_id,document_version_id)
                  VALUES(:w,:j,:document_id,:document_version_id)"""), {**source, "w": who["workspace_id"], "j": jid})
            for i, item in enumerate(inputs["evidence"]):
                c.execute(text("""INSERT INTO app.answer_job_evidence
                  (workspace_id,job_id,chunk_id,document_version_id,label,ordinal,content_hash,score)
                  VALUES(:w,:j,:chunk_id,:document_version_id,:label,:n,:content_hash,:score)"""),
                  {**item, "w": who["workspace_id"], "j": jid, "n": i})
        if self.notifier:
            self.notifier.wake()
        return {"id": jid}

    def list(self, token, qid, page=1):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text("SELECT "+JOB_FIELDS+""" FROM app.answer_generation_jobs
              WHERE question_id=:q ORDER BY created_at DESC,id DESC LIMIT 21 OFFSET :offset"""),
              {"q": qid, "offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def batch_status(self, token, ids):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text('SELECT '+JOB_FIELDS+' FROM app.answer_generation_jobs WHERE id=ANY(:ids)'),
                             {'ids':ids}).mappings().all()
            return {'items':[dict(row) for row in rows]}

    def detail(self, token, jid):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text("SELECT "+JOB_FIELDS+""",app.answer_job_visible(id) AS dependencies_visible
              FROM app.answer_generation_jobs WHERE id=:id"""), {"id": jid}).mappings().first()
            if not row:
                raise ApiError(404, "ANSWER_JOB_NOT_FOUND", "任务不存在")
            result = dict(row)
            result["answer_id"] = c.scalar(text("""SELECT id FROM app.answer_versions
              WHERE generation_job_id=:id AND parent_version_id IS NULL"""), {"id": jid})
            return result

    def cancel(self, token, jid, expected):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            row = c.execute(text("SELECT status,row_version FROM app.answer_generation_jobs WHERE id=:id"),
                            {"id": jid}).mappings().first()
            if not row:
                raise ApiError(404, "ANSWER_JOB_NOT_FOUND", "任务不存在")
            if row["status"] == "cancelled":
                return {"status": "cancelled"}
            if row["row_version"] != expected or row["status"] not in ("queued", "running"):
                raise ApiError(409, "VERSION_CONFLICT", "任务已变化，请重新加载")
            c.execute(text("""UPDATE app.answer_generation_jobs SET status='cancelled',error_code='USER_CANCELLED'
              WHERE id=:id"""), {"id": jid})
            return {"status": "cancelled"}
