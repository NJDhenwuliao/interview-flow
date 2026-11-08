"""Private canonical question library. Classification filters bind the SAME occurrence."""
import hashlib
import json

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.library.schemas import LibraryFilter
from backend.modules.sources.service import lock_workspace, SourceService

# All identifiers are constants; user values are bound parameters.
EVIDENCE = """
 SELECT l.question_id,o.id AS occurrence_id,o.raw_question,o.question_origin,
   o.extraction_job_id,j.document_id,j.document_version_id,j.review_origin,d.title AS source_title,d.is_demo,
   s.text_content AS evidence,s.char_start,s.char_end,s.asset_id,s.page_no,r.id AS round_id,r.case_id,
   p.company_raw,p.role_raw,p.extensions->'evidence_fields' AS raw_fields,
   cv.id AS case_version_id,cv.candidate_experience_months,p.id AS profile_version_id,
   p.experience_rule,p.experience_min_months,p.experience_max_months,
   COALESCE((SELECT jsonb_agg(to_jsonb(img) ORDER BY img.ordinal) FROM (
     SELECT a.id AS asset_id,al.ordinal FROM app.document_asset_links al JOIN app.assets a ON a.id=al.asset_id
     WHERE al.document_version_id=j.document_version_id AND a.deleted_at IS NULL AND a.scan_state='clean'
       AND a.mime_type IN ('image/png','image/jpeg','image/webp') ORDER BY al.ordinal LIMIT 20) img),'[]') AS images,
   a.version_no AS classification_version,a.company_id,a.role_id,
   co.name AS company,ro.name AS role,COALESCE(a.employment,'unknown') AS employment,
   COALESCE(a.recruitment,'unknown') AS recruitment,a.reason AS classification_reason
 FROM app.occurrence_question_links l
 JOIN app.question_occurrences o ON o.id=l.occurrence_id
 JOIN app.extraction_jobs j ON j.id=o.extraction_job_id AND j.status='approved'
 JOIN app.documents d ON d.id=j.document_id AND d.current_version_id=j.document_version_id AND d.deleted_at IS NULL
 JOIN app.document_segments s ON s.id=o.segment_id
 JOIN app.real_interview_rounds r ON r.id=o.round_id
 JOIN app.real_interview_cases c ON c.id=r.case_id
 JOIN app.real_interview_case_versions cv ON cv.id=c.current_version_id
 JOIN app.target_profile_versions p ON p.id=cv.target_profile_version_id
 LEFT JOIN LATERAL (SELECT * FROM app.occurrence_classifications a
   WHERE a.occurrence_id=o.id ORDER BY version_no DESC LIMIT 1) a ON true
 LEFT JOIN app.library_terms co ON co.id=a.company_id
 LEFT JOIN app.library_terms ro ON ro.id=a.role_id
 WHERE l.status='accepted' AND l.valid_to IS NULL AND o.review_state='approved' AND o.invalidated_at IS NULL
"""
QUESTION = """WITH authorized_questions AS MATERIALIZED (
   SELECT id,current_version_id,row_version,created_at FROM app.questions
   WHERE status='approved' AND deleted_at IS NULL AND app.library_question_visible(id)),
 authorized_versions AS MATERIALIZED (
   SELECT id,version_no,title,question_kind,topic_labels FROM app.question_versions)
 SELECT q.id,q.current_version_id AS question_version_id,q.row_version,q.created_at,v.version_no,v.title,v.question_kind,v.topic_labels
 FROM authorized_questions q JOIN authorized_versions v ON v.id=q.current_version_id WHERE true"""

