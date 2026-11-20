"""Authenticated study queries; model input and evidence are built on the server."""
import json
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from backend.core.errors import ApiError
from backend.modules.references.chunking import tokens, TOKENIZER_VERSION
from backend.modules.references.service import digest, reference_detail
from backend.modules.sources.service import lock_workspace
from backend.modules.personalization.service import freeze

ERRORS = {
    "AUTH_REQUIRED": (401, "请先登录"),
    "RESOURCE_NOT_FOUND": (404, "讨论或记录不存在"),
    "QUESTION_UNAVAILABLE": (410, "题目来源已不可用"),
    "SOURCE_UNAVAILABLE": (410, "讨论的来源已不可用"),
    "SELECTION_INVALID": (422, "选段已变化或跨越段落，请重新选择"),
    "VERSION_CONFLICT": (409, "记录已更新，草稿保留，请刷新状态"),
    "CONTEXT_CHANGED": (409, "题目或资料已变化，请重新查看发送内容"),
    "PREVIEW_EXPIRED": (409, "发送预览已过期，请重新准备"),
    "THREAD_BUSY": (409, "本讨论还有任务正在处理"),
    "THREAD_LIMIT": (409, "讨论轮数或数量已达上限，请管理旧讨论或新开讨论"),
    "PREVIEW_LIMIT": (409, "待发送预览过多，请稍后再试"),
    "CONTEXT_LIMIT": (409, "上下文过长，请缩小选段或新开讨论"),
    "MODEL_CONFIG_CHANGED": (409, "模型配置已变化，请重新选择并确认"),
    "BUDGET_EXCEEDED": (429, "学习任务已达到并发或24小时限额，请稍后再试"),
    "IDEMPOTENCY_CONFLICT": (409, "请求标识已用于不同内容"),
    "RETRY_UNAVAILABLE": (409, "只能重试当前最后一轮，且最多主动重试两次"),
    "RETRY_REQUIRED": (409, "上一轮未完成，请主动重试或新开讨论"),
    "NOTE_LIMIT": (409, "笔记数量已达到上限"),
    "INVALID_INPUT": (422, "输入不符合要求"),
}


def call(c, sql, params=None):
    try:
        return c.scalar(text(sql), params or {})
    except DBAPIError as exc:
        code = getattr(getattr(exc.orig, "diag", None), "message_primary", "")
        if code in ERRORS:
            status, message = ERRORS[code]
            raise ApiError(status, code, message) from None
        raise


def write(c, operation, resource, payload, key):
    return call(c, "SELECT app.study_write(:op,:id,CAST(:p AS jsonb),:key,:hash)", {
        "op": operation, "id": resource, "p": json.dumps(payload, ensure_ascii=False),
        "key": key, "hash": digest([operation, str(resource), payload]),
    })


