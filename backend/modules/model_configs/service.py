from sqlalchemy import text

from backend.core.errors import ApiError
from backend.modules.model_configs.schemas import ModelInput, ModelUpdate
from backend.modules.sources.service import lock_workspace

PUBLIC_FIELDS = "id,name,provider,model,base_url,purpose,recognition_mode,ocr_prompt,json_mode,key_hint,enabled,is_default,row_version,created_at"


class ModelService:
    def __init__(self, db, gateway):
        self.db = db
        self.gateway = gateway

    def list(self, token):
        with self.db.authenticated(token) as (c, _):
            return [dict(r) for r in c.execute(text(f"""SELECT {PUBLIC_FIELDS}
                FROM app.model_configs WHERE deleted_at IS NULL ORDER BY created_at,id""")).mappings()]

    def save(self, token, payload: ModelInput | ModelUpdate, config_id=None):
        secret = payload.api_key.get_secret_value() if payload.api_key else None
        encrypted = self.gateway.vault.encrypt(secret) if secret else None
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            if c.scalar(text("SELECT count(*) FROM app.model_configs WHERE deleted_at IS NULL")) >= 10 and not config_id:
                raise ApiError(409, "MODEL_LIMIT", "最多保存10个模型配置")
            if config_id:
                current = c.execute(text("""SELECT * FROM app.model_configs
                    WHERE id=:id AND deleted_at IS NULL FOR UPDATE"""), {"id": config_id}).mappings().first()
                if not current:
                    raise ApiError(404, "MODEL_NOT_FOUND", "模型配置不存在")
                if current["row_version"] != payload.row_version:
                    raise ApiError(409, "VERSION_CONFLICT", "配置已修改，请重新加载")
                if current["purpose"] != payload.purpose:
                    raise ApiError(422, "MODEL_PURPOSE_IMMUTABLE", "配置用途不可修改，请新建配置")
            if payload.is_default:
                c.execute(text("""UPDATE app.model_configs SET is_default=false
                    WHERE is_default AND purpose=:purpose AND (CAST(:id AS uuid) IS NULL OR id<>CAST(:id AS uuid))"""),
                    {"id": str(config_id) if config_id else None, "purpose": payload.purpose})
            params = {
                "workspace": who["workspace_id"], "owner": who["user_id"], "name": payload.name,
                "provider": payload.provider, "model": payload.model, "base_url": payload.base_url,
                "secret": encrypted,
                "purpose": payload.purpose, "json_mode": payload.json_mode, "recognition": payload.recognition_mode,
                "ocr_prompt": payload.ocr_prompt,
                "hint": f"••••{secret[-4:]}" if secret else None, "default": payload.is_default,
            }
            if config_id:
                params.update(id=config_id, enabled=payload.enabled)
                if payload.is_default and not payload.enabled:
                    raise ApiError(422, "INVALID_INPUT", "停用的配置不能设为默认")
                row = c.execute(text(f"""UPDATE app.model_configs SET name=:name,provider=:provider,
                    model=:model,base_url=:base_url,json_mode=:json_mode,recognition_mode=:recognition,ocr_prompt=:ocr_prompt,
                    key_ciphertext=COALESCE(:secret,key_ciphertext),key_hint=COALESCE(:hint,key_hint),
                    enabled=:enabled,is_default=:default WHERE id=:id RETURNING {PUBLIC_FIELDS}"""), params)
            else:
                row = c.execute(text(f"""INSERT INTO app.model_configs
                    (workspace_id,owner_user_id,name,provider,model,base_url,purpose,recognition_mode,ocr_prompt,json_mode,key_ciphertext,key_hint,is_default)
                    VALUES (:workspace,:owner,:name,:provider,:model,:base_url,:purpose,:recognition,:ocr_prompt,:json_mode,:secret,:hint,:default)
                    RETURNING {PUBLIC_FIELDS}"""), params)
            return dict(row.mappings().one())

    def remove(self, token, config_id, expected):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            current = c.execute(text("SELECT row_version,deleted_at FROM app.model_configs WHERE id=:id FOR UPDATE"),
                                {"id": config_id}).mappings().first()
            if not current:
                raise ApiError(404, "MODEL_NOT_FOUND", "模型配置不存在")
            if current["deleted_at"]:
                return
            if expected != current["row_version"]:
                raise ApiError(409, "VERSION_CONFLICT", "配置已修改，请重新加载")
            c.execute(text("""UPDATE app.model_configs SET enabled=false,is_default=false,
                deleted_at=now(),key_ciphertext=NULL WHERE id=:id"""), {"id": config_id})

    def probe(self, token, config_id):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text("""SELECT provider,model,base_url,purpose,recognition_mode,ocr_prompt,json_mode,key_ciphertext FROM app.model_configs
                WHERE id=:id AND enabled AND deleted_at IS NULL"""), {"id": config_id}).mappings().first()
            if not row:
                raise ApiError(404, "MODEL_NOT_FOUND", "模型配置不存在或已停用")
            config = dict(row)
        # Never hold a transaction while waiting for an external service.
        return self.gateway.probe(config)
