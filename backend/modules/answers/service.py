from sqlalchemy import text
from uuid import uuid4

from backend.modules.answers.schemas import validate_citations
from backend.core.errors import ApiError
from backend.modules.references.service import digest
from backend.modules.sources.service import lock_workspace
from backend.modules.library.service import get_question

ANSWER = """SELECT v.id,v.answer_set_id,v.version_no,v.question_id,v.question_version_id,v.generation_job_id,
 v.parent_version_id,v.revision_reason,v.coverage,v.limitations,v.review_state,v.created_at,
 (SELECT j.answer_mode FROM app.answer_generation_jobs j WHERE j.id=v.generation_job_id) AS answer_mode,
 a.row_version,a.current_version_id,(v.id=a.current_version_id) AS is_current,
 (v.question_version_id<>q.current_version_id) AS stale,
 EXISTS(SELECT 1 FROM app.answer_job_sources js JOIN app.documents d ON d.id=js.document_id
   WHERE js.job_id=v.generation_job_id AND d.current_version_id<>js.document_version_id) AS references_updated
 FROM app.answer_versions v JOIN app.answer_sets a ON a.id=v.answer_set_id
 JOIN app.questions q ON q.id=v.question_id"""


def answer_detail(c, aid):
    row = c.execute(text(ANSWER+" WHERE v.id=:id"), {"id": aid}).mappings().first()
    if not row:
        raise ApiError(404, "ANSWER_UNAVAILABLE", "答案不存在、已撤回或依赖资料已移除")
    result = dict(row)
    result["sections"] = [dict(r) for r in c.execute(text("""SELECT id,section_kind AS kind,title,body,ordinal
      FROM app.answer_sections WHERE answer_version_id=:id ORDER BY ordinal"""), {"id": aid}).mappings()]
    result["evidence"] = [dict(r) for r in c.execute(text("""SELECT e.label,e.chunk_id,r.body,
      r.source_char_start,r.source_char_end,v.document_id,v.version_no,v.title_snapshot AS title,v.reference_metadata AS metadata
      FROM app.answer_job_evidence e JOIN app.retrieval_chunks r ON r.id=e.chunk_id
      JOIN app.document_versions v ON v.id=e.document_version_id
      WHERE e.job_id=:j ORDER BY e.ordinal"""), {"j": result["generation_job_id"]}).mappings()]
    citations = c.execute(text("""SELECT x.answer_section_id,e.label,x.verification_state FROM app.answer_citations x
      JOIN app.answer_job_evidence e ON e.chunk_id=x.evidence_chunk_id AND e.job_id=:j
      WHERE x.answer_version_id=:id"""), {"id": aid, "j": result["generation_job_id"]}).mappings().all()
    for section in result["sections"]:
        section["citations"] = [{"label": r["label"], "verification_state": r["verification_state"]}
                                for r in citations if r["answer_section_id"] == section["id"]]
    return result


