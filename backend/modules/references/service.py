"""Private technical reference lifecycle. Existing interview endpoints stay separate."""
import hashlib
import json

from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.references.chunking import CHUNKING_VERSION, TOKENIZER_VERSION, split_reference, tokens
from backend.modules.sources.service import lock_workspace, remember, SourceService

QUERY = """SELECT d.id,d.title,d.row_version,d.is_demo,d.created_at,d.updated_at,
 v.id AS version_id,v.version_no,v.reference_metadata AS metadata
 FROM app.documents d JOIN app.document_versions v ON v.id=d.current_version_id
 WHERE d.document_kind='technical_reference' AND d.deleted_at IS NULL"""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str,
                                     separators=(",", ":")).encode()).hexdigest()


def reference_detail(c, rid):
    row = c.execute(text(QUERY.replace("v.id AS", "v.raw_text,v.id AS") + " AND d.id=:id"),
                    {"id": rid}).mappings().first()
    if not row:
        raise ApiError(404, "REFERENCE_NOT_FOUND", "技术资料不存在或已移除")
    return dict(row)


class ReferenceService:
    def __init__(self, db):
        self.db = db

    def list(self, token, page=1, search=""):
        escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text(QUERY + """ AND d.title ILIKE :search ESCAPE '\\'
              ORDER BY d.created_at DESC,d.id DESC LIMIT 21 OFFSET :offset"""),
              {"search": "%"+escaped+"%", "offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def detail(self, token, rid):
        with self.db.authenticated(token) as (c, _):
            return reference_detail(c, rid)

    def save(self, token, payload, key, rid=None):
        try:
            blocks = split_reference(payload.raw_text)
        except ValueError:
            raise ApiError(422, "REFERENCE_TOO_FRAGMENTED", "资料结构过于碎片化，请分成多份资料") from None
        operation = "reference.update" if rid else "reference.create"
        hashed = digest([rid, payload.model_dump(mode="json")])
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            previous = c.execute(text("""SELECT payload_hash,document_id FROM app.request_deduplications
              WHERE client_request_id=:key AND operation=:op"""), {"key": key, "op": operation}).mappings().first()
            if previous:
                if previous["payload_hash"] != hashed:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "请求标识已用于其他内容")
                try:
                    return reference_detail(c, previous["document_id"])
                except ApiError:
                    raise ApiError(410, "REFERENCE_REMOVED", "该请求对应资料已移除") from None
            number = 1
            if rid:
                current = reference_detail(c, rid)
                if current["row_version"] != payload.row_version:
                    raise ApiError(409, "VERSION_CONFLICT", "资料已变化；请保留草稿并重新加载")
                number = current["version_no"]+1
            else:
                rid = c.scalar(text("""INSERT INTO app.documents
                  (workspace_id,owner_user_id,document_kind,source_type,title,license_state,authorization_ack_at,is_demo)
                  VALUES(:w,:u,'technical_reference','manual',:title,'user_confirmed',now(),:demo) RETURNING id"""),
                  {"w": who["workspace_id"], "u": who["user_id"], "title": payload.title, "demo": payload.is_demo})
            vid = c.scalar(text("""INSERT INTO app.document_versions
              (workspace_id,document_id,version_no,created_by,content_hash,title_snapshot,raw_text,language,reference_metadata)
              VALUES(:w,:d,:n,:u,:hash,:title,:body,'zh-CN',CAST(:metadata AS jsonb)) RETURNING id"""),
              {"w": who["workspace_id"], "d": rid, "n": number, "u": who["user_id"],
               "hash": hashlib.sha256(payload.raw_text.encode()).hexdigest(), "title": payload.title,
               "body": payload.raw_text, "metadata": json.dumps(payload.metadata(), ensure_ascii=False)})
            c.execute(text("UPDATE app.documents SET title=:title,current_version_id=:v WHERE id=:id"),
                      {"title": payload.title, "v": vid, "id": rid})
            for ordinal, block in enumerate(blocks):
                params = {"w": who["workspace_id"], "v": vid, "n": ordinal,
                          **block, "parser": CHUNKING_VERSION}
                sid = c.scalar(text("""INSERT INTO app.document_segments
                  (workspace_id,document_version_id,parser_version,parse_revision,segment_no,text_content,char_start,char_end)
                  VALUES(:w,:v,:parser,1,:n,:body,:start,:end) RETURNING id"""), params)
                c.execute(text("""INSERT INTO app.retrieval_chunks
                  (workspace_id,source_kind,document_segment_id,chunking_profile,ordinal,body,content_hash,
                   source_char_start,source_char_end,search_terms,tokenizer_version)
                  VALUES(:w,'document_segment',:s,:parser,:n,:body,:hash,:start,:end,
                    to_tsvector('simple',:terms),:tokenizer)"""),
                  {**params, "s": sid, "hash": hashlib.sha256(block["body"].encode()).hexdigest(),
                   "terms": " ".join(tokens(block["body"])), "tokenizer": TOKENIZER_VERSION})
            remember(c, who, key, operation, hashed, rid)
            SourceService._bump(c, who)
            return reference_detail(c, rid)

    def versions(self, token, rid, page=1):
        with self.db.authenticated(token) as (c, _):
            reference_detail(c, rid)
            rows = c.execute(text("""SELECT id,version_no,title_snapshot,created_at,reference_metadata AS metadata
              FROM app.document_versions WHERE document_id=:d ORDER BY version_no DESC LIMIT 21 OFFSET :offset"""),
              {"d": rid, "offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def version(self, token, rid, number):
        with self.db.authenticated(token) as (c, _):
            reference_detail(c, rid)
            row = c.execute(text("""SELECT id,version_no,title_snapshot,raw_text,reference_metadata AS metadata
              FROM app.document_versions WHERE document_id=:d AND version_no=:n"""),
              {"d": rid, "n": number}).mappings().first()
            if not row:
                raise ApiError(404, "VERSION_NOT_FOUND", "资料版本不存在")
            return dict(row)

    def chunks(self, token, rid, number, page=1):
        with self.db.authenticated(token) as (c, _):
            current = reference_detail(c, rid)
            rows = c.execute(text("""SELECT r.id,r.body,r.source_char_start,r.source_char_end,
              r.chunking_profile,r.tokenizer_version,v.version_no
              FROM app.retrieval_chunks r JOIN app.document_segments s ON s.id=r.document_segment_id
              JOIN app.document_versions v ON v.id=s.document_version_id
              WHERE v.document_id=:d AND v.version_no=:n ORDER BY r.ordinal LIMIT 21 OFFSET :offset"""),
              {"d": rid, "n": number or current["version_no"], "offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def remove(self, token, rid, expected):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            row = c.execute(text("""SELECT row_version,deleted_at FROM app.documents
              WHERE id=:id AND document_kind='technical_reference'"""), {"id": rid}).mappings().first()
            if not row:
                raise ApiError(404, "REFERENCE_NOT_FOUND", "资料不存在")
            if row["deleted_at"]:
                return
            if row["row_version"] != expected:
                raise ApiError(409, "VERSION_CONFLICT", "资料已变化，请重新确认")
            c.execute(text("UPDATE app.documents SET deleted_at=now() WHERE id=:id"), {"id": rid})
            SourceService._bump(c, who, access=True)
