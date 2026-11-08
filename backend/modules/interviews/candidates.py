"""SQL candidate scope; every source filter applies to the same occurrence."""
from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.library.service import filter_evidence, QUESTION
from backend.modules.references.service import digest, reference_detail


def candidates(c, scope):
    f = scope.filters
    params = f.model_dump()
    params["search"] = "%" + f.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    conditions = []
    if f.origin:
        conditions.append("e.question_origin=:origin")
    for name in ("company_id", "role_id", "employment", "recruitment"):
        if params[name] is not None:
            conditions.append(f"e.{name}=:{name}")
    if not scope.include_automatic:
        conditions.append("e.review_origin='manual'")
    if not scope.include_demo:
        conditions.append("NOT e.is_demo")
    if f.demo is not None:
        conditions.append("e.is_demo=:demo")
    qwhere = " AND v.title ILIKE :search ESCAPE '\\'"
    for name, column in (("kind", "question_kind"), ("topic", "topic_labels")):
        if params[name]:
            qwhere += f" AND :{name}=ANY(v.{column})" if name == "topic" else f" AND v.{column}=:{name}"
    if scope.question_id:
        params["qid"] = scope.question_id
        qwhere += " AND q.id=:qid"
    if scope.question_ids:
        visible = c.scalar(text("SELECT count(*) FROM app.questions WHERE id=ANY(:ids)"), {"ids": scope.question_ids})
        if visible != len(scope.question_ids):
            raise ApiError(404, "QUESTION_UNAVAILABLE", "指定题目不可访问，请重新选择")
        params["qids"] = scope.question_ids
        qwhere += " AND q.id=ANY(:qids)"
    rows = c.execute(text(f"""WITH evidence AS MATERIALIZED ({filter_evidence(f, classification=True)}), matched AS
      (SELECT * FROM evidence e WHERE {' AND '.join(conditions) or 'true'})
      SELECT q.*,
        (SELECT jsonb_agg(to_jsonb(m) ORDER BY m.occurrence_id) FROM matched m WHERE m.question_id=q.id) AS sources
      FROM ({QUESTION}{qwhere}) q JOIN app.questions cq ON cq.id=q.id
      WHERE EXISTS(SELECT 1 FROM matched m WHERE m.question_id=q.id)
      ORDER BY q.created_at DESC,q.id DESC LIMIT 200"""), params).mappings().all()
    # Freeze minimal identifiers, not entire source text or personal background.
    return [{"question_id": str(r["id"]), "question_version_id": str(r["question_version_id"]),
             "title": r["title"], "kind": r["question_kind"], "topics": r["topic_labels"],
             "sources": [{k: str(s[k]) if k.endswith("_id") else (s[k] or 0 if k == "classification_version" else s[k])
                          for k in ("occurrence_id", "document_id", "document_version_id",
                                    "classification_version", "review_origin")} for s in r["sources"]]}
            for r in rows]


def references(c, reference_ids, strategy="keyword", embedding=None):
    result = []
    for rid in reference_ids:
        ref = reference_detail(c, rid)
        index = None
        if strategy == "hybrid" and embedding:
            index = c.scalar(text("""SELECT i.id FROM app.retrieval_indexes i JOIN app.embedding_jobs j
              ON j.index_id=i.id AND j.status='succeeded' WHERE j.document_version_id=:v
                AND i.embedding_space_id=:space AND i.state='active' ORDER BY i.created_at DESC LIMIT 1"""),
              {"v": ref["version_id"], "space": embedding["embedding_space_id"]})
        result.append({"document_id": str(rid), "document_version_id": str(ref["version_id"]),
                       "index_id": str(index) if index else None})
    return result


def manifest(c, scope, reference_ids, strategy="keyword", embedding=None):
    value = {"candidates": candidates(c, scope),
             "references": references(c, reference_ids, strategy, embedding)}
    value["scope_hash"] = digest(value)
    return value
