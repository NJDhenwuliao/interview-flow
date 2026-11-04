from sqlalchemy import text

from backend.modules.model_configs.embedding_schemas import EmbeddingConfigInput, EmbeddingConfigUpdate
from backend.core.errors import ApiError
from backend.modules.sources.service import lock_workspace

PUBLIC_FIELDS = """id,name,provider,model,base_url,embedding_space_id,dimensions,request_dimensions,
 key_hint,enabled,is_default,row_version,created_at"""


class EmbeddingConfigService:
    def __init__(self, db, gateway):
        self.db, self.gateway = db, gateway

    def list(self, token):
        with self.db.authenticated(token) as (c, _):
            return [dict(r) for r in c.execute(text(f"""SELECT {PUBLIC_FIELDS}
                FROM app.embedding_configs WHERE deleted_at IS NULL ORDER BY created_at,id""")).mappings()]

    def save(self, token, payload: EmbeddingConfigInput | EmbeddingConfigUpdate, config_id=None):
        secret = payload.api_key.get_secret_value() if payload.api_key else None
        encrypted = self.gateway.vault.encrypt(secret) if secret else None
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            if config_id:
                current = c.execute(text("""SELECT row_version,provider,model,base_url,dimensions,request_dimensions,is_default
                    FROM app.embedding_configs
                    WHERE id=:id AND deleted_at IS NULL FOR UPDATE"""), {"id": config_id}).mappings().first()
                if not current:
                    raise ApiError(404, "EMBEDDING_CONFIG_NOT_FOUND", "Embedding 配置不存在")
                if current["row_version"] != payload.row_version:
                    raise ApiError(409, "VERSION_CONFLICT", "配置已修改，请重新加载")
                if any(current[field] != getattr(payload, field) for field in
                       ("provider", "model", "base_url", "dimensions", "request_dimensions")):
                    raise ApiError(409, "EMBEDDING_SPACE_IMMUTABLE",
                                   "模型、地址、维度与请求方式变更需要新建配置和重建索引")
            elif c.scalar(text("SELECT count(*) FROM app.embedding_configs WHERE deleted_at IS NULL")) >= 10:
                raise ApiError(409, "EMBEDDING_CONFIG_LIMIT", "最多保存10个 Embedding 配置")
            params = {"w": who["workspace_id"], "u": who["user_id"], "name": payload.name,
                      "secret": encrypted, "hint": f"••••{secret[-4:]}" if secret else None,
                      "provider": payload.provider, "model": payload.model, "url": payload.base_url,
                      "dims": payload.dimensions, "reqdims": payload.request_dimensions,
                      "default": payload.is_default}
            if config_id:
                params.update(id=config_id, enabled=payload.enabled)
                if payload.is_default:
                    c.execute(text("""UPDATE app.embedding_configs SET is_default=false
                      WHERE workspace_id=:w AND owner_user_id=:u AND is_default AND id<>:id"""), params)
                row = c.execute(text(f"""UPDATE app.embedding_configs SET name=:name,
                    key_ciphertext=COALESCE(:secret,key_ciphertext),key_hint=COALESCE(:hint,key_hint),
                    enabled=:enabled,is_default=:default WHERE id=:id RETURNING {PUBLIC_FIELDS}"""), params)
            else:
                if payload.provider == "siliconflow":
                    space = c.scalar(text("""SELECT id FROM app.embedding_spaces
                        WHERE configuration_hash='siliconflow-qwen3-0.6b-1024-raw-l2-v1' AND status='active'"""))
                else:
                    space = c.scalar(text("""SELECT app.register_embedding_space(:url,:model,:dims,:reqdims)"""), params)
                if not space:
                    raise ApiError(409, "EMBEDDING_SPACE_UNAVAILABLE", "Embedding 空间尚不可用")
                params["space"] = space
                if payload.is_default:
                    c.execute(text("""UPDATE app.embedding_configs SET is_default=false
                      WHERE workspace_id=:w AND owner_user_id=:u AND is_default"""), params)
                row = c.execute(text(f"""INSERT INTO app.embedding_configs
                    (workspace_id,owner_user_id,name,provider,model,base_url,dimensions,request_dimensions,
                     embedding_space_id,key_ciphertext,key_hint,is_default)
                    VALUES (:w,:u,:name,:provider,:model,:url,:dims,:reqdims,:space,:secret,:hint,:default)
                    RETURNING {PUBLIC_FIELDS}"""), params)
            result = row.mappings().first()
            if not result:
                raise ApiError(409, "EMBEDDING_SPACE_UNAVAILABLE", "Embedding 空间尚不可用")
            return dict(result)

    def remove(self, token, config_id, expected):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            row = c.execute(text("SELECT row_version,deleted_at FROM app.embedding_configs WHERE id=:id FOR UPDATE"),
                            {"id": config_id}).mappings().first()
            if not row:
                raise ApiError(404, "EMBEDDING_CONFIG_NOT_FOUND", "Embedding 配置不存在")
            if row["deleted_at"]:
                return
            if row["row_version"] != expected:
                raise ApiError(409, "VERSION_CONFLICT", "配置已修改，请重新加载")
            c.execute(text("""UPDATE app.embedding_configs SET enabled=false,is_default=false,deleted_at=now(),
                key_ciphertext=NULL WHERE id=:id"""), {"id": config_id})
