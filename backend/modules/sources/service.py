import hashlib
import json
from uuid import UUID

from sqlalchemy import text

from backend.infrastructure.database.session import Database
from backend.core.errors import ApiError
from backend.modules.sources.schemas import SourceCreate, SourceUpdate

SUMMARY = """SELECT d.id,d.title,d.created_at,d.updated_at,d.row_version,d.is_demo,d.source_type,d.source_platform,d.canonical_url,
    v.version_no FROM app.documents d JOIN app.document_versions v
    ON v.workspace_id=d.workspace_id AND v.id=d.current_version_id
    WHERE d.deleted_at IS NULL AND d.document_kind='interview_experience'"""
DETAIL = SUMMARY.replace("v.version_no FROM", "v.version_no,v.raw_text FROM")


def payload_hash(payload) -> str:
    data = payload.model_dump(mode="json")
    if data.get("allow_duplicate") is False:
        data.pop("allow_duplicate")  # Preserve request hashes issued before migration 0008.
    return hashlib.sha256(json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()


def get_detail(c, document_id: UUID) -> dict:
    row = c.execute(text(DETAIL + " AND d.id=:id"), {"id": document_id}).mappings().first()
    if not row:
        raise ApiError(404, "SOURCE_NOT_FOUND", "资料不存在或已移除")
    return dict(row)


def lock_workspace(c, identity) -> None:
    # Serialize mutations within a personal workspace: small transactions, no
    # network/model calls inside. Also serializes dedup replay and revision bumps.
    row = c.execute(text("SELECT id FROM app.workspaces WHERE id=:id FOR UPDATE"), {
        "id": identity["workspace_id"],
    }).first()
    if not row:
        raise ApiError(401, "SESSION_EXPIRED", "登录或空间权限已失效")


def replay(c, identity, key: UUID, operation: str, digest: str):
    prior = c.execute(text("""SELECT payload_hash,document_id FROM app.request_deduplications
        WHERE workspace_id=:workspace AND owner_user_id=:owner AND operation=:operation
        AND client_request_id=:key"""), {
        "workspace": identity["workspace_id"], "owner": identity["user_id"],
        "operation": operation, "key": key,
    }).mappings().first()
    if not prior:
        return None
    if prior["payload_hash"] != digest:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同内容")
    try:
        # Replay returns the current authorized resource, never resurrects content.
        return get_detail(c, prior["document_id"])
    except ApiError:
        raise ApiError(410, "SOURCE_REMOVED", "该请求对应的资料已移除，不能再次创建") from None


def remember(c, identity, key, operation, digest, document_id):
    c.execute(text("""INSERT INTO app.request_deduplications
      (workspace_id,owner_user_id,operation,client_request_id,payload_hash,document_id)
      VALUES (:workspace,:owner,:operation,:key,:digest,:document)"""), {
        "workspace": identity["workspace_id"], "owner": identity["user_id"],
        "operation": operation, "key": key, "digest": digest, "document": document_id,
    })


def add_version(c, identity, document_id, version_no, payload):
    return c.scalar(text("""INSERT INTO app.document_versions
      (workspace_id,document_id,version_no,created_by,content_hash,title_snapshot,raw_text,language)
      VALUES (:workspace,:document,:version,:owner,:hash,:title,:body,'zh-CN') RETURNING id"""), {
        "workspace": identity["workspace_id"], "document": document_id,
        "version": version_no, "owner": identity["user_id"],
        "hash": hashlib.sha256(payload.raw_text.encode()).hexdigest(),
        "title": payload.title, "body": payload.raw_text,
    })


class SourceService:
    def __init__(self, db: Database, storage=None):
        self.db = db
        self.storage = storage

    def list(self, token: str | None, page: int, page_size: int, search: str) -> dict:
        # Escape wildcard characters: this is literal title search, not SQL input.
        escaped = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        suffix = " AND d.title ILIKE :search ESCAPE '\\'"
        params = {"search": f"%{escaped}%", "limit": page_size, "offset": (page-1)*page_size}
        with self.db.authenticated(token) as (c, _):
            # Same snapshot for count and list even when another request commits.
            # One statement with a JSON aggregate avoids a count/list race.
            row = c.execute(text(f"""WITH visible AS ({SUMMARY}{suffix}),
              paged AS (SELECT * FROM visible ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset)
              SELECT (SELECT count(*) FROM visible) AS total,
                COALESCE((SELECT jsonb_agg(to_jsonb(paged) ORDER BY created_at DESC,id DESC) FROM paged),'[]'::jsonb) AS items"""), params).mappings().one()
            return {"items": row["items"], "total": row["total"], "page": page, "page_size": page_size}

    def detail(self, token: str | None, document_id: UUID) -> dict:
        with self.db.authenticated(token) as (c, _):
            return get_detail(c, document_id)

    @staticmethod
    def _duplicates(c, body):
        return [dict(r) for r in c.execute(text(SUMMARY + """ AND v.content_hash=:hash AND v.raw_text=:body
          ORDER BY d.created_at,d.id LIMIT 20"""),
          {"hash": hashlib.sha256(body.encode()).hexdigest(), "body": body}).mappings()]

    def duplicates(self, token, body):
        with self.db.authenticated(token) as (c, _):
            return {"items": self._duplicates(c, body)}

    def versions(self, token: str | None, document_id: UUID, page: int) -> dict:
        with self.db.authenticated(token) as (c, _):
            get_detail(c, document_id)
            rows = c.execute(text("""SELECT id,version_no,title_snapshot,created_at FROM app.document_versions
              WHERE document_id=:id ORDER BY version_no DESC LIMIT 21 OFFSET :offset"""), {
                "id": document_id, "offset": (page-1)*20,
            }).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def version(self, token: str | None, document_id: UUID, number: int) -> dict:
        with self.db.authenticated(token) as (c, _):
            get_detail(c, document_id)
            row = c.execute(text("""SELECT id,version_no,title_snapshot,raw_text,created_at
              FROM app.document_versions WHERE document_id=:id AND version_no=:number"""),
              {"id": document_id, "number": number}).mappings().first()
            if not row:
                raise ApiError(404, "VERSION_NOT_FOUND", "版本不存在")
            return dict(row)

    def create(self, token: str | None, payload: SourceCreate, key: UUID) -> dict:
        digest = payload_hash(payload)
        with self.db.authenticated(token) as (c, identity):
            lock_workspace(c, identity)
            prior = replay(c, identity, key, "source.create", digest)
            if prior:
                return prior
            if not payload.allow_duplicate and self._duplicates(c, payload.raw_text):
                raise ApiError(409, "SOURCE_DUPLICATE", "个人资料库已有相同正文；请查看已有资料，或明确确认保留副本")
            document_id = c.scalar(text("""INSERT INTO app.documents
              (workspace_id,owner_user_id,title,document_kind,source_type,license_state,
               authorization_ack_at,is_demo)
              VALUES (:workspace,:owner,:title,'interview_experience','manual','user_confirmed',now(),:demo)
              RETURNING id"""), {
                "workspace": identity["workspace_id"], "owner": identity["user_id"],
                "title": payload.title, "demo": payload.is_demo,
            })
            version_id = add_version(c, identity, document_id, 1, payload)
            c.execute(text("UPDATE app.documents SET current_version_id=:version WHERE id=:id"),
                      {"version": version_id, "id": document_id})
            self._bump(c, identity)
            remember(c, identity, key, "source.create", digest, document_id)
            return get_detail(c, document_id)

    def update(self, token: str | None, document_id: UUID, payload: SourceUpdate, key: UUID) -> dict:
        digest = hashlib.sha256(f"{document_id}:{payload_hash(payload)}".encode()).hexdigest()
        with self.db.authenticated(token) as (c, identity):
            lock_workspace(c, identity)
            prior = replay(c, identity, key, "source.update", digest)
            if prior:
                return prior
            c.execute(text("SELECT id FROM app.documents WHERE id=:id FOR UPDATE"), {"id": document_id})
            current = get_detail(c, document_id)
            if current["row_version"] != payload.row_version:
                raise ApiError(409, "VERSION_CONFLICT", "资料已被修改，请保留草稿并重新加载最新版本")
            if current["title"] != payload.title or current["raw_text"] != payload.raw_text:
                number = c.scalar(text("SELECT COALESCE(max(version_no),0)+1 FROM app.document_versions WHERE document_id=:id"),
                                  {"id": document_id})
                version_id = add_version(c, identity, document_id, number, payload)
                c.execute(text("""INSERT INTO app.document_asset_links(workspace_id,document_version_id,asset_id,ordinal,role)
                  SELECT workspace_id,:new,asset_id,ordinal,role FROM app.document_asset_links WHERE document_version_id=:old"""),
                  {"new": version_id, "old": c.scalar(text("SELECT current_version_id FROM app.documents WHERE id=:id"), {"id": document_id})})
                updated = c.execute(text("""UPDATE app.documents SET title=:title,current_version_id=:version
                  WHERE id=:id AND row_version=:expected"""), {
                    "title": payload.title, "version": version_id, "id": document_id,
                    "expected": payload.row_version,
                })
                if updated.rowcount != 1:
                    raise ApiError(409, "VERSION_CONFLICT", "资料已被修改，请重新加载")
                self._bump(c, identity)
            remember(c, identity, key, "source.update", digest, document_id)
            return get_detail(c, document_id)

    def remove(self, token: str | None, document_id: UUID, expected: int) -> None:
        paths = []
        with self.db.authenticated(token) as (c, identity):
            lock_workspace(c, identity)
            current = c.execute(text("""SELECT row_version,deleted_at FROM app.documents
              WHERE id=:id AND document_kind='interview_experience' FOR UPDATE"""), {"id": document_id}).mappings().first()
            if not current:
                raise ApiError(404, "SOURCE_NOT_FOUND", "资料不存在")
            if current["deleted_at"]:
                return  # Repeated deletes are harmless.
            if current["row_version"] != expected:
                raise ApiError(409, "VERSION_CONFLICT", "资料已被修改，请重新加载后确认移除")
            paths = list(c.execute(text("""UPDATE app.assets SET deleted_at=now() WHERE id IN
              (SELECT l.asset_id FROM app.document_asset_links l JOIN app.document_versions v ON v.id=l.document_version_id
               WHERE v.document_id=:id) RETURNING object_key,display_key"""), {"id": document_id}).mappings())
            c.execute(text("""UPDATE app.image_imports SET status='cancelled',deleted_at=now()
              WHERE document_id=:id"""), {"id": document_id})
            c.execute(text("""UPDATE app.link_imports SET status='cancelled',lease_token=NULL,lease_until=NULL
              WHERE document_id=:id"""), {"id": document_id})
            c.execute(text("UPDATE app.documents SET deleted_at=now() WHERE id=:id"), {"id": document_id})
            self._bump(c, identity, access=True)
            # Version RLS immediately denies content reads, including old versions.
        if self.storage:
            for row in paths:
                self.storage.remove(row["object_key"])
                self.storage.remove(row["display_key"])

    @staticmethod
    def _bump(c, identity, access=False):
        c.execute(text("""UPDATE app.workspaces SET content_revision=content_revision+1,
          access_revision=access_revision+:access WHERE id=:workspace"""), {
            "access": int(access), "workspace": identity["workspace_id"],
        })
