"""Private interview commands. Each mutation is a short CAS/idempotent transaction."""
import json
from uuid import UUID, uuid4

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.interviews.schemas import InterviewScope
from backend.modules.interviews.candidates import manifest
from backend.modules.references.service import digest
from backend.modules.sources.service import lock_workspace
from backend.modules.profile.service import profile_context
from backend.modules.personalization.service import freeze

PUBLIC = """id,mode,status,row_version,question_limit,followup_limit,call_count,retry_count,
 report_status,end_reason,error_code,blocked_stage,current_item_id,plan_hash,plan_origin,rubric_version,
 started_at,finished_at,created_at,updated_at,model_config_id,config_version,settings,policy_version"""


def chat_config(c, cid, version):
    config = c.execute(text("""SELECT id,name,model,base_url,row_version FROM app.model_configs
      WHERE id=:id AND enabled AND deleted_at IS NULL AND purpose='chat'"""), {"id": cid}).mappings().first()
    if not config or config["row_version"] != version:
        raise ApiError(409, "MODEL_CONFIG_CHANGED", "聊天配置已修改或停用，请重新选择并确认")
    return dict(config)


def embedding_config(c, payload):
    if payload.strategy == "keyword":
        return None
    row = c.execute(text("""SELECT id,row_version,embedding_space_id FROM app.embedding_configs
      WHERE id=:id AND enabled AND deleted_at IS NULL"""), {"id": payload.embedding_config_id}).mappings().first()
    if not row or row["row_version"] != payload.embedding_config_version:
        raise ApiError(409, "MODEL_CONFIG_CHANGED", "Embedding 配置不可用或已修改")
    return dict(row)


def session(c, sid, lock=False):
    row = c.execute(text(f"SELECT {PUBLIC} FROM app.interview_sessions WHERE id=:id"
                         + (" FOR UPDATE" if lock else "")), {"id": sid}).mappings().first()
    if not row:
        raise ApiError(404, "INTERVIEW_NOT_FOUND", "面试不存在或已删除")
    return dict(row)


def update(c, sid, changes):
    allowed = {"status", "paused_from", "error_code", "blocked_stage", "generation_epoch", "report_epoch",
               "retry_count", "consent_at", "finished_at", "end_reason", "current_item_id", "report_status",
               "model_config_id", "config_version", "deleted_at", "next_command_seq", "next_event_seq"}
    if not changes.keys() <= allowed:
        raise ValueError("Unknown interview change")
    c.execute(text("UPDATE app.interview_sessions SET "
                   + ",".join(f"{k}=:{k}" for k in changes) + " WHERE id=:id"), {**changes, "id": sid})


def enqueue(c, who, sid, stage="interview"):
    c.execute(text("""INSERT INTO app.interview_runs(workspace_id,session_id,stage)
      VALUES(:w,:s,:stage) ON CONFLICT(workspace_id,session_id,stage)
      DO UPDATE SET status='queued',lease_token=NULL,lease_until=NULL,error_code=NULL"""),
      {"w": who["workspace_id"], "s": sid, "stage": stage})