# Listing only needs source counts and classification filters. Loading the full
# evidence graph here repeats source/identity RLS checks through unrelated detail
# tables, even though none of their text or metadata is returned by this endpoint.
LIST_EVIDENCE = """
 SELECT l.question_id,o.id AS occurrence_id,o.question_origin,d.is_demo,
   j.document_id,j.document_version_id,j.review_origin
 FROM app.occurrence_question_links l
 JOIN app.question_occurrences o ON o.id=l.occurrence_id
 JOIN app.extraction_jobs j ON j.id=o.extraction_job_id AND j.status='approved'
 JOIN app.documents d ON d.id=j.document_id AND d.current_version_id=j.document_version_id AND d.deleted_at IS NULL
 WHERE l.status='accepted' AND l.valid_to IS NULL AND o.review_state='approved' AND o.invalidated_at IS NULL
"""


def filter_evidence(filters, *, classification=False):
    """Avoid the evidence display graph for list/learning/training filters."""
    if not classification and not any(getattr(filters, name) is not None for name in
               ("company_id", "role_id", "employment", "recruitment")):
        return LIST_EVIDENCE
    # RLS causes severe row underestimates on real workspaces. Compute each
    # authorized relation once before joining, rather than nested-loop rescans
    # of the classification/source policy graph for every occurrence.
    return f"""WITH source_rows AS MATERIALIZED ({LIST_EVIDENCE}),
      latest AS MATERIALIZED (
        SELECT DISTINCT ON (occurrence_id) occurrence_id,company_id,role_id,employment,recruitment,version_no
        FROM app.occurrence_classifications WHERE workspace_id=app.request_workspace_id()
        ORDER BY occurrence_id,version_no DESC)
      SELECT e.*,a.company_id,a.role_id,a.version_no AS classification_version,
      COALESCE(a.employment,'unknown') AS employment,COALESCE(a.recruitment,'unknown') AS recruitment
      FROM source_rows e LEFT JOIN latest a ON a.occurrence_id=e.occurrence_id"""


def term(c, workspace, kind, name):
    if not name or not name.strip():
        return None
    name = name.strip()
    # Conservative exact-trimmed label identity. No automatic aliases/casefold merging.
    existing = c.scalar(text("""SELECT id FROM app.library_terms
      WHERE workspace_id=:w AND kind=:kind AND normalized_name=:name"""), {"w": workspace, "kind": kind, "name": name})
    if existing:
        return existing
    return c.scalar(text("""INSERT INTO app.library_terms(workspace_id,kind,name,normalized_name)
      VALUES(:w,:kind,:name,:name) RETURNING id"""), {"w": workspace, "kind": kind, "name": name})


def initial_classification(c, job, occurrence, case):
    c.execute(text("""INSERT INTO app.occurrence_classifications
      (workspace_id,occurrence_id,version_no,company_id,role_id,employment,recruitment,reason,created_by)
      VALUES(:w,:o,1,:company,:role,:employment,:recruitment,:reason,:actor)"""), {
        "w": job["workspace_id"], "o": occurrence, "actor": job["owner_user_id"],
        "company": term(c, job["workspace_id"], "company", case.company.value),
        "role": term(c, job["workspace_id"], "role", case.role.value),
        "employment": case.employment.value or "unknown",
        "recruitment": {"校招": "campus", "社招": "social"}.get(case.recruitment.value, "unknown"),
        "reason": "从人工审核标签初始化；未执行别名推断"})


def get_question(c, qid):
    row = c.execute(text(QUESTION + " AND q.id=:id"), {"id": qid}).mappings().first()
    if not row:
        raise ApiError(404, "QUESTION_NOT_FOUND", "题目不存在、已归并或已无有效来源")
    return dict(row)


