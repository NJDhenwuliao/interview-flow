import json
from uuid import uuid4
from sqlalchemy import text
from backend.core.errors import ApiError
from backend.modules.profile.schemas import PersonalData
from backend.modules.sources.service import lock_workspace
from backend.modules.references.service import digest


def profile_context(c):
    row = c.execute(text('SELECT data,row_version FROM app.personal_profiles')).mappings().first()
    return ({"profile_version": row['row_version'], **PersonalData.model_validate(row['data']).training_context()}
            if row else {})


class ProfileService:
    def __init__(self, db, signal=None):
        self.db, self.signal = db, signal

    def detail(self, token):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text('SELECT data,row_version FROM app.personal_profiles')).mappings().first()
            result = dict(row) if row else {"data": PersonalData().model_dump(), "row_version": 0}
            result['latest_resume_id'] = c.scalar(text('SELECT id FROM app.resume_jobs ORDER BY created_at DESC,id DESC LIMIT 1'))
            return result

    def save(self, token, payload):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            version = c.scalar(text('SELECT row_version FROM app.personal_profiles FOR UPDATE')) or 0
            if version != payload.row_version:
                raise ApiError(409, 'PROFILE_CONFLICT', '个人信息已被其他页面修改，请保留草稿并刷新')
            result = c.execute(text('''INSERT INTO app.personal_profiles(workspace_id,owner_user_id,data)
              VALUES(:w,:u,CAST(:d AS jsonb)) ON CONFLICT(owner_user_id) DO UPDATE
              SET data=EXCLUDED.data,row_version=app.personal_profiles.row_version+1,updated_at=now()
              RETURNING data,row_version'''), {"w":who['workspace_id'],"u":who['user_id'],"d":payload.data.model_dump_json()}).mappings().one()
            return dict(result)

    def create_resume(self, token, payload, key):
        hashed = digest(payload.model_dump(mode='json'))
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            prior = c.execute(text('SELECT id,payload_hash FROM app.resume_jobs WHERE request_key=:k'), {'k':key}).mappings().first()
            if prior:
                if prior['payload_hash'] != hashed:
                    raise ApiError(409, 'IDEMPOTENCY_CONFLICT', '请求标识不能用于不同简历')
                return {'id':prior['id']}
            budget = c.execute(text("SELECT count(*) FILTER(WHERE status IN ('queued','running')) active,count(*) FILTER(WHERE created_at>now()-interval '24 hours') daily FROM app.resume_jobs")).mappings().one()
            if budget['active'] >= 1 or budget['daily'] >= 10:
                raise ApiError(429,'RESUME_LIMIT','同时最多1个简历任务，每24小时最多10次；失败也计入')
            configs = {}
            for purpose in ('vision','chat'):
                cfg = c.execute(text('''SELECT id,row_version FROM app.model_configs WHERE purpose=:p
                  AND enabled AND deleted_at IS NULL ORDER BY is_default DESC,created_at,id LIMIT 1'''),{'p':purpose}).mappings().first()
                if not cfg:
                    raise ApiError(422,'MODEL_NOT_FOUND','请先配置可用的默认图片识别模型和聊天模型')
                configs[purpose] = cfg
            for aid in payload.asset_ids:
                if not c.scalar(text("SELECT id FROM app.assets WHERE id=:a AND owner_user_id=:u AND deleted_at IS NULL AND scan_state='clean' AND storage_backend='local'"),{'a':aid,'u':who['user_id']}):
                    raise ApiError(404,'ASSET_NOT_FOUND','简历图片不可访问')
                if c.scalar(text('SELECT EXISTS(SELECT 1 FROM app.document_asset_links WHERE asset_id=:a) OR EXISTS(SELECT 1 FROM app.image_import_items WHERE asset_id=:a)'),{'a':aid}):
                    raise ApiError(409,'RESUME_ASSET_IN_USE','请选择专门上传的简历图片，不复用面经图片')
            jid = uuid4()
            c.execute(text('''INSERT INTO app.resume_jobs(id,workspace_id,owner_user_id,request_key,payload_hash,
              vision_config_id,vision_version,chat_config_id,chat_version)
              VALUES(:id,:w,:u,:k,:h,:v,:vv,:c,:cv)'''), {'id':jid,'w':who['workspace_id'],'u':who['user_id'],
              'k':key,'h':hashed,'v':configs['vision']['id'],'vv':configs['vision']['row_version'],
              'c':configs['chat']['id'],'cv':configs['chat']['row_version']})
            for i, aid in enumerate(payload.asset_ids):
                c.execute(text('INSERT INTO app.resume_images(workspace_id,job_id,asset_id,ordinal) VALUES(:w,:j,:a,:n)'),
                          {'w':who['workspace_id'],'j':jid,'a':aid,'n':i})
        if self.signal:
            self.signal.wake()
        return {'id':jid}

    def resume(self, token, jid):
        with self.db.authenticated(token) as (c, _):
            row = c.execute(text('''SELECT id,status,stage,error_code,proposal,usage,created_at,
              (SELECT count(*) FROM app.resume_images i WHERE i.job_id=j.id) image_count,
              (SELECT count(*) FROM app.resume_images i WHERE i.job_id=j.id AND i.recognized_text IS NOT NULL) recognized_count
              FROM app.resume_jobs j WHERE id=:id'''),{'id':jid}).mappings().first()
            if not row:
                raise ApiError(404,'RESUME_NOT_FOUND','简历任务不存在或不可访问')
            return dict(row)

    def cancel_resume(self, token, jid):
        with self.db.authenticated(token) as (c, who):
            lock_workspace(c, who)
            c.execute(text("UPDATE app.resume_jobs SET status='cancelled' WHERE id=:id AND status IN ('queued','running')"),{'id':jid})