class InterviewService:
    def __init__(self, db, signal=None):
        self.db, self.signal = db, signal

    def _wake(self):
        if self.signal:
            self.signal.wake()

    def preview(self, token, payload):
        with self.db.authenticated(token) as (c, _):
            value = manifest(c, payload.scope, payload.reference_ids, payload.strategy, embedding_config(c, payload))
            return {"scope_hash": value["scope_hash"], "candidate_count": len(value["candidates"]),
                    "requested_count": len(payload.scope.question_ids) if payload.scope.question_ids else None,
                    "eligible_count": len(value["candidates"]),
                    "topics": sorted({t for q in value["candidates"] for t in q["topics"]}),
                    "missing_indexes": sum(x["index_id"] is None for x in value["references"])
                    if payload.strategy == "hybrid" else 0,
                    "reference_count": len(value["references"])}

    def create(self, token, payload, key):
        value = payload.model_dump(mode="json")
        if payload.scope.question_ids is None:
            value["scope"].pop("question_ids", None)
        hashed = digest(value)
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            prior = c.execute(text("""SELECT id,request_hash FROM app.interview_sessions
              WHERE client_request_id=:k"""), {"k": key}).mappings().first()
            if prior:
                if prior["request_hash"] != hashed:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "请求标识已用于其他设置")
                return self._detail(c, prior["id"])
            if c.scalar(text("SELECT count(*) FROM app.interview_sessions WHERE status NOT IN ('completed','cancelled')")) >= 10:
                raise ApiError(409, "INTERVIEW_LIMIT", "最多保存10场未完成面试，请先结束或删除旧会话")
            chat_config(c, payload.model_config_id, payload.model_config_version)
            frozen = manifest(c, payload.scope, payload.reference_ids, payload.strategy, embedding_config(c, payload))
            if frozen["scope_hash"] != payload.scope_hash:
                raise ApiError(409, "INPUT_VERSION_CHANGED", "题库或资料范围已变化，请重新预览")
            if len(frozen["candidates"]) < payload.question_limit:
                raise ApiError(422, "NOT_ENOUGH_QUESTIONS", "符合来源要求的题目不足，请减少主问题数或调整范围")
            if payload.strategy == "hybrid" and any(not r["index_id"] for r in frozen["references"]) and not payload.allow_keyword_fallback:
                raise ApiError(409, "INDEX_NOT_READY", "所选资料尚未全部建立同空间索引")
            bundle_id, _ = freeze(c, 'training', payload.target.role, grading=True)
            sid, profile, version = uuid4(), uuid4(), uuid4()
            c.execute(text("SET CONSTRAINTS ALL DEFERRED"))
            c.execute(text("""INSERT INTO app.target_profiles(id,workspace_id,owner_user_id,profile_kind,name,current_version_id)
              VALUES(:id,:w,:u,'session_target',:name,:v)"""), {
                "id": profile, "w": who["workspace_id"], "u": who["user_id"], "name": payload.target.role, "v": version})
            c.execute(text("""INSERT INTO app.target_profile_versions(id,workspace_id,profile_id,version_no,
              content_hash,created_by,company_raw,role_raw,employment_kind,description,origin_kind,extensions)
              VALUES(:id,:w,:p,1,:hash,:u,:company,:role,:employment,:description,'user_input',CAST(:target AS jsonb))"""), {
                "id": version, "w": who["workspace_id"], "p": profile, "u": who["user_id"], "hash": hashed,
                "company": payload.target.company, "role": payload.target.role, "employment": payload.target.employment,
                "description": payload.target.description, "target": payload.target.model_dump_json()})
            c.execute(text("""INSERT INTO app.interview_sessions(id,workspace_id,owner_user_id,target_profile_version_id,
              settings,mode,question_limit,followup_limit,model_config_id,config_version,embedding_config_id,
              embedding_config_version,client_request_id,request_hash,policy_version,rubric_version,learner_context,personalization_bundle_id)
              VALUES(:id,:w,:u,:v,CAST(:settings AS jsonb),:mode,:n,:f,:m,:mv,:e,:ev,:key,:hash,'training_policy_v1','training_rubric_v2',CAST(:learner AS jsonb),:bundle)"""), {
                "id": sid, "w": who["workspace_id"], "u": who["user_id"], "v": version,
                "settings": payload.model_dump_json(), "mode": payload.mode, "n": payload.question_limit,
                "f": payload.followup_limit, "m": payload.model_config_id, "mv": payload.model_config_version,
                "e": payload.embedding_config_id, "ev": payload.embedding_config_version, "key": key, "hash": hashed,
                "learner": '{}', 'bundle': bundle_id})
            for ordinal, candidate in enumerate(frozen["candidates"], 1):
                cid = uuid4()
                c.execute(text("""INSERT INTO app.interview_candidates(id,workspace_id,session_id,
                  question_id,question_version_id,ordinal) VALUES(:id,:w,:s,:q,:v,:n)"""), {
                    "id": cid, "w": who["workspace_id"], "s": sid, "q": candidate["question_id"],
                    "v": candidate["question_version_id"], "n": ordinal})
                for src in candidate["sources"]:
                    c.execute(text("""INSERT INTO app.interview_candidate_sources(workspace_id,session_id,candidate_id,
                      occurrence_id,document_id,document_version_id,classification_version,review_origin)
                      VALUES(:w,:s,:c,:occurrence_id,:document_id,:document_version_id,:classification_version,:review_origin)"""),
                      {**src, "w": who["workspace_id"], "s": sid, "c": cid})
            for ref in frozen["references"]:
                c.execute(text("""INSERT INTO app.interview_reference_sources(workspace_id,session_id,
                  document_id,document_version_id,index_id) VALUES(:w,:s,:document_id,:document_version_id,:index_id)"""),
                  {**ref, "w": who["workspace_id"], "s": sid})
            return self._detail(c, sid)

    def list(self, token, page=1):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text(f"""SELECT {PUBLIC} FROM app.interview_sessions
              ORDER BY created_at DESC,id DESC LIMIT 21 OFFSET :offset"""), {"offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "page": page, "has_more": len(rows)>20}

    def _detail(self, c, sid):
        value = session(c, sid)
        value["model_available"] = c.scalar(text("""SELECT EXISTS(SELECT 1 FROM app.model_configs
          WHERE id=:id AND row_version=:v AND enabled AND deleted_at IS NULL)"""),
          {"id": value["model_config_id"], "v": value["config_version"]})
        value["current_item"] = None
        if value["current_item_id"]:
            item = c.execute(text("""SELECT id,sequence_no,kind,parent_item_id,prompt_text,status,
              app.interview_item_visible(id) AS available FROM app.interview_items WHERE id=:id"""),
              {"id": value["current_item_id"]}).mappings().first()
            if item:
                value["current_item"] = dict(item)
                if not item["available"]:
                    value["current_item"]["prompt_text"] = ""
        base = 1 if value.get("policy_version") == "training_policy_v1" else 2
        value["maximum_chat_calls"] = base + value["question_limit"]*(1+value["followup_limit"]) + value["retry_count"]
        return value

    def detail(self, token, sid):
        with self.db.authenticated(token) as (c, _):
            return self._detail(c, sid)

    def plan(self, token, sid):
        with self.db.authenticated(token) as (c, _):
            value = session(c, sid)
            data = c.scalar(text("SELECT app.interview_api_manifest(:id)"), {"id": sid})
            output = []
            for item in sorted(data["plans"], key=lambda x: x["ordinal"]):
                row = {"ordinal": item["ordinal"], "depth": item["depth"], "state": item["state"]}
                if value["status"] != "cancelled":
                    candidate = next(x for x in data["candidates"] if x["id"] == item["candidate_id"])
                    if candidate["available"]:
                        title = c.execute(text("SELECT title,topic_labels FROM app.question_versions WHERE id=:v"),
                                          {"v": candidate["question_version_id"]}).mappings().first()
                        if title:
                            row.update(title)
                            row["reason"] = item["reason"]
                output.append(row)
            return {"items": output, "plan_hash": value["plan_hash"], "origin": value["plan_origin"]}

    def _command(self, c, who, s, key, kind, hashed, item=None, answer=None):
        cid = c.scalar(text("""INSERT INTO app.interview_commands(workspace_id,session_id,sequence_no,kind,
          item_id,answer_version_id,request_key,payload_hash) VALUES(:w,:s,:n,:kind,:item,:a,:key,:hash) RETURNING id"""), {
            "w": who["workspace_id"], "s": s["id"], "n": c.scalar(text("SELECT next_command_seq FROM app.interview_sessions WHERE id=:s"), {"s": s["id"]}),
            "kind": kind, "item": item, "a": answer, "key": key, "hash": hashed})
        c.execute(text("UPDATE app.interview_sessions SET next_command_seq=next_command_seq+1 WHERE id=:id"), {"id": s["id"]})
        c.execute(text("SELECT app.interview_command_event(:id)"), {"id": cid})

    def _begin(self, c, who, sid, payload, key, kind, item=None):
        lock_workspace(c, who)
        s = session(c, sid, True)
        hashed = digest([kind, str(item) if item else None, payload.model_dump(mode="json")])
        prior = c.execute(text("SELECT payload_hash FROM app.interview_commands WHERE session_id=:s AND request_key=:k"),
                          {"s": sid, "k": key}).mappings().first()
        if prior:
            if prior["payload_hash"] != hashed:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能提交不同操作")
            return s, hashed, True
        if s["row_version"] != payload.row_version:
            raise ApiError(409, "SESSION_STATE_CONFLICT", "会话已更新，请保留草稿并刷新后重试")
        return s, hashed, False

    def action(self, token, sid, kind, payload, key):
        with self.db.authenticated(token) as (c, who):
            s, hashed, replay = self._begin(c, who, sid, payload, key, kind)
            if replay:
                return self._detail(c, sid)
            allowed = {"prepare": {"draft"}, "confirm": {"awaiting_confirmation"},
                       "pause": {"preparing", "awaiting_confirmation", "waiting_user", "processing"},
                       "resume": {"paused"}, "finish": {"draft", "preparing", "awaiting_confirmation", "waiting_user", "processing", "paused", "blocked"},
                       "retry": {"blocked"}, "continue": {"blocked"}, "rebind": {"blocked", "paused", "completed"},
                       "report_retry": {"completed"}}
            if kind not in allowed or s["status"] not in allowed[kind]:
                raise ApiError(409, "SESSION_STATE_CONFLICT", "当前状态不支持此操作")
            changes = {}
            if kind == "prepare":
                if not payload.consent:
                    raise ApiError(422, "CONSENT_REQUIRED", "请确认本次面试内容外发和模型费用")
                chat_config(c, s["model_config_id"], s["config_version"])
                settings = s["settings"]
                current = manifest(c, InterviewScope.model_validate(settings["scope"]), settings["reference_ids"],
                                   settings["strategy"], embedding_config(c, type("Options", (), settings)()))
                if current["scope_hash"] != settings["scope_hash"]:
                    raise ApiError(409, "INPUT_VERSION_CHANGED", "题库或参考资料已变化，请重新创建会话")
                changes = {"status": "preparing", "consent_at": c.scalar(text("SELECT now()"))}
            elif kind == "confirm":
                if not payload.plan_hash or payload.plan_hash != s["plan_hash"]:
                    raise ApiError(409, "PLAN_CHANGED", "请重新查看并确认面试计划")
                changes = {"status": "processing"}
            elif kind == "pause":
                changes = {"status": "paused", "paused_from": s["status"],
                           "generation_epoch": c.scalar(text("SELECT generation_epoch+1 FROM app.interview_sessions WHERE id=:id"), {"id": sid})}
            elif kind == "resume":
                chat_config(c, s["model_config_id"], s["config_version"])
                changes = {"status": c.scalar(text("SELECT paused_from FROM app.interview_sessions WHERE id=:id"), {"id": sid}) or "processing"}
            elif kind == "finish":
                changes = {"status": "completed", "finished_at": c.scalar(text("SELECT now()")),
                           "end_reason": "user_finished", "current_item_id": None, "report_status": "queued",
                           "generation_epoch": c.scalar(text("SELECT generation_epoch+1 FROM app.interview_sessions WHERE id=:id"), {"id": sid})}
            elif kind in ("retry", "report_retry"):
                if not payload.consent or s["retry_count"] >= 2:
                    raise ApiError(409, "RETRY_CONSENT_REQUIRED", "主动重试需确认费用，每场最多两次")
                chat_config(c, s["model_config_id"], s["config_version"])
                if kind == "report_retry" and s["report_status"] != "failed":
                    raise ApiError(409, "SESSION_STATE_CONFLICT", "仅失败的复盘可以重试")
                changes = {"retry_count": s["retry_count"]+1, "error_code": None}
                if kind == "report_retry":
                    changes["report_status"] = "queued"
                else:
                    has_plan = c.scalar(text("SELECT EXISTS(SELECT 1 FROM app.interview_plan_items WHERE session_id=:s)"),
                                        {"s": sid})
                    changes["status"] = "processing" if has_plan else "preparing"
            elif kind == "continue":
                if s["blocked_stage"] != "evaluation" or not s["current_item_id"]:
                    raise ApiError(409, "SESSION_STATE_CONFLICT", "只能跳过失败的回答评价")
                changes = {"status": "processing", "error_code": "EVALUATION_SKIPPED"}
            elif kind == "rebind":
                if s["status"] == "completed" and s["report_status"] != "failed":
                    raise ApiError(409, "SESSION_STATE_CONFLICT", "已结束会话仅在复盘失败时允许更换汇总模型")
                if not payload.consent:
                    raise ApiError(422, "CONSENT_REQUIRED", "更换模型需重新确认外发与费用")
                chat_config(c, payload.model_config_id, payload.model_config_version)
                changes = {"model_config_id": payload.model_config_id, "config_version": payload.model_config_version}
            update(c, sid, changes)
            self._command(c, who, s, key, kind, hashed)
            if kind in ("pause", "finish"):
                c.execute(text("UPDATE app.interview_runs SET status='cancelled' WHERE session_id=:id AND stage='interview'"), {"id": sid})
            if kind not in ("pause", "rebind"):
                enqueue(c, who, sid, "report" if kind in ("finish", "report_retry") else "interview")
            result = self._detail(c, sid)
        self._wake()
        return result

    def answer(self, token, sid, iid, payload, key, skip=False):
        kind = "skip" if skip else "answer"
        with self.db.authenticated(token) as (c, who):
            s, hashed, replay = self._begin(c, who, sid, payload, key, kind, iid)
            if replay:
                return self._detail(c, sid)
            if s["status"] != "waiting_user" or str(s["current_item_id"]) != str(iid):
                raise ApiError(409, "ITEM_NOT_CURRENT", "此题已提交、已跳过或当前会话不接受回答")
            if not c.scalar(text("SELECT app.interview_item_visible(:id)"), {"id": iid}):
                raise ApiError(409, "INPUT_VERSION_CHANGED", "当前题目的来源已失效，请结束本次面试")
            aid, vid = uuid4(), uuid4()
            if not skip:
                c.execute(text("SET CONSTRAINTS ALL DEFERRED"))
                c.execute(text("""INSERT INTO app.interview_answers(id,workspace_id,session_id,item_id,owner_user_id,current_version_id)
                  VALUES(:id,:w,:s,:item,:u,:v)"""), {"id": aid, "w": who["workspace_id"], "s": sid,
                                                   "item": iid, "u": who["user_id"], "v": vid})
                c.execute(text("""INSERT INTO app.interview_answer_versions(id,workspace_id,session_id,answer_id,
                  body,submission_key,payload_hash) VALUES(:id,:w,:s,:a,:body,:key,:hash)"""), {
                    "id": vid, "w": who["workspace_id"], "s": sid, "a": aid, "body": payload.body, "key": key, "hash": hashed})
            # Only a narrow API function may change an item's status.
            c.execute(text("SELECT app.interview_submit_item(:s,:i,:skip)"), {"s": sid, "i": iid, "skip": skip})
            c.execute(text("DELETE FROM app.interview_answer_drafts WHERE item_id=:i"), {"i": iid})
            update(c, sid, {"status": "processing", "error_code": None})
            self._command(c, who, s, key, kind, hashed, iid, None if skip else vid)
            enqueue(c, who, sid)
            result = self._detail(c, sid)
        self._wake()
        return result

    def items(self, token, sid):
        with self.db.authenticated(token) as (c, _):
            session(c, sid)
            rows = c.execute(text("""SELECT i.id,i.sequence_no,i.kind,i.status,i.question_id,i.prompt_text,
              app.interview_item_visible(i.id) AS available,v.body,v.id AS answer_version_id,v.submission_key
              FROM app.interview_items i LEFT JOIN app.interview_answers a ON a.item_id=i.id
              LEFT JOIN app.interview_answer_versions v ON v.id=a.current_version_id
              WHERE i.session_id=:s ORDER BY i.sequence_no"""), {"s": sid}).mappings().all()
            result = []
            for row in rows:
                item = dict(row)
                if not item["available"]:
                    item["prompt_text"], item["question_id"] = "", None
                item["evaluations"] = [dict(r) for r in c.execute(text("""SELECT e.id,e.limitations,e.score_scale,
                  e.overall_score,e.overall_rationale,e.shortcomings,e.improved_answer,e.rubric_version,
                  COALESCE((SELECT jsonb_agg(to_jsonb(a)||jsonb_build_object(
                    'answer_evidence',COALESCE((SELECT jsonb_agg(jsonb_build_object('kind',z.kind,'char_start',z.char_start,
                      'char_end',z.char_end,'quote',z.quote)) FROM app.interview_assessment_evidence z WHERE z.assessment_id=a.id),'[]'),
                    'references',COALESCE((SELECT jsonb_agg(jsonb_build_object('label',x.label,'body',c.body,
                      'document_version_id',x.document_version_id)) FROM app.interview_assessment_references z
                      JOIN app.interview_evidence_chunks x ON x.id=z.evidence_id JOIN app.retrieval_chunks c ON c.id=x.chunk_id
                      WHERE z.assessment_id=a.id),'[]')))
                    FROM app.interview_assessments a WHERE a.evaluation_id=e.id),'[]') assessments
                  FROM app.interview_evaluations e WHERE e.item_id=:i"""), {"i": row["id"]}).mappings()]
                result.append(item)
            return {"items": result}

    def draft(self, token, sid, iid, payload=None, delete=False):
        with self.db.authenticated(token) as (c, who):
            s = session(c, sid, True)
            row = c.execute(text("""SELECT id,body,row_version FROM app.interview_answer_drafts
              WHERE item_id=:i AND session_id=:s AND expires_at>now()"""), {"i": iid, "s": sid}).mappings().first()
            if payload is None and not delete:
                return dict(row) if row else {"body": "", "row_version": 0}
            if str(s["current_item_id"]) != str(iid) or s["status"] not in ("waiting_user", "paused"):
                raise ApiError(409, "ITEM_NOT_CURRENT", "当前问题已变化，请保留本地草稿")
            if delete:
                c.execute(text("DELETE FROM app.interview_answer_drafts WHERE item_id=:i"), {"i": iid})
                return None
            if (row["row_version"] if row else 0) != payload.row_version:
                raise ApiError(409, "DRAFT_CONFLICT", "另一个页面已修改草稿，当前文字已保留，请手动合并")
            c.execute(text("""DELETE FROM app.interview_answer_drafts WHERE item_id=:i AND expires_at<=now()"""), {"i": iid})
            c.execute(text("""INSERT INTO app.interview_answer_drafts(workspace_id,session_id,item_id,body)
              VALUES(:w,:s,:i,:body) ON CONFLICT(workspace_id,session_id,item_id)
              DO UPDATE SET body=EXCLUDED.body,row_version=app.interview_answer_drafts.row_version+1,
                expires_at=now()+interval '7 days'"""),
              {"w": who["workspace_id"], "s": sid, "i": iid, "body": payload.body})
            return dict(c.execute(text("SELECT body,row_version FROM app.interview_answer_drafts WHERE item_id=:i"),
                                  {"i": iid}).mappings().one())

    def report(self, token, sid):
        with self.db.authenticated(token) as (c, _):
            s = session(c, sid)
            if s["status"] != "completed":
                raise ApiError(409, "REPORT_NOT_AVAILABLE", "结束面试后才能查看复盘")
            report = c.execute(text("SELECT id,summary,result,cutoff_at FROM app.interview_reports WHERE session_id=:s ORDER BY version_no DESC LIMIT 1"),
                               {"s": sid}).mappings().first()
            facts = c.execute(text("""SELECT count(*) AS asked,count(*) FILTER(WHERE kind='main') AS main_questions,
              count(*) FILTER(WHERE kind='follow_up') AS followups,count(*) FILTER(WHERE status='skipped') AS skipped,
              (SELECT count(*) FROM app.interview_answers WHERE session_id=:s) AS answered
              FROM app.interview_items WHERE session_id=:s"""), {"s": sid}).mappings().one()
            return {"status": s["report_status"], "error_code": s["error_code"], "facts": dict(facts),
                    "report": dict(report) if report else None,
                    "usage": c.scalar(text("SELECT app.interview_api_usage(:s)"), {"s": sid})}

    def events(self, token, sid, after):
        with self.db.authenticated(token) as (c, _):
            session(c, sid)
            return {"items": [dict(r) for r in c.execute(text("""SELECT sequence_no,event_kind,created_at
              FROM app.interview_events WHERE session_id=:s AND sequence_no>:n ORDER BY sequence_no LIMIT 100"""),
              {"s": sid, "n": after}).mappings()]}

    def remove(self, token, sid, version):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            s = session(c, sid, True)
            if s["row_version"] != version:
                raise ApiError(409, "SESSION_STATE_CONFLICT", "会话已更新，请刷新再删除")
            if not c.scalar(text("SELECT app.interview_remove(:s,:v)"), {"s": sid, "v": version}):
                raise ApiError(409, "SESSION_STATE_CONFLICT", "会话已更新，请刷新再删除")
        self._wake()