class StudyService:
    def __init__(self, db, signal=None):
        self.db, self.signal = db, signal

    def receipt(self, token, key):
        with self.db.authenticated(token) as (c, _):
            return self._receipt(c, key)

    def _receipt(self, c, key):
        row = c.execute(text("""SELECT id,operation,resource_id,thread_id,note_id,job_id,preview_id,created_at
          FROM app.study_commands WHERE request_key=:key"""), {"key": key}).mappings().first()
        if not row:
            raise ApiError(404, "RESOURCE_NOT_FOUND", "操作回执不存在")
        return dict(row)

    def threads(self, token, qid, before=None):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text("""SELECT id,created_at FROM app.study_threads WHERE question_id=:q
              AND (CAST(:before AS uuid) IS NULL OR (created_at,id) <
                (SELECT created_at,id FROM app.study_threads WHERE id=CAST(:before AS uuid)))
              ORDER BY created_at DESC,id DESC LIMIT 21"""), {"q": qid, "before": before}).mappings().all()
            return {"items": [call(c, "SELECT app.study_manage(:id)", {"id": r["id"]}) for r in rows[:20]],
                    "has_more": len(rows) > 20, "next_cursor": str(rows[19]["id"]) if len(rows) > 20 else None}

    def thread(self, token, tid):
        with self.db.authenticated(token) as (c, _):
            result = call(c, "SELECT app.study_manage(:id)", {"id": tid})
            jobs = c.execute(text("SELECT id FROM app.study_jobs WHERE thread_id=:t ORDER BY created_at DESC,id DESC LIMIT 1"),
                             {"t": tid}).scalars().all()
            result["job"] = call(c, "SELECT app.study_job_meta(:id)", {"id": jobs[0]}) if jobs else None
            return result

    def create(self, token, payload, key):
        with self.db.authenticated(token) as (c, _):
            receipt = write(c, "thread", payload.question_id, payload.model_dump(mode="json"), key)
            return {"receipt": receipt, "thread": call(c, "SELECT app.study_manage(:id)", {"id": receipt["thread_id"]})}

    def messages(self, token, tid, after=0):
        with self.db.authenticated(token) as (c, _):
            thread = call(c, "SELECT app.study_manage(:id)", {"id": tid})
            if not thread["available"]:
                return {"items": [], "available": False}
            rows = c.execute(text("""SELECT id,sequence_no,role,body,result,job_id,row_version,created_at
              FROM app.study_messages WHERE thread_id=:id AND sequence_no>:after ORDER BY sequence_no LIMIT 12"""),
                             {"id": tid, "after": after}).mappings().all()
            result = []
            for row in rows:
                item = dict(row)
                item["evidence"] = [dict(r) for r in c.execute(text("""SELECT DISTINCT e.label,e.body,e.title,
                  e.document_id,e.version_no,e.metadata,e.source_char_start,e.source_char_end
                  FROM app.study_message_citations x JOIN app.study_evidence e
                    ON e.preview_id=x.preview_id AND e.label=x.label
                  WHERE x.message_id=:m ORDER BY e.label"""), {"m": row["id"]}).mappings()]
                result.append(item)
            return {"items": result, "available": True}

    def prepare(self, token, tid, payload, key):
        original = payload.model_dump(mode="json")
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            # Resolve a lost response without rebuilding an old preview against new sources.
            old = c.execute(text("SELECT payload_hash FROM app.study_commands WHERE request_key=:key"),
                            {"key": key}).scalar()
            if old is not None:
                receipt = write(c, "preview", tid, {"request": original, **original}, key)
                return {"receipt": receipt, "preview": self._preview(c, receipt["preview_id"])}
            t = call(c, "SELECT app.study_manage(:id)", {"id": tid})
            if not t["can_continue"]:
                raise ApiError(409, "CONTEXT_CHANGED", "讨论上下文已变化，请重新选段")
            question = c.scalar(text("SELECT title FROM app.question_versions WHERE id=:v"), {"v": t["question_version_id"]})
            query_text = " ".join([payload.question, t["selected_text"], question])
            refs = [reference_detail(c, rid) for rid in payload.reference_ids]
            evidence = []
            terms = tokens(query_text)[:120]
            if refs and terms:
                query = " | ".join("'" + term.replace("'", "''") + "'" for term in terms)
                rows = c.execute(text("""SELECT r.id AS chunk_id,r.body,r.content_hash,
                  ts_rank_cd(r.search_terms,to_tsquery('simple',:query)) AS score
                  FROM app.retrieval_chunks r JOIN app.document_segments s ON s.id=r.document_segment_id
                  WHERE s.document_version_id=ANY(CAST(:versions AS uuid[])) AND r.invalidated_at IS NULL
                    AND s.extraction_job_id IS NULL AND r.tokenizer_version=:tokenizer
                    AND r.search_terms @@ to_tsquery('simple',:query)
                  ORDER BY score DESC,r.id LIMIT 40"""),
                  {"query": query, "versions": [r["version_id"] for r in refs], "tokenizer": TOKENIZER_VERSION}).mappings()
                hashes, chars = set(), 0
                for row in rows:
                    if row["content_hash"] in hashes or chars + len(row["body"]) > 8000:
                        continue
                    evidence.append({"chunk_id": str(row["chunk_id"])})
                    hashes.add(row["content_hash"]); chars += len(row["body"])
                    if len(evidence) == 6:
                        break
            value = {**original, "query": query_text[:4000],
                     "sources": [{"document_id": str(r["id"]), "document_version_id": str(r["version_id"])} for r in refs],
                     "evidence": evidence}
            # Request hash is independent of server-derived evidence for idempotent replay.
            receipt = call(c, "SELECT app.study_write('preview',:id,CAST(:p AS jsonb),:key,:hash)",
                           {"id": tid, "p": json.dumps(value, ensure_ascii=False), "key": key,
                            "hash": digest(["preview", str(tid), {"request": original, **original}])})
            bundle_id, _ = freeze(c, 'study', query_text)
            c.execute(text('UPDATE app.study_previews SET personalization_bundle_id=:b WHERE id=:id'), {'b':bundle_id,'id':receipt['preview_id']})
            return {"receipt": receipt, "preview": self._preview(c, receipt["preview_id"])}

    def _preview(self, c, pid):
        row = c.execute(text("""SELECT p.id,p.thread_id,p.thread_version,p.preview_hash,p.question,p.intent,p.mode,
          p.model_config_id,p.model_config_version,p.expires_at,p.history,p.retry_job_id,
          t.selected_text,t.context_text,v.title,m.name AS model_name
          FROM app.study_previews p JOIN app.study_threads t ON t.id=p.thread_id
          JOIN app.question_versions v ON v.id=t.question_version_id JOIN app.model_configs m ON m.id=p.model_config_id
          WHERE p.id=:id"""), {"id": pid}).mappings().first()
        if not row:
            raise ApiError(410, "SOURCE_UNAVAILABLE", "发送预览已不可访问")
        result = dict(row)
        result["evidence"] = [dict(r) for r in c.execute(text("""SELECT label,body,title,document_id,
          version_no,metadata,source_char_start,source_char_end FROM app.study_evidence
          WHERE preview_id=:id ORDER BY label"""), {"id": pid}).mappings()]
        result["can_send"] = result["mode"] == "general" or bool(result["evidence"])
        return result

    def preview(self, token, pid):
        with self.db.authenticated(token) as (c, _):
            return self._preview(c, pid)

    def action(self, token, operation, rid, payload, key):
        with self.db.authenticated(token) as (c, _):
            receipt = write(c, operation, rid, payload.model_dump(mode="json"), key)
        if operation in ("send", "retry") and self.signal:
            self.signal.wake()
        return {"receipt": receipt}

    def job(self, token, jid):
        with self.db.authenticated(token) as (c, _):
            return call(c, "SELECT app.study_job_meta(:id)", {"id": jid})

    def progress(self, token, jid):
        with self.db.authenticated(token) as (c, _):
            result = call(c, "SELECT app.study_progress_read(:id)", {"id": jid})
            try:
                data = json.loads(result["text"])
                if isinstance(data, dict) and isinstance(data.get("text"), str):
                    result["text"] = data["text"]
                    result["reasoning_summary"] = data.get("reasoning_summary", "")
            except (ValueError, TypeError):
                pass  # Compatible with pre-upgrade progress from an active worker.
            return result

    def impact(self, token, tid):
        with self.db.authenticated(token) as (c, _):
            return call(c, "SELECT app.study_impact(:id)", {"id": tid})

    def unavailable(self, token):
        with self.db.authenticated(token) as (c, _):
            return {"items": call(c, "SELECT app.study_unavailable()")}