class AnswerService:
    def __init__(self, db):
        self.db = db

    def list(self, token, qid, page=1):
        with self.db.authenticated(token) as (c, _):
            get_question(c, qid)
            rows = c.execute(text(ANSWER+""" WHERE v.question_id=:q
              ORDER BY v.version_no DESC LIMIT 21 OFFSET :offset"""),
              {"q": qid, "offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def detail(self, token, aid):
        with self.db.authenticated(token) as (c, _):
            return answer_detail(c, aid)

    def revise(self, token, aid, payload, key):
        hashed = digest([aid, payload.model_dump(mode="json")])
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            previous = c.scalar(text("SELECT app.answer_revision_replay(:key)"), {"key": key})
            if previous:
                if previous["request_hash"] != hashed:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "请求标识已用于其他修订")
                try:
                    return answer_detail(c, previous["id"])
                except ApiError:
                    raise ApiError(410, "ANSWER_UNAVAILABLE", "该修订已不可用，不能重建") from None
            original = answer_detail(c, aid)
            if original["row_version"] != payload.row_version:
                raise ApiError(409, "VERSION_CONFLICT", "答案集合已变化，请保留草稿重新加载")
            labels = {e["label"]: e["chunk_id"] for e in original["evidence"]}
            try:
                validate_citations(payload.result, set(labels), general=original.get("answer_mode") == "general")
            except ValueError:
                raise ApiError(422, "INVALID_CITATION", "引用不属于原答案证据范围") from None
            # Withdrawn versions are hidden by RLS; max must also account for hidden history.
            number = c.scalar(text("SELECT app.next_answer_version(:id)"), {"id": original["answer_set_id"]})
            new = uuid4()
            # SELECT policy uses a stable visibility helper; INSERT RETURNING cannot
            # see its own newly inserted row through that helper's statement snapshot.
            c.execute(text("""INSERT INTO app.answer_versions
              (id,workspace_id,answer_set_id,version_no,created_by,content_hash,question_workspace_id,question_id,
               question_version_id,generation_job_id,parent_version_id,revision_reason,coverage,limitations,client_request_id,request_hash)
              VALUES(:id,:w,:set,:n,:u,:hash,:w,:q,:qv,:j,:parent,:reason,:coverage,:limitations,:key,:request)"""),
              {"id": new, "w": who["workspace_id"], "set": original["answer_set_id"], "n": number, "u": who["user_id"],
               "hash": digest(payload.result.model_dump()), "q": original["question_id"], "qv": original["question_version_id"],
               "j": original["generation_job_id"], "parent": aid, "reason": payload.reason,
               "coverage": payload.result.coverage, "limitations": payload.result.limitations, "key": key, "request": hashed})
            for ordinal, section in enumerate(payload.result.sections):
                sid = c.scalar(text("""INSERT INTO app.answer_sections
                  (workspace_id,answer_version_id,section_key,section_kind,ordinal,title,body,content_format)
                  VALUES(:w,:v,:key,:kind,:n,:title,:body,'plain') RETURNING id"""),
                  {"w": who["workspace_id"], "v": new, "key": f"section-{ordinal}", "n": ordinal,
                   **section.model_dump()})
                for label in section.evidence:
                    c.execute(text("""INSERT INTO app.answer_citations(workspace_id,answer_version_id,answer_section_id,
                      evidence_workspace_id,evidence_chunk_id,support_kind,verification_state)
                      VALUES(:w,:v,:s,:w,:chunk,'supports','pending')"""),
                      {"w": who["workspace_id"], "v": new, "s": sid, "chunk": labels[label]})
            c.execute(text("UPDATE app.answer_sets SET current_version_id=current_version_id WHERE id=:id"),
                      {"id": original["answer_set_id"]})
            return answer_detail(c, new)

    def action(self, token, aid, payload, withdraw=False):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            if withdraw and c.scalar(text("SELECT app.answer_already_withdrawn(:id)"), {"id": aid}):
                return {"status": "withdrawn"}
            row = answer_detail(c, aid)
            if not withdraw and row["is_current"] and row["review_state"] == "approved":
                return {"status": "approved", "answer": row}
            if row["row_version"] != payload.row_version:
                raise ApiError(409, "VERSION_CONFLICT", "答案已变化，请重新加载")
            if not withdraw and (row["stale"] or row["references_updated"]):
                raise ApiError(409, "ANSWER_STALE", "题目或参考资料已有更新，请重新生成")
            c.execute(text("""UPDATE app.answer_sets SET current_version_id=:v WHERE id=:id"""),
                      {"v": (None if row["is_current"] else row["current_version_id"]) if withdraw else aid,
                       "id": row["answer_set_id"]})
            c.execute(text("""UPDATE app.answer_versions SET review_state=:state,reviewed_by=:u,reviewed_at=now(),
              withdrawn_at=CASE WHEN :withdraw THEN now() ELSE NULL END WHERE id=:id"""),
              {"state": "withdrawn" if withdraw else "approved", "u": who["user_id"], "withdraw": withdraw, "id": aid})
            return {"status": "withdrawn" if withdraw else "approved",
                    "answer": None if withdraw else answer_detail(c, aid)}
