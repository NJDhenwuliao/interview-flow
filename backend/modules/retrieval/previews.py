import json

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.references.chunking import tokens
from backend.modules.retrieval.embedding_jobs import available_config
from backend.modules.library.service import get_question
from backend.modules.references.service import digest, reference_detail
from backend.modules.sources.service import lock_workspace

FIELDS = """id,question_id,question_version_id,requested_strategy,effective_strategy,fallback_reason,
 status,preview_hash,character_count,expires_at,error_code,usage,created_at,retrieval_version,constraints"""


def fixed_preview(c, pid, *, require_ready=False):
    row = c.execute(text(f"""SELECT {FIELDS},app.preview_visible(id) AS dependencies_visible,
      expires_at>clock_timestamp() AS unexpired FROM app.retrieval_previews WHERE id=:id"""),
      {"id": pid}).mappings().first()
    if not row:
        raise ApiError(404, "PREVIEW_NOT_FOUND", "检索预览不存在")
    if not row["dependencies_visible"]:
        raise ApiError(410, "PREVIEW_INPUT_REMOVED", "题目或参考资料已变更，请重新预览")
    result = dict(row)
    if require_ready and (result["status"] != "ready" or not result["unexpired"]):
        raise ApiError(409, "PREVIEW_NOT_READY", "预览未完成或已过期，请重新预览")
    result["sources"] = [dict(r) for r in c.execute(text("""SELECT s.document_id,s.document_version_id,
      v.version_no,v.title_snapshot AS title,s.index_id FROM app.retrieval_preview_sources s
      JOIN app.document_versions v ON v.id=s.document_version_id WHERE s.preview_id=:id ORDER BY s.document_id"""),
      {"id": pid}).mappings()]
    result["evidence"] = [dict(r) for r in c.execute(text("""SELECT e.chunk_id,e.content_hash,e.label,e.score,
      r.body,r.source_char_start,r.source_char_end,v.id AS document_version_id,v.document_id,v.version_no,
      v.title_snapshot AS title,v.reference_metadata AS metadata
      FROM app.retrieval_preview_evidence e JOIN app.retrieval_chunks r ON r.id=e.chunk_id
      JOIN app.document_versions v ON v.id=e.document_version_id WHERE e.preview_id=:id ORDER BY e.ordinal"""),
      {"id": pid}).mappings()]
    result["can_generate"] = result["status"] == "ready" and result["unexpired"] and bool(result["evidence"])
    result["evidence_assessment"] = "unverified_candidates" if result["evidence"] else "no_evidence"
    return result


class RetrievalPreviewService:
    def __init__(self, db, notifier=None):
        self.db, self.notifier = db, notifier

    def create(self, token, qid, payload, key):
        hashed = digest([qid, payload.model_dump(mode="json")])
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            previous = c.execute(text("""SELECT id,payload_hash,app.preview_visible(id) AS visible
              FROM app.retrieval_previews WHERE client_request_id=:key"""), {"key": key}).mappings().first()
            if previous:
                if previous["payload_hash"] != hashed:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同输入")
                if not previous["visible"]:
                    raise ApiError(410, "PREVIEW_INPUT_REMOVED", "预览输入已移除")
                return {"id": previous["id"]}
            question = get_question(c, qid)
            qversion = c.scalar(text("SELECT current_version_id FROM app.questions WHERE id=:id"), {"id": qid})
            sources = [reference_detail(c, rid) for rid in payload.reference_ids]
            sources = [s for s in sources
                       if (not payload.technology or s["metadata"].get("technology") == payload.technology)
                       and (not payload.tech_version or s["metadata"].get("tech_version") == payload.tech_version)]
            config, indexes, reason, effective = None, {}, None, payload.strategy
            if payload.strategy != "keyword":
                config = available_config(c, payload.embedding_config_id, payload.config_version)
                for source in sources:
                    indexes[str(source["id"])] = c.scalar(text("""SELECT id FROM app.retrieval_indexes
                      WHERE document_id=:doc AND document_version_id=:v AND embedding_space_id=:space AND state='active'"""),
                      {"doc": source["id"], "v": source["version_id"], "space": config["embedding_space_id"]})
                if not sources or any(index is None for index in indexes.values()):
                    if payload.strategy != "hybrid" or not payload.allow_keyword_fallback:
                        raise ApiError(409, "INDEX_NOT_READY", "所选资料未全部建立同一空间的当前版本索引")
                    effective, reason = "keyword", "INDEX_NOT_READY"
            budget = c.execute(text("""SELECT count(*) FILTER(WHERE status IN ('queued','running')) AS active,
              count(*) FILTER(WHERE created_at>now()-interval '24 hours') AS daily FROM app.retrieval_previews""")).mappings().one()
            if budget["active"] >= 5 or budget["daily"] >= 100:
                raise ApiError(429, "PREVIEW_BUDGET_LIMIT", "最多5个活动预览、24小时100次提交")
            query = " | ".join("'" + t.replace("'", "''") + "'" for t in tokens(
                question["title"]+" "+" ".join(question["topic_labels"]))[:120])
            pid = c.scalar(text("""INSERT INTO app.retrieval_previews(workspace_id,owner_user_id,question_id,
              question_version_id,client_request_id,payload_hash,requested_strategy,effective_strategy,
              fallback_reason,allow_keyword_fallback,embedding_config_id,config_version,embedding_space_id,
              consent_at,constraints,query_terms)
              VALUES(:w,:u,:q,:qv,:key,:hash,:requested,:effective,:reason,:fallback,:config,:cv,:space,
                CASE WHEN :remote THEN now() ELSE NULL END,CAST(:constraints AS jsonb),:query) RETURNING id"""),
              {"w": who["workspace_id"], "u": who["user_id"], "q": qid, "qv": qversion, "key": key, "hash": hashed,
               "requested": payload.strategy, "effective": effective, "reason": reason,
               "fallback": payload.allow_keyword_fallback, "config": config["id"] if config else None,
               "cv": config["row_version"] if config else None, "space": config["embedding_space_id"] if config else None,
               "remote": payload.strategy != "keyword", "query": query,
               "constraints": json.dumps({"technology": payload.technology, "tech_version": payload.tech_version})})
            for source in sources:
                c.execute(text("""INSERT INTO app.retrieval_preview_sources
                  (workspace_id,preview_id,document_id,document_version_id,index_id) VALUES(:w,:p,:d,:v,:i)"""),
                  {"w": who["workspace_id"], "p": pid, "d": source["id"], "v": source["version_id"],
                   "i": indexes.get(str(source["id"])) if effective != "keyword" else None})
        if self.notifier:
            self.notifier.wake()
        return {"id": pid}

    def detail(self, token, pid):
        with self.db.authenticated(token) as (c, _):
            return fixed_preview(c, pid)

    def list(self, token, qid):
        with self.db.authenticated(token) as (c, _):
            get_question(c, qid)
            return {"items": [dict(r) for r in c.execute(text(f"""SELECT {FIELDS}
              FROM app.retrieval_previews WHERE question_id=:q ORDER BY created_at DESC,id DESC LIMIT 20"""),
              {"q": qid}).mappings()]}