class LibraryService:
    def __init__(self, db):
        self.db = db

    def list(self, token, filters: LibraryFilter):
        params = filters.model_dump()
        params["search"] = "%" + filters.search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        params["offset"] = (filters.page-1)*20
        source_conditions = []
        for name in ("company_id", "role_id", "employment", "recruitment"):
            if params[name] is not None:
                source_conditions.append(f"e.{name}=:{name}")
        if filters.origin is not None:
            source_conditions.append("e.question_origin=:origin")
        if filters.demo is not None:
            source_conditions.append("e.is_demo=:demo")
        where = " AND ".join(source_conditions) or "true"
        evidence = filter_evidence(filters)
        qwhere = " AND v.title ILIKE :search ESCAPE '\\'"
        if filters.kind:
            qwhere += " AND v.question_kind=:kind"
        if filters.topic:
            qwhere += " AND :topic=ANY(v.topic_labels)"
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text(f"""WITH evidence AS MATERIALIZED ({evidence}),
              source_counts AS MATERIALIZED (SELECT e.question_id,bool_and(e.is_demo) AS is_demo,
                count(*) AS source_count,count(*) FILTER (WHERE {where}) AS matched_source_count
                FROM evidence e GROUP BY e.question_id),
              question_rows AS MATERIALIZED ({QUESTION}{qwhere}),
              visible AS MATERIALIZED (SELECT q.*,s.is_demo,s.source_count,s.matched_source_count
                FROM question_rows q JOIN source_counts s ON s.question_id=q.id
                WHERE s.matched_source_count>0),
              paged AS (SELECT visible.*,COALESCE((SELECT s.is_favorite FROM app.user_question_states s
                WHERE s.question_id=visible.id),false) AS is_favorite FROM visible
                ORDER BY created_at DESC,id DESC LIMIT 20 OFFSET :offset),
              enriched AS (SELECT paged.*,COALESCE((SELECT jsonb_agg(to_jsonb(src)) FROM (
                SELECT DISTINCT d.id,d.title FROM evidence e JOIN app.documents d ON d.id=e.document_id
                WHERE e.question_id=paged.id ORDER BY d.id LIMIT 3) src),'[]') AS source_titles FROM paged)
              SELECT (SELECT count(*) FROM visible) AS total,
                COALESCE((SELECT jsonb_agg(to_jsonb(enriched) ORDER BY created_at DESC,id DESC) FROM enriched),'[]') AS items"""),
                params).mappings().one()
            return {"items": row["items"], "total": row["total"], "page": filters.page,
                    "has_more": filters.page*20 < row["total"]}

    def terms(self, token):
        with self.db.authenticated(token) as (c, _):
            return [dict(r) for r in c.execute(text("SELECT id,kind,name FROM app.library_terms ORDER BY kind,name,id")).mappings()]

    def create_term(self, token, payload):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            return {"id": term(c, who["workspace_id"], payload.kind, payload.name),
                    "kind": payload.kind, "name": payload.name}

    def detail(self, token, qid, *, include_sources=True):
        with self.db.authenticated(token) as (c, _):
            result = get_question(c, qid)
            if not include_sources:
                return {**result, "sources": [], "sources_has_more": False}
            # Bound response for large merges, full evidence can be paged via sources().
            result["sources"] = [dict(r) for r in c.execute(text(
                "SELECT * FROM (" + EVIDENCE + ") e WHERE question_id=:id ORDER BY occurrence_id LIMIT 51"),
                {"id": qid}).mappings()]
            result["sources_has_more"] = len(result["sources"]) > 50
            result["sources"] = result["sources"][:50]
            return result

    def sources(self, token, qid, page):
        with self.db.authenticated(token) as (c, _):
            get_question(c, qid)
            rows = c.execute(text("SELECT * FROM (" + EVIDENCE + """) e WHERE question_id=:id
              ORDER BY occurrence_id LIMIT 51 OFFSET :offset"""), {"id": qid, "offset": (page-1)*50}).mappings().all()
            return {"items": [dict(r) for r in rows[:50]], "has_more": len(rows)>50, "page": page}

    def history(self, token, qid, page):
        with self.db.authenticated(token) as (c, _):
            get_question(c, qid)
            rows = c.execute(text("""SELECT id,operation,reason,created_at,before_snapshot,after_snapshot
              FROM app.question_changes WHERE question_id=:id ORDER BY created_at DESC,id DESC
              LIMIT 21 OFFSET :offset"""), {"id": qid, "offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def duplicates(self, token, qid):
        with self.db.authenticated(token) as (c, _):
            q = get_question(c, qid)
            rows = c.execute(text(QUESTION + """ AND q.id<>:id AND btrim(v.title)=btrim(:title)
              ORDER BY q.created_at,q.id LIMIT 21"""), {"id": qid, "title": q["title"]}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20}

    def _begin(self, c, who, qid, payload, key, operation):
        lock_workspace(c, who)
        q = get_question(c, qid)
        excluded = set()
        if operation == "merge":
            excluded = {"learning_revision", "allow_unavailable_answer_notes"} - payload.model_fields_set
        digest = hashlib.sha256(f"{qid}:{operation}:{payload.model_dump_json(exclude=excluded)}".encode()).hexdigest()
        prior = c.execute(text("SELECT payload_hash FROM app.question_changes WHERE request_key=:key"),
                          {"key": key}).mappings().first()
        if prior:
            if prior["payload_hash"] != digest:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能提交不同修改")
            return q, digest, True
        if q["row_version"] != payload.row_version:
            raise ApiError(409, "VERSION_CONFLICT", "题目已修改，请保留草稿并重新读取")
        return q, digest, False

    def _audit(self, c, who, qid, payload, key, digest, operation, before, after):
        c.execute(text("""INSERT INTO app.question_changes
          (workspace_id,question_id,actor_id,operation,request_key,payload_hash,reason,before_snapshot,after_snapshot)
          VALUES(:w,:q,:actor,:op,:key,:hash,:reason,CAST(:before AS jsonb),CAST(:after AS jsonb))"""), {
            "w": who["workspace_id"], "q": qid, "actor": who["user_id"], "op": operation, "key": key,
            "hash": digest, "reason": payload.reason,
            "before": json.dumps(before, default=str, ensure_ascii=False),
            "after": json.dumps(after, default=str, ensure_ascii=False)})
        SourceService._bump(c, who)

    def edit(self, token, qid, payload, key):
        with self.db.authenticated(token) as (c, who):
            old, digest, replay = self._begin(c, who, qid, payload, key, "edit")
            if replay:
                return old
            vid = c.scalar(text("""INSERT INTO app.question_versions
              (workspace_id,question_id,version_no,content_hash,title,question_kind,topic_labels,review_state,created_by)
              VALUES(:w,:q,:n,:hash,:title,:kind,:topics,'approved',:actor) RETURNING id"""), {
                "w": who["workspace_id"], "q": qid, "n": old["version_no"]+1, "hash": digest,
                "title": payload.title, "kind": payload.question_kind, "topics": payload.topic_labels, "actor": who["user_id"]})
            c.execute(text("UPDATE app.questions SET current_version_id=:v WHERE id=:q"), {"v": vid, "q": qid})
            current = get_question(c, qid)
            self._audit(c, who, qid, payload, key, digest, "edit", old, current)
            return current

    def classify(self, token, qid, payload, key):
        with self.db.authenticated(token) as (c, who):
            old, digest, replay = self._begin(c, who, qid, payload, key, "classify")
            if replay:
                return old
            source = c.execute(text("SELECT * FROM (" + EVIDENCE +
                ") e WHERE question_id=:q AND occurrence_id=:o"),
                {"q": qid, "o": payload.occurrence_id}).mappings().first()
            if not source:
                raise ApiError(404, "SOURCE_NOT_FOUND", "有效来源不存在")
            if (source["classification_version"] or 0) != payload.classification_version:
                raise ApiError(409, "VERSION_CONFLICT", "分类已修改，请重新读取")
            for kind in ("company", "role"):
                tid = getattr(payload, kind+"_id")
                if tid and not c.scalar(text("SELECT id FROM app.library_terms WHERE id=:id AND kind=:kind"),
                                        {"id": tid, "kind": kind}):
                    raise ApiError(422, "INVALID_TERM", "分类不属于当前空间或类型不符")
            c.execute(text("""INSERT INTO app.occurrence_classifications
              (workspace_id,occurrence_id,version_no,company_id,role_id,employment,recruitment,reason,created_by)
              VALUES(:w,:o,:n,:company,:role,:employment,:recruitment,:reason,:actor)"""), {
                "w": who["workspace_id"], "o": payload.occurrence_id, "n": payload.classification_version+1,
                "company": payload.company_id, "role": payload.role_id, "employment": payload.employment,
                "recruitment": payload.recruitment, "reason": payload.reason, "actor": who["user_id"]})
            c.execute(text("UPDATE app.questions SET current_version_id=current_version_id WHERE id=:q"), {"q": qid})
            # Audit only classification values, not source text that may later be withdrawn.
            fields = ("company_id", "role_id", "employment", "recruitment", "classification_version")
            before = {k: source[k] for k in fields}
            after = payload.model_dump(exclude={"row_version", "reason"})
            self._audit(c, who, qid, payload, key, digest, "classify", before, after)
            return get_question(c, qid)

    def merge(self, token, qid, payload, key):
        with self.db.authenticated(token) as (c, who):
            target, digest, replay = self._begin(c, who, qid, payload, key, "merge")
            if replay:
                return target
            if str(qid) == str(payload.source_question_id):
                raise ApiError(422, "INVALID_MERGE", "不能与自身归并")
            source = get_question(c, payload.source_question_id)
            if source["row_version"] != payload.source_row_version:
                raise ApiError(409, "VERSION_CONFLICT", "待归并题目已修改")
            if source["title"].strip() != target["title"].strip():
                raise ApiError(422, "INVALID_MERGE", "本轮仅支持题干完全相同的人工归并")
            links = c.execute(text("""SELECT l.* FROM app.occurrence_question_links l
              JOIN app.question_occurrences o ON o.id=l.occurrence_id
              JOIN app.extraction_jobs j ON j.id=o.extraction_job_id AND j.status='approved'
              WHERE l.question_id=:id AND l.status='accepted' AND l.valid_to IS NULL"""),
              {"id": payload.source_question_id}).mappings().all()
            if len(links) > 1000:
                raise ApiError(409, "MERGE_LIMIT", "单次最多归并1000条来源，请联系维护者处理")
            from backend.modules.learning.service import call
            call(c, "SELECT app.learning_merge(:target,:source,:revision,:allow)", {
                "target": qid, "source": payload.source_question_id, "revision": payload.learning_revision,
                "allow": payload.allow_unavailable_answer_notes})
            # Mark source while it still has visible links; no RETURNING after hiding it.
            c.execute(text("UPDATE app.questions SET status='merged',merged_into_id=:to WHERE id=:id"),
                      {"to": qid, "id": payload.source_question_id})
            for link in links:
                c.execute(text("UPDATE app.occurrence_question_links SET status='revoked',valid_to=now() WHERE id=:id"),
                          {"id": link["id"]})
                c.execute(text("""INSERT INTO app.occurrence_question_links
                  (workspace_id,extraction_job_id,occurrence_id,question_workspace_id,question_id,question_version_id,
                   decision_method,status,reviewed_by,reason)
                  SELECT :w,:job,:o,:w,:q,current_version_id,'manual','accepted',:actor,:reason
                  FROM app.questions WHERE id=:q"""), {
                    "w": who["workspace_id"], "job": link["extraction_job_id"], "o": link["occurrence_id"],
                    "q": qid, "actor": who["user_id"], "reason": payload.reason})
            c.execute(text("UPDATE app.questions SET current_version_id=current_version_id WHERE id=:q"), {"q": qid})
            self._audit(c, who, qid, payload, key, digest, "merge",
                        {"source_question_id": payload.source_question_id, "source_version": source["version_no"]},
                        {"target_question_id": qid, "moved_sources": len(links)})
            return get_question(c, qid)

    def merge_learning_preview(self, token, target, source):
        from backend.modules.learning.service import call
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            target_q = get_question(c, target)
            source_q = get_question(c, source)
            result = call(c, "SELECT app.learning_merge_preview(:t,:s)", {"t": target, "s": source})
            return {**result, "source_row_version": source_q["row_version"], "target_row_version": target_q["row_version"]}
