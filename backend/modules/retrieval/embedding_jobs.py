from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.references.service import digest, reference_detail
from backend.modules.sources.service import lock_workspace

FIELDS = """id,document_id,document_version_id,embedding_config_id,config_version,embedding_space_id,index_id,
 status,row_version,created_at,updated_at,error_code,usage"""


def available_config(c, config_id, version):
    config = c.execute(text("""SELECT c.* FROM app.embedding_configs c
      JOIN app.embedding_spaces s ON s.id=c.embedding_space_id AND s.status='active'
      WHERE c.id=:id AND c.enabled AND c.deleted_at IS NULL"""), {"id": config_id}).mappings().first()
    if not config:
        raise ApiError(404, "EMBEDDING_CONFIG_NOT_FOUND", "Embedding 配置不存在或不可用")
    if config["row_version"] != version:
        raise ApiError(409, "VERSION_CONFLICT", "Embedding 配置已变更，请重新确认")
    return config


class EmbeddingJobService:
    def __init__(self, db, notifier=None):
        self.db, self.notifier = db, notifier

    def create(self, token, rid, payload, key):
        hashed = digest([rid, payload.model_dump(mode="json")])
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            source = reference_detail(c, rid)
            previous = c.execute(text("""SELECT id,payload_hash FROM app.embedding_jobs
              WHERE client_request_id=:key"""), {"key": key}).mappings().first()
            if previous:
                if previous["payload_hash"] != hashed:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一请求标识不能用于不同输入")
                return {"id": previous["id"]}
            if source["row_version"] != payload.source_row_version:
                raise ApiError(409, "VERSION_CONFLICT", "资料已变更，请重新确认")
            config = available_config(c, payload.embedding_config_id, payload.config_version)
            if c.scalar(text("""SELECT EXISTS(SELECT 1 FROM app.embedding_jobs
              WHERE document_id=:id AND status IN ('queued','running'))"""), {"id": rid}):
                raise ApiError(409, "EMBEDDING_JOB_EXISTS", "该资料已有索引任务")
            budget = c.execute(text("""SELECT count(*) FILTER(WHERE status IN ('queued','running')) AS active,
              count(*) FILTER(WHERE created_at>now()-interval '24 hours') AS daily FROM app.embedding_jobs""")).mappings().one()
            if budget["active"] >= 3 or budget["daily"] >= 20:
                raise ApiError(429, "EMBEDDING_BUDGET_LIMIT", "最多3个活动索引任务，24小时最多20次提交（含失败/取消）")
            chunks = c.execute(text("""SELECT r.id,r.content_hash,r.ordinal,
              EXISTS(SELECT 1 FROM app.chunk_embeddings e WHERE e.chunk_id=r.id
                AND e.embedding_space_id=:space AND e.source_content_hash=r.content_hash) AS reusable
              FROM app.retrieval_chunks r JOIN app.document_segments s ON s.id=r.document_segment_id
              WHERE s.document_version_id=:v AND r.invalidated_at IS NULL
                AND r.chunking_profile='reference_blocks_v1' ORDER BY r.ordinal,r.id"""),
              {"space": config["embedding_space_id"], "v": source["version_id"]}).mappings().all()
            if not 1 <= len(chunks) <= 80:
                raise ApiError(422, "EMBEDDING_SOURCE_LIMIT", "资料需包含1至80个可用片段")
            params = {"w": who["workspace_id"], "u": who["user_id"], "doc": rid, "v": source["version_id"],
                      "cfg": config["id"], "cv": config["row_version"], "space": config["embedding_space_id"],
                      "key": key, "hash": hashed}
            params["index"] = c.scalar(text("SELECT app.new_embedding_index(:doc,:v,:space)"), params)
            jid = c.scalar(text("""INSERT INTO app.embedding_jobs(workspace_id,owner_user_id,document_id,
              document_version_id,embedding_config_id,config_version,embedding_space_id,index_id,client_request_id,payload_hash)
              VALUES(:w,:u,:doc,:v,:cfg,:cv,:space,:index,:key,:hash) RETURNING id"""), params)
            for i, chunk in enumerate(chunks):
                c.execute(text("""INSERT INTO app.embedding_job_items(workspace_id,job_id,document_version_id,
                  chunk_id,content_hash,ordinal,status) VALUES(:w,:j,:v,:chunk,:hash,:n,:status)"""),
                  {"w": who["workspace_id"], "j": jid, "v": source["version_id"], "chunk": chunk["id"],
                   "hash": chunk["content_hash"], "n": i, "status": "succeeded" if chunk["reusable"] else "queued"})
        if self.notifier:
            self.notifier.wake()
        return {"id": jid}

    def detail(self, token, jid):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text(f"""SELECT {FIELDS},
              (SELECT count(*) FROM app.embedding_job_items WHERE job_id=j.id) AS total,
              (SELECT count(*) FROM app.embedding_job_items WHERE job_id=j.id AND status='succeeded') AS completed
              FROM app.embedding_jobs j WHERE id=:id"""), {"id": jid}).mappings().first()
            if not row:
                raise ApiError(404, "EMBEDDING_JOB_NOT_FOUND", "任务不存在")
            return dict(row)

    def status(self, token, rid):
        with self.db.authenticated(token) as (c, _):
            source = reference_detail(c, rid)
            indexes = [dict(r) for r in c.execute(text("""SELECT id,embedding_space_id,document_version_id,generation_no,
              state,activated_at,(document_version_id=:version) AS current_version
              FROM app.retrieval_indexes WHERE document_id=:id AND state='active'"""),
              {"id": rid, "version": source["version_id"]}).mappings()]
            latest = c.scalar(text("""SELECT id FROM app.embedding_jobs WHERE document_id=:id
              ORDER BY created_at DESC,id DESC LIMIT 1"""), {"id": rid})
            return {"reference_id": rid, "row_version": source["row_version"], "version_id": source["version_id"],
                    "indexes": indexes, "latest_job_id": latest}

    def cancel(self, token, jid, expected):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            row = c.execute(text("SELECT status,row_version FROM app.embedding_jobs WHERE id=:id"),
                            {"id": jid}).mappings().first()
            if not row:
                raise ApiError(404, "EMBEDDING_JOB_NOT_FOUND", "任务不存在")
            if row["status"] == "cancelled":
                return
            if row["row_version"] != expected or row["status"] not in ("queued", "running"):
                raise ApiError(409, "VERSION_CONFLICT", "任务已变化，请重新加载")
            c.execute(text("UPDATE app.embedding_jobs SET status='cancelled',error_code='USER_CANCELLED' WHERE id=:id"), {"id": jid})
