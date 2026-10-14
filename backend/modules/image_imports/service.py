import hashlib
import json

from sqlalchemy import text
from backend.core.errors import ApiError
from backend.modules.sources.service import lock_workspace

PUBLIC = """j.id,j.title,j.mode,j.is_demo,j.status,j.document_id,j.extraction_job_id,
  j.duplicate_document_id,j.error_code,j.warnings,j.row_version,j.created_at,
  e.status AS extraction_status,e.review_origin"""


class ImageImportService:
    def __init__(self, db, storage, notifier=None):
        self.db, self.storage, self.notifier = db, storage, notifier

    def upload(self, token, raw, key):
        digest = hashlib.sha256(raw).hexdigest()
        # Authenticate and enforce workspace quota before decoding/writing any file.
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            prior = c.execute(text("""SELECT id,sha256,deleted_at FROM app.assets
              WHERE client_request_id=:key"""), {"key": key}).mappings().first()
            if prior:
                if prior["sha256"] != digest:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一上传标识不能用于不同图片")
                if prior["deleted_at"]:
                    raise ApiError(410, "ASSET_REMOVED", "该图片已移除")
                return {"id": prior["id"]}
            if c.scalar(text("SELECT COALESCE(sum(byte_size),0) FROM app.assets WHERE deleted_at IS NULL")) + len(raw) > 500 * 1024**2:
                raise ApiError(409, "IMAGE_STORAGE_LIMIT", "个人图片存储达到500 MiB，请先移除不需要的资料")
            data = self.storage.put(raw)
            try:
                aid = c.scalar(text("""INSERT INTO app.assets(workspace_id,owner_user_id,storage_backend,
                  object_key,display_key,mime_type,byte_size,sha256,width,height,scan_state,client_request_id)
                  VALUES(:workspace,:owner,'local',:object_key,:display_key,:mime_type,:byte_size,:sha256,
                    :width,:height,'clean',:key) RETURNING id"""),
                  data | {"workspace": who["workspace_id"], "owner": who["user_id"], "key": key})
            except Exception:
                self.storage.remove(data["object_key"])
                self.storage.remove(data["display_key"])
                raise
        return {"id": aid}

    def asset(self, token, asset_id, original=False):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text("""SELECT a.* FROM app.assets a WHERE a.id=:id AND a.deleted_at IS NULL
              AND a.scan_state='clean' AND a.storage_backend='local'
              AND NOT EXISTS(SELECT 1 FROM app.image_import_items i JOIN app.image_imports j ON j.id=i.import_id
                WHERE i.asset_id=a.id AND (j.deleted_at IS NOT NULL OR (j.document_id IS NOT NULL
                  AND NOT EXISTS(SELECT 1 FROM app.document_versions v JOIN app.documents d ON d.id=v.document_id
                    WHERE d.id=j.document_id AND d.deleted_at IS NULL)) ))
              AND NOT EXISTS(SELECT 1 FROM app.document_asset_links l WHERE l.asset_id=a.id
                AND NOT EXISTS(SELECT 1 FROM app.document_versions v WHERE v.id=l.document_version_id))"""),
              {"id": asset_id}).mappings().first()
            if not row:
                raise ApiError(404, "ASSET_NOT_FOUND", "图片不存在或来源已移除")
            return self.storage.path(row["object_key"] if original else row["display_key"]), (
                row["mime_type"] if original else "image/jpeg")

    def create(self, token, payload, key):
        digest = hashlib.sha256(payload.model_dump_json().encode()).hexdigest()
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            prior = c.execute(text("SELECT id,payload_hash,deleted_at FROM app.image_imports WHERE client_request_id=:key"),
                              {"key": key}).mappings().first()
            if prior:
                if prior["payload_hash"] != digest:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "同一导入标识不能用于不同内容")
                if prior["deleted_at"]:
                    raise ApiError(410, "IMPORT_REMOVED", "导入任务已移除")
                return {"id": prior["id"]}
            counts = c.execute(text("""SELECT count(*) FILTER(WHERE status IN ('queued','recognizing','extracting')) AS active,
              count(*) FILTER(WHERE created_at>now()-interval '24 hours') AS daily
              FROM app.image_imports WHERE deleted_at IS NULL""")).mappings().one()
            budget = c.scalar(text("SELECT app.extraction_budget()"))
            if counts["active"] + budget["active"] >= 5 or counts["daily"] + budget["daily"] >= 30:
                raise ApiError(429, "IMAGE_TASK_LIMIT", "同时最多5个任务，24小时最多30次导入/抽取")
            configs = {}
            for purpose, cid in (("vision", payload.vision_config_id), ("chat", payload.chat_config_id)):
                cfg = c.execute(text("""SELECT id,row_version FROM app.model_configs
                  WHERE id=:id AND purpose=:purpose AND enabled AND deleted_at IS NULL"""),
                  {"id": cid, "purpose": purpose}).mappings().first()
                if not cfg:
                    raise ApiError(422, "MODEL_NOT_FOUND", "请选择启用的图片识别与聊天配置")
                if cfg["row_version"] != getattr(payload, f"{purpose}_config_version"):
                    raise ApiError(409, "VERSION_CONFLICT", "模型配置已变化，请刷新配置并重新确认外发")
                configs[purpose] = cfg
            assets = []
            for aid in payload.asset_ids:
                row = c.execute(text("""SELECT * FROM app.assets WHERE id=:id AND deleted_at IS NULL
                  AND scan_state='clean' AND storage_backend='local' FOR UPDATE"""), {"id": aid}).mappings().first()
                if not row:
                    raise ApiError(404, "ASSET_NOT_FOUND", "图片不可用，请重新上传")
                if c.scalar(text("SELECT EXISTS(SELECT 1 FROM app.image_import_items WHERE asset_id=:id)"), {"id": aid}):
                    raise ApiError(409, "ASSET_ALREADY_IMPORTED", "图片已用于导入，请查看已有任务")
                assets.append(row)
            if sum(a["byte_size"] for a in assets) > 50 * 1024**2:
                raise ApiError(413, "IMAGE_TOTAL_LIMIT", "一份面经的图片总大小不能超过50 MiB")
            prior_images = c.execute(text("""SELECT j.id,array_agg(a.sha256 ORDER BY i.ordinal) AS hashes
              FROM app.image_imports j JOIN app.image_import_items i ON i.import_id=j.id JOIN app.assets a ON a.id=i.asset_id
              WHERE j.deleted_at IS NULL AND j.status<>'cancelled' AND j.supplemental_text=:extra
              GROUP BY j.id"""), {"extra": payload.supplemental_text}).mappings()
            hashes = [a["sha256"] for a in assets]
            if any(row["hashes"] == hashes for row in prior_images):
                raise ApiError(409, "IMAGE_IMPORT_DUPLICATE", "相同顺序的图片已导入，请查看图片导入进度；不会重复调用模型")
            jid = c.scalar(text("""INSERT INTO app.image_imports(workspace_id,owner_user_id,title,supplemental_text,mode,
              is_demo,vision_config_id,vision_config_version,chat_config_id,chat_config_version,client_request_id,payload_hash)
              VALUES(:w,:u,:title,:extra,:mode,:demo,:vision,:vv,:chat,:cv,:key,:hash) RETURNING id"""),
              {"w": who["workspace_id"], "u": who["user_id"], "title": payload.title.strip(), "extra": payload.supplemental_text,
               "mode": payload.mode, "demo": payload.is_demo, "vision": configs["vision"]["id"], "vv": configs["vision"]["row_version"],
               "chat": configs["chat"]["id"], "cv": configs["chat"]["row_version"], "key": key, "hash": digest})
            for ordinal, asset in enumerate(assets):
                c.execute(text("""INSERT INTO app.image_import_items(workspace_id,import_id,asset_id,ordinal)
                  VALUES(:w,:j,:a,:n)"""), {"w": who["workspace_id"], "j": jid, "a": asset["id"], "n": ordinal})
        if self.notifier:
            self.notifier.wake()
        return {"id": jid}

    def list(self, token, page=1):
        with self.db.authenticated(token) as (c, _):
            rows = c.execute(text(f"""SELECT {PUBLIC} FROM app.image_imports j
              LEFT JOIN app.extraction_jobs e ON e.id=j.extraction_job_id WHERE j.deleted_at IS NULL
                AND (j.document_id IS NULL OR EXISTS(SELECT 1 FROM app.document_versions v
                  JOIN app.documents d ON d.id=v.document_id WHERE d.id=j.document_id AND d.deleted_at IS NULL))
              ORDER BY j.created_at DESC,j.id DESC LIMIT 21 OFFSET :offset"""), {"offset": (page-1)*20}).mappings().all()
            return {"items": [dict(r) for r in rows[:20]], "has_more": len(rows)>20, "page": page}

    def detail(self, token, jid):
        with self.db.authenticated(token) as (c, _):
            job = c.execute(text(f"""SELECT {PUBLIC},j.supplemental_text FROM app.image_imports j
              LEFT JOIN app.extraction_jobs e ON e.id=j.extraction_job_id WHERE j.id=:id AND j.deleted_at IS NULL
                AND (j.document_id IS NULL OR EXISTS(SELECT 1 FROM app.document_versions v
                  JOIN app.documents d ON d.id=v.document_id WHERE d.id=j.document_id AND d.deleted_at IS NULL))"""),
              {"id": jid}).mappings().first()
            if not job:
                raise ApiError(404, "IMPORT_NOT_FOUND", "图片导入不存在或来源已移除")
            items = c.execute(text("""SELECT i.id,i.asset_id,i.ordinal,i.status,i.attempt,i.error_code,
              a.width,a.height,r.text_content,r.warnings,r.usage,r.prompt_version,r.model_identifier
              FROM app.image_import_items i JOIN app.assets a ON a.id=i.asset_id
              LEFT JOIN app.image_recognition_results r ON r.item_id=i.id AND r.attempt=i.attempt
              WHERE i.import_id=:id ORDER BY i.ordinal"""), {"id": jid}).mappings().all()
            return dict(job) | {"items": [dict(r) for r in items]}

    def retry(self, token, jid, payload):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            j = c.execute(text("SELECT * FROM app.image_imports WHERE id=:id AND deleted_at IS NULL FOR UPDATE"),
                          {"id": jid}).mappings().first()
            if not j:
                raise ApiError(404, "IMPORT_NOT_FOUND", "导入不存在")
            if j["row_version"] != payload.row_version or j["status"] != "failed" or j["document_id"]:
                raise ApiError(409, "VERSION_CONFLICT", "只能重试当前失败的图片识别，请刷新状态")
            if not c.scalar(text("SELECT app.image_retry_eligible(:id)"), {"id": jid}):
                raise ApiError(409, "SOURCE_OR_CONFIG_CHANGED", "配置已变更或重试次数已达上限，请重新导入并确认外发")
            # A Worker crash has no finish callback. Preserve the expired attempt
            # before resetting the item's latest status for an explicit paid retry.
            c.execute(text("""INSERT INTO app.image_recognition_results(workspace_id,item_id,attempt,error_code,model_identifier)
              SELECT i.workspace_id,i.id,i.attempt,COALESCE(i.error_code,'MODEL_OUTCOME_UNKNOWN'),cfg.model
              FROM app.image_import_items i JOIN app.image_imports j ON j.id=i.import_id
              JOIN app.model_configs cfg ON cfg.id=j.vision_config_id
              WHERE i.import_id=:id AND i.status='failed' AND i.attempt>0
                AND NOT EXISTS(SELECT 1 FROM app.image_recognition_results r WHERE r.item_id=i.id AND r.attempt=i.attempt)
              ON CONFLICT DO NOTHING"""), {"id": jid})
            c.execute(text("""UPDATE app.image_import_items SET status='queued',error_code=NULL,
              lease_token=NULL,lease_until=NULL WHERE import_id=:id AND status='failed'"""), {"id": jid})
            c.execute(text("UPDATE app.image_imports SET status='queued',error_code=NULL WHERE id=:id"), {"id": jid})
        if self.notifier:
            self.notifier.wake()

    def cancel(self, token, jid, expected, remove=False):
        paths = []
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            j = c.execute(text("SELECT * FROM app.image_imports WHERE id=:id FOR UPDATE"), {"id": jid}).mappings().first()
            if not j:
                raise ApiError(404, "IMPORT_NOT_FOUND", "导入不存在")
            if j["deleted_at"] or (j["status"] == "cancelled" and not remove):
                return
            if j["row_version"] != expected:
                raise ApiError(409, "VERSION_CONFLICT", "任务状态已变化，请刷新")
            if j["document_id"]:
                if remove:
                    raise ApiError(409, "REMOVE_SOURCE_FIRST", "请在资料详情移除资料及关联图片")
                e = c.execute(text("SELECT status FROM app.extraction_jobs WHERE id=:id FOR UPDATE"), {"id": j["extraction_job_id"]}).mappings().first()
                if e and e["status"] == "approved":
                    raise ApiError(409, "ALREADY_PUBLISHED", "已入库，请在整理任务中撤回")
                c.execute(text("""UPDATE app.extraction_jobs SET status='cancelled'
                  WHERE id=:id AND status IN ('queued','running','awaiting_review')"""), {"id": j["extraction_job_id"]})
            if remove:
                paths = list(c.execute(text("""UPDATE app.assets SET deleted_at=now() WHERE id IN
                  (SELECT asset_id FROM app.image_import_items WHERE import_id=:id) RETURNING object_key,display_key"""),
                  {"id": jid}).mappings())
            c.execute(text("""UPDATE app.image_imports SET status='cancelled',
              deleted_at=CASE WHEN :remove THEN now() ELSE deleted_at END WHERE id=:id"""), {"id": jid, "remove": remove})
        for row in paths:
            self.storage.remove(row["object_key"])
            self.storage.remove(row["display_key"])

    def remove_asset(self, token, aid):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            if c.scalar(text("SELECT EXISTS(SELECT 1 FROM app.image_import_items WHERE asset_id=:id)"), {"id": aid}):
                raise ApiError(409, "ASSET_IN_USE", "请通过导入任务或资料移除图片")
            row = c.execute(text("""UPDATE app.assets SET deleted_at=now() WHERE id=:id AND deleted_at IS NULL
              RETURNING object_key,display_key"""), {"id": aid}).mappings().first()
        if row:
            self.storage.remove(row["object_key"])
            self.storage.remove(row["display_key"])
